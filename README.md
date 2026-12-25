# MoodSync AI

**AI Background Music Engine & Mastering Studio** — a full-stack local music generation, neural stem separation, broadcast mastering, and interactive 3D studio application.

MoodSync AI translates natural-language prompts into multi-section instrumental compositions via the **ElevenLabs Music API**, separates tracks into synchronized instrument stems using **MIT-licensed Deezer Spleeter**, normalizes output to broadcast loudness standards (`-16 LUFS`, `≤ -1.0 dBTP` at `48 kHz`), performs honest acoustic & prompt-fidelity validation, persists jobs in local **SQLite (WAL)**, and serves a **React + TypeScript + Three.js** studio UI backed by **FastAPI**.

---

## Key Features

- **Intelligent Multilingual Music Planning (`app/planner/`):** Parses prompts (including non-English translation/normalization, mood & energy arc analysis, BPM/key selection, required vs. optional vs. excluded instruments, section timeline planning, and false-positive-aware copyright/vocal safety filtering).
- **Commercially Usable Music Generation & Stem Separation (`app/providers/`):**
  - Generates original instrumental audio via ElevenLabs Music API (`POST /v1/music`).
  - Separates stems locally via an isolated **Deezer Spleeter (`spleeter:4stems`)** Python 3.11 worker (`scripts/run_spleeter_worker.py`) with reversible RMS pre-gain calibration and single-thread TensorFlow execution on Windows.
  - Optional hosted ElevenLabs 6-stem mode (`SEPARATION_PROVIDER=elevenlabs`, `six_stems_v1`) configurable without rewriting the engine.
- **Broadcast Mastering & DSP Conditioning (`app/engine/`):** Exact duration control with bar-aligned musical endings, DC offset removal, section boundary de-clicking, optional loop crossfading, stem gain mixing, `-16.0 LUFS` / `≤ -1.0 dBTP` loudness normalization, and MP3 + 24-bit WAV export.
- **Honest Multi-Axis Validation:** Separates technical mastering checks (`technical_validation_passed`), stem separation health (`stem_separation_passed`), source instrument presence (`source_presence_passed`), prompt fidelity (`prompt_fidelity_passed`), and vocal compliance (`vocal_compliance_passed`) — never masking silent/misassigned stems or claiming human listening verification automatically.
- **Standalone Local Backend (`app/api/`, `app/services/`, `app/database/`, `app/storage/`):** FastAPI REST API (`v1`), SQLite WAL persistence with automatic column migrations, `Idempotency-Key` deduplication (HTTP `409` on payload mismatch), `LocalJobExecutor` background thread pool with exponential-backoff retries, local path-safe artifact downloads, and optional HMAC-SHA256 signed webhooks (`X-IncuBrix-Signature`).
- **Interactive 3D Studio Frontend (`frontend/`):** React Three Fiber geometric sound sculptures, Composition Workspace (moods, presets, unambiguous duration & BPM/key controls, stem-mapping rack), live job progress & retry UI, Vinyl Master Mix player with decoded waveform scrubbing and Web Audio FFT spectrum visualizer, and an independent Analog Stems Mixing Console (per-stem Play, Mute, Solo, Gain, VU meters, and WAV downloads).

---

## Architecture Diagram

```mermaid
flowchart LR
    UI["React Frontend<br/>(Vite :5173 + Three.js + Web Audio)"] -->|"/api, /health, /ready<br/>Vite Same-Origin Proxy"| API["FastAPI Backend<br/>(app/api/routes.py :8089)"]
    API --> JM["Job Manager & Repository<br/>(JobService + SQLite WAL)"]
    JM -->|"Background Task + Retries"| MP["Music Planner<br/>(app/planner/MusicPlanner)"]
    MP --> EL["ElevenLabs Music Generation<br/>(POST /v1/music)"]
    EL --> SP["Spleeter Stem Separation<br/>(.venv_spleeter subprocess)"]
    SP --> APV["Audio Processing & Validation<br/>(Duration, DSP, Mix, -16 LUFS, QC)"]
    APV -->|"Mix WAV/MP3, Stems,<br/>music_manifest.json"| LS["Local Storage<br/>(outputs/jobs/<job_id>/)"]
    LS -->|"HTTP Range / Download<br/>GET /api/v1/jobs/{id}/files/{artifact}"| PB["Mix & Individual Stem Playback<br/>(MixPlayer + StemsConsole)"]
```

```text
React Frontend (127.0.0.1:5173)
  │  Same-origin proxy (/api, /health, /ready) · Correlation IDs · Idempotency-Key
  ▼
FastAPI Backend (app/api/app.py & routes.py · 127.0.0.1:8089)
  │
  ▼
Job Manager (app/services/job_service.py + app/workers/local_executor.py)
  ├─▶ SQLite WAL (outputs/moodsync.db · idempotency, status, progress, validation breakdown)
  ├─▶ Music Planner (app/planner/ · prompt parsing, mood/key/tempo, instrument requirements, sections)
  ├─▶ ElevenLabs Music Generation (app/providers/elevenlabs_provider.py · POST /v1/music)
  ├─▶ Spleeter Stem Separation (scripts/run_spleeter_worker.py in .venv_spleeter · MIT license)
  ├─▶ Audio Processing & Validation (app/engine/ · duration, DSP, mixing, -16 LUFS mastering, QC manifest)
  └─▶ Local Storage (app/storage/local_storage.py · outputs/jobs/<job_id>/mix.* + stems/*.wav + music_manifest.json)
        │  Path-safe HTTP streaming & byte-range responses + optional HMAC-SHA256 webhooks
        ▼
Mix and Individual Stem Playback (frontend MixPlayer + StemsConsole + Web Audio API AnalyserNode)
```

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Backend API & Persistence** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.x, SQLite (WAL mode), Alembic |
| **Music & Stem Providers** | ElevenLabs Music API (`music_v2_5` / configurable), Deezer Spleeter 2.4.2 (`spleeter:4stems`, TensorFlow 2.12, MIT License) |
| **Audio DSP & Mastering** | FFmpeg, librosa, soundfile, NumPy, SciPy, pyloudnorm (ITU-R BS.1770), pydub |
| **Frontend UI & Audio** | React 18, TypeScript 5.6, Vite 6, Tailwind CSS 3, Three.js, `@react-three/fiber`, `@react-three/drei`, Framer Motion, Lucide React, Web Audio API (`AnalyserNode`, `GainNode`) |
| **Testing & Tooling** | pytest, Vitest, httpx `TestClient`, rich, python-dotenv |

---

## How Music Generation & Stem Separation Work

### 1. Prompt Planning & Music Generation
1. **Planning (`app/planner/`):** `MusicPlanner.create_plan()` cleans and translates the user prompt (`language_handler.py`), filters unsafe or misleading vocal/copyright patterns contextually (`safety_filter.py`), extracts mood & energy curves (`mood_analyzer.py`), chooses BPM (`tempo_selector.py`) and key (`key_selector.py`), identifies required/optional/excluded instruments (`instrument_selector.py`), and splits the track into timed sections (`section_planner.py`).
2. **Generation (`app/providers/elevenlabs_provider.py`):** Sends the structured request to ElevenLabs `POST /v1/music` (using `composition_plan` when multiple sections are present or plain `prompt` with `force_instrumental=True` when single-section), converts the audio to `48 kHz` 24-bit stereo WAV via FFmpeg, and enforces instrumental output.

### 2. Instrument Stem Separation
1. **Isolated Subprocess Separation:** Because Spleeter 2.4.2 pins legacy TensorFlow 2.12 / `numpy<2.0` / `httpx<0.20` versions, `SpleeterSeparationProvider` invokes [scripts/run_spleeter_worker.py](scripts/run_spleeter_worker.py) inside an isolated `.venv_spleeter` virtual environment with single-threaded native runtime flags (`TF_ENABLE_ONEDNN_OPTS=0`, thread caps = `1`) to prevent Windows TensorFlow `0xC0000409` crashes and FFmpeg pipe errors.
2. **Reversible Pre-Gain Calibration:** Quiet raw generations are temporarily scaled into Spleeter's operating RMS/peak range prior to inference, and the exact inverse gain is applied afterwards so original stem dynamics are preserved.
3. **Stem Mapping:** Under `spleeter:4stems`, `vocals` is inspected for unintended vocal bleed (and optionally merged into `harmony.wav` when `MERGE_VOCAL_BLEED_INTO_HARMONY=true`), producing aligned `drums.wav`, `bass.wav`, `harmony.wav` (and `vocals_residual.wav`). Note: pitched instruments such as piano, acoustic guitar, strings, cello, synth, and saxophone share `harmony.wav` under 4-stem separation.
4. **Opt-In Upright-Bass Post-Processing:** An additive-conserving, evidence-gated bass redistribution step ([app/engine/bass_postprocessor.py](app/engine/bass_postprocessor.py)) exists for controlled A/B testing (`ENABLE_BASS_REDISTRIBUTION=false` by default).

### 3. Audio Processing, Validation & Storage
- **Mastering (`app/engine/`):** `DurationManager`, `AudioProcessor`, `StemMixer`, and `LoudnessManager` trim/extend to the requested duration with bar-aligned fades, remove DC offset/clicks, mix stems cleanly, and master to `-16.0 LUFS` and `≤ -1.0 dBTP` (`mix.wav` + `mix.mp3`).
- **Validation (`app/engine/audio_validator.py`):** Evaluates duration, sample rate, LUFS, true peak, clipping, stem reconstruction SNR, silent-stem thresholds (`< -60 dBFS`), source-to-stem extraction vs. misassignment ratios, requested vs. grouped/verified instrument presence, and measured tempo/key agreement. Generates `music_manifest.json` via `ManifestGenerator`.
- **Persistence (`app/storage/local_storage.py`):** Stores artifacts under `outputs/jobs/<job_id>/` and serves safe HTTP downloads with traversal guards.

---

## Frontend Features

- **Hero & Workspace 3D Scenes (`HeroStage.tsx`, `WorkspaceSculpture3D.tsx`):** Audio-reactive metallic Three.js sound sculptures with WebGL error boundaries and CSS fallbacks.
- **Composition Workspace (`CreationStudio.tsx`):** One-click studio presets, 8 mood identities, unambiguous preset (`15s`–`120s`) vs. custom duration (`3`–`600s`), optional BPM (`40–210`) & key selector, stem-role instrument rack with transparent shared-harmony indicators, and client-side validation.
- **Generation Telemetry (`GenerationStage.tsx`):** Live polling progress bar (`Composing` → `Generating instruments` → `Separating stems` → `Finalizing`), validation error/warning breakdown, and one-click retry on `failed` / `validation_failed` jobs.
- **Master Mix Player (`MixPlayer.tsx`):** Vinyl platter & tonearm, decoded waveform scrub bar (click + keyboard arrows), volume/mute, real-time Web Audio FFT spectrum (`AudioVisualizer.tsx`), previous/next session switcher, Acoustic Inspection Report (`Tech`, `Separation`, `Fidelity`), and `Mix WAV` / `Mix MP3` / `Manifest` downloads.
- **Analog Stems Console (`StemsConsole.tsx` + `stemMixerEngine.ts`):** Independent per-stem `<audio>` loading, synchronized master bus playback, mutual playback exclusion with `MixPlayer`, per-channel Play/Pause, `M` (Mute), `S` (Solo), gain slider, live VU meters, individual WAV downloads, and honest stem status badges (`Active`, `Not Requested`, `Warning: Misassigned`, `Warning: Separation Failure`).
- **My Creations & Instrument Library (`MyCreationsView.tsx`, `InstrumentLibraryView.tsx`):** Local browser session history, direct SQLite Job ID retrieval, and filterable instrument-to-stem reference bank.

---

## Backend API Endpoints

Interactive OpenAPI documentation is served at `http://127.0.0.1:8089/docs` (see also [openapi.yaml](openapi.yaml)).

| Method | Path | Description | Auth Required (if `API_AUTH_TOKEN` set) |
|---|---|---|---|
| `GET` | `/health` | Service liveness (`{"status": "ok", "service": "moodsync-ai", "version": "1.0.0"}`) | No |
| `GET` | `/ready` | SQLite DB & local `OUTPUT_DIR` writability readiness (`200` or `503`) | No |
| `POST` | `/api/v1/music/jobs` | Queue asynchronous music generation job (`202 Accepted`; supports `Idempotency-Key`, returns `409` on key/payload conflict) | Optional |
| `GET` | `/api/v1/jobs/{job_id}` | Fetch job progress (`0–100`), status, granular validation flags, instrument checks, errors, and artifact download URLs | Optional |
| `POST` | `/api/v1/jobs/{job_id}/retry` | Retry a `failed` or `validation_failed` job (`202 Accepted`) | Optional |
| `GET` | `/api/v1/jobs/{job_id}/files/{artifact_name}` | Stream or download `mix_wav`, `mix_mp3`, `bass`, `drums`, `harmony`, `guitar`, `piano`, `vocals_residual`, or `manifest` | Optional |

---

## Project Structure

```text
M:\SonicFlow AI\
├── app/
│   ├── api/                 # FastAPI app factory, v1 routes, Pydantic schemas
│   ├── config.py            # Root .env loading, typed config, JSON logger, safe summary
│   ├── database/            # SQLAlchemy models, SQLite WAL engine, auto-migrations, repository
│   ├── engine/              # Duration, DSP conditioning, mixing, LUFS mastering, validator, manifest
│   ├── main.py              # Integrated Phase 1+2 MoodSyncPipeline & CLI runner
│   ├── middleware/          # Request/job correlation ID context middleware
│   ├── planner/             # Prompt parser, language handler, safety filter, mood/tempo/key/sections
│   ├── providers/           # ElevenLabs Music/Stems adapter, Spleeter subprocess adapter, mock provider
│   ├── services/            # JobService & JobExecutionService orchestration
│   ├── storage/             # LocalStorage artifact persistence & traversal-safe downloads
│   ├── webhooks/            # HMAC-SHA256 webhook signer & retrying dispatcher
│   └── workers/             # LocalJobExecutor (ThreadPoolExecutor + exponential backoff)
├── frontend/                # React + TypeScript + Vite + Tailwind + Three.js studio UI
├── migrations/              # Alembic migration scripts (0001–0004)
├── phase0/                  # Initial standalone Phase 0 feasibility experiment scripts
├── scripts/                 # Spleeter isolated worker & offline evaluation scripts
├── tests/                   # Automated pytest suite (API, planner, DSP, storage, webhooks, etc.)
├── .env.example             # Root backend/pipeline environment template
├── requirements.txt         # Main Python dependencies
├── openapi.yaml             # OpenAPI specification
└── SOURCES.md               # Commercial licensing & dependency audit
```

---

## Windows Installation & Setup

### Prerequisites
- **Python 3.11+**
- **FFmpeg** installed and available on `PATH` (`ffmpeg -version`)
- **Node.js 18+ & npm** (for `frontend/`)
- **ElevenLabs API Key** (paid plan required for commercial music generation per ElevenLabs terms)

### 1. Backend Main Environment (`.venv`)
```powershell
cd "M:\SonicFlow AI"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. Isolated Spleeter Environment (`.venv_spleeter`)
Spleeter 2.4.2 requires legacy pins (`tensorflow==2.12.0`, `numpy<2.0.0`, `httpx<0.20.0`) that conflict with modern `elevenlabs` / `httpx>=0.27`. Keep it in its own virtualenv:
```powershell
cd "M:\SonicFlow AI"
python -m venv .venv_spleeter
.\.venv_spleeter\Scripts\python.exe -m pip install "tensorflow==2.12.0" "numpy<2.0.0" "pandas<2.0.0,>=1.3.0" "norbert<0.3.0,>=0.2.1" "ffmpeg-python<0.3.0,>=0.2.0" "httpx[http2]<0.20.0,>=0.19.0" "typer<0.4.0,>=0.3.2" "protobuf<4.24"
.\.venv_spleeter\Scripts\python.exe -m pip install --no-deps spleeter==2.4.2
```

### 3. Frontend Dependencies (`frontend/`)
```powershell
cd "M:\SonicFlow AI\frontend"
npm ci
```

---

## Environment Variable Configuration

### Backend (`.env`)
Copy `.env.example` to `.env` in the repository root and set your `ELEVENLABS_API_KEY`:
```powershell
Copy-Item .env.example .env
```

Key variables verified in [app/config.py](app/config.py):

| Variable | Default / Example | Purpose |
|---|---|---|
| `ELEVENLABS_API_KEY` | *(required for live generation)* | ElevenLabs API credential (`never` printed/logged; startup fails fast if missing) |
| `ELEVENLABS_BASE_URL` | `https://api.elevenlabs.io` | ElevenLabs API base URL |
| `ELEVENLABS_MUSIC_MODEL` | `music_v2_5` | Music generation model identifier |
| `MUSIC_PROVIDER` | `elevenlabs` | `elevenlabs` or `mock` (offline test override) |
| `SEPARATION_PROVIDER` | `spleeter` | `spleeter` (local MIT), `elevenlabs` (`six_stems_v1`), or `mock` |
| `ALLOW_MOCK_FALLBACK` | `false` | Never silently falls back to mock audio in production |
| `SPLEETER_MODEL` | `spleeter:4stems` | Spleeter model preset |
| `SPLEETER_PYTHON` | *(auto-detects `.venv_spleeter`)* | Path to Spleeter Python interpreter |
| `MERGE_VOCAL_BLEED_INTO_HARMONY` | `true` | Routes non-vocal bleed recovered from `vocals` stem into `harmony.wav` |
| `ENABLE_BASS_REDISTRIBUTION` | `false` | Keep `false` by default; `true` enables opt-in upright-bass post-processing |
| `TARGET_SAMPLE_RATE` | `48000` | Output WAV/stem sample rate (Hz) |
| `TARGET_LUFS` / `MAX_TRUE_PEAK_DBTP` | `-16.0` / `-1.0` | Mastering loudness and ceiling targets |
| `DURATION_TOLERANCE_S` | `0.05` | Max allowed deviation from requested duration |
| `OUTPUT_DIR` | `outputs` | Artifact storage directory |
| `DATABASE_URL` | `sqlite:///./outputs/moodsync.db` | SQLite persistence connection URL |
| `API_AUTH_TOKEN` | *(empty = local unauthenticated)* | Optional Bearer / `X-API-Key` token |
| `WORKER_CONCURRENCY` | `1` | Background thread pool worker count |
| `WEBHOOK_SECRET` | *(empty)* | HMAC-SHA256 secret for `callback_url` deliveries |

### Frontend (`frontend/.env`)
Copy `frontend/.env.example` to `frontend/.env` (leave `VITE_API_BASE_URL=` empty during Vite `dev`/`preview` to use the built-in proxy to `http://127.0.0.1:8089`).

---

## Running the Application

Start the **FastAPI Backend** and **Vite Frontend** in two separate PowerShell terminals:

### Terminal 1 — FastAPI Backend (`127.0.0.1:8089`)
```powershell
cd "M:\SonicFlow AI"
.\.venv\Scripts\python.exe -m uvicorn app.api.app:get_app --factory --host 127.0.0.1 --port 8089
```

### Terminal 2 — React Frontend (`127.0.0.1:5173`)
```powershell
cd "M:\SonicFlow AI\frontend"
npm run dev
```

Open `http://127.0.0.1:5173` for the studio UI, or `http://127.0.0.1:8089/docs` for Swagger API docs.

### Optional CLI Usage (Without Starting Web UI)
```powershell
# Integrated CLI pipeline (uses live ElevenLabs + Spleeter configured in .env)
.\.venv\Scripts\python.exe -m app.main --prompt "warm cinematic piano music" --duration 30

# Offline Phase 0 experiment check (explicit mock flag; zero API cost)
.\.venv\Scripts\python.exe phase0\main.py --mock
```

---

## Testing Instructions

All automated tests run **offline** (no ElevenLabs API calls or credits spent):

```powershell
# Backend & Audio Engine Test Suite
cd "M:\SonicFlow AI"
.\.venv\Scripts\python.exe -m pytest -v --basetemp=.cache\pytest_tmp

# Frontend Unit Tests, TypeScript Check & Production Build
cd "M:\SonicFlow AI\frontend"
npm test
npm run build
```

---

## Current Limitations

- **Grouped Pitched Stems (4-Stem Spleeter):** Pitched harmonic instruments (piano, acoustic guitar, strings, cello, Rhodes, synth, saxophone, marimba) share `harmony.wav`. Individual instrument separation/verification inside `harmony.wav` is not supported under `spleeter:4stems` (the UI and manifest explicitly disclose grouped harmony detection).
- **Automated Validation Scope:** Acoustic energy, extraction ratio, spectral correlation, and vocal-mask checks provide automated objective signals only; `human_listening_verified` remains pending manual review, and individual timbre identity inside a composite stem is never claimed verified from frequency ratios alone.
- **Bass Generation & Bleed Sensitivity:** Upstream ElevenLabs generations occasionally under-emphasize upright bass or embed low-mid acoustic bass frequencies inside harmonic beds, causing Spleeter to leave bass energy in `harmony.wav` (flagged as `separation_failure_misassigned` when bass is explicitly requested). `ENABLE_BASS_REDISTRIBUTION` stays `false` by default unless opted into.
- **Local Single-Node Architecture:** Background execution uses an in-process `ThreadPoolExecutor` + SQLite (`WORKER_CONCURRENCY=1`) designed for single-machine local use rather than distributed queues.
- **No Server Job Listing Endpoint:** The backend exposes single-job lookup (`GET /api/v1/jobs/{job_id}`) without a paginated `GET /api/v1/jobs` list route; `My Creations` persists job IDs created or fetched in browser `localStorage`.
- **Windows Machine-Specific Environment Caveats:** `.venv_spleeter` is required on Windows alongside single-thread TensorFlow flags in `scripts/run_spleeter_worker.py` to keep Spleeter 2.4.2 stable.
