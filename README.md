# MoodSync AI

**Hybrid AI Background Music Generation & 3D Mastering Studio** — combining a **Java 17 / Spring Boot 3** public API orchestrator, a **Python FastAPI** audio generation and DSP engine, and a **React / TypeScript / Three.js** interactive mixing workspace.

---

## Project Overview & Problem Statement

Generating AI background music for film, podcasts, games, and creator workflows requires more than calling a generative model endpoint. Raw generated audio often arrives at varying sample rates and loudness levels, may drift in duration or end abruptly, and rarely exposes synchronized instrument stems or honest acoustic verification. Furthermore, separating orchestration/HTTP reliability concerns from heavy Python ML/DSP runtimes keeps the web gateway responsive without forcing Java rewrites of proven Python audio libraries.

**MoodSync AI** solves this with a cleanly decoupled three-tier hybrid architecture:
1. **React + TypeScript Studio (`:5173`)**: Interactive composition console, real-time Web Audio FFT spectrum visualizer, vinyl master player, independent multi-stem mixer (Play, Mute, Solo, Gain, VU meters), and inspection dashboard.
2. **Spring Boot Primary Backend (`:8090`)**: Public REST gateway handling request validation, SSRF-guarded callback URLs, `Idempotency-Key` & `X-Correlation-Id` propagation, health/readiness separation, bounded-memory (`64 KB`) chunked WAV/MP3 streaming with HTTP `Range` / `If-Range`, and consistent upstream error translation.
3. **Python FastAPI AI & Audio Engine (`:8089`)**: Multilingual prompt planning (`MusicPlanner`), instrumental generation (`ElevenLabs music_v2_5`), isolated `spleeter:4stems` subprocess stem separation, duration alignment, ITU-R BS.1770 loudness mastering (`-16.0 LUFS`, `≤ -1.0 dBTP` at `48 kHz`), acoustic & prompt-fidelity validation, and SQLite WAL persistence.

---

## Key Features (Implemented)

- **Three-Tier Hybrid Orchestration:** All frontend API traffic routes through Spring Boot (`:8090`) via Vite's same-origin proxy (`:5173`), while Python FastAPI (`:8089`) executes AI composition, separation, and mastering asynchronously.
- **Intelligent Prompt Planning (`app/planner/`):** Normalizes multilingual prompts, guards against vocal requests and false-positive copyright matches, plans tempo/key/energy curves, and separates required vs. optional vs. excluded instruments.
- **Commercially Usable Generation & 4-Stem Separation (`app/providers/`):** Integrates ElevenLabs `music_v2_5` (paid plan required for live generation) and MIT-licensed Deezer Spleeter 2.4.2 (`spleeter:4stems`) inside an isolated `.venv_spleeter` Python 3.11 subprocess with reversible pre-gain calibration and Windows single-thread TensorFlow stability guards.
- **Broadcast Mastering & Honest Validation (`app/engine/`):** Enforces exact duration with bar-aligned fades, removes DC offset and clicks, exports `48 kHz` 24-bit WAV + MP3 mixes and synchronized stems, and separates `technical_validation_passed`, `stem_separation_passed`, `source_presence_passed`, `prompt_fidelity_passed`, and `vocal_compliance_passed`.
- **Bounded Streaming & HTTP Range Support:** `PythonJobClient` streams audio artifacts from Python through Spring Boot using a `64 KB` pipe (`StreamingResponseBody` + `DataBufferUtils`), supporting `206 Partial Content` seeking and `If-Range` without buffering large WAV files into JVM memory.
- **Security & Reliability Controls:** Minimal Actuator exposure (`/actuator/health` with `show-details: never`), sanitized headers (`Idempotency-Key` ≤ 128 chars, `X-Correlation-Id` ≤ 64 chars, CR/LF rejection), traversal-safe `job_id` & allowlisted `artifact_name` checks, SSRF-hardened `callback_url` checks, and `503`/`504` separation when Python is unreachable or times out.

---

## Architecture Diagram & Three-Tier Communication Flow

```mermaid
flowchart LR
    UI["React Frontend<br/>Vite :5173 · Three.js · Web Audio API"] -->|"/api, /health, /ready<br/>Same-Origin Vite Proxy"| SB["Spring Boot Backend<br/>Java 17 · Spring Boot 3.4.4 :8090"]
    SB -->|"WebClient JSON +<br/>64 KB Stream Pipe"| PY["Python FastAPI Engine<br/>Uvicorn :8089"]
    PY --> JM["JobService & LocalJobExecutor<br/>SQLite WAL (outputs/moodsync.db)"]
    JM --> MP["MusicPlanner<br/>(app/planner/)"]
    MP --> EL["ElevenLabs Music API<br/>(music_v2_5)"]
    EL --> SP["Deezer Spleeter Worker<br/>(.venv_spleeter · 4-stem MIT)"]
    SP --> DSP["Audio DSP & Validator<br/>Duration, Mixing, -16 LUFS, QC Manifest"]
    DSP --> ST["Local Storage<br/>outputs/jobs/&lt;job_id&gt;/"]
    ST -->|"200 / 206 Byte-Range Audio +<br/>Manifest Streaming"| SB
    SB -->|"MixPlayer & StemsConsole"| UI
```

### Component Responsibilities

| Tier | Component | Responsibilities |
|---|---|---|
| **Frontend** | `frontend/` (`:5173`) | Composition controls, 3D WebGL sculptures, live polling, vinyl master player, Web Audio FFT spectrum, independent stem Mute/Solo/Gain mixer, download triggers, degraded `503` service banner |
| **Primary Backend** | `spring-backend/` (`:8090`) | Public REST endpoints, DTO Bean Validation (`422`), SSRF callback guard, header sanitization, correlation ID generation/propagation, `result_urls` rewriting to `:8090`, bounded artifact streaming (`200`/`206`), `/health` vs `/ready` separation |
| **Internal AI/Audio Engine** | `app/` (`:8089`) | Asynchronous job execution (`LocalJobExecutor`), SQLite WAL idempotency & persistence, `MusicPlanner`, ElevenLabs HTTP integration, Spleeter subprocess isolation, DSP mastering, acoustic validation, local filesystem storage, signed webhooks |

---

## Music-Generation Pipeline & Job Lifecycle

1. **Submit (`POST /api/v1/music/jobs`):** Client sends `prompt`, `duration_seconds` (`3–600`), `instrumental`, optional `requested_bpm` (`40–210`), `requested_key`, and `callback_url` (with optional `Idempotency-Key` and `X-Correlation-Id`). Spring Boot validates headers/payload (`422`/`400`) and forwards to Python, returning `202 Accepted` (`status: "queued"`). Reusing an `Idempotency-Key` with a different payload returns `409 Conflict`.
2. **Poll (`GET /api/v1/jobs/{job_id}`):** Frontend polls every `1.5s` while status is `queued` or `processing` (`25%` generation → `50%` stem separation → `70%` audio processing & mastering → `100%` manifest & storage).
3. **Terminal States:** Polling stops on `completed`, `validation_failed` (technical/prompt checks failed, while preserving generated files and diagnostic manifest for inspection), or `failed`.
4. **Retry (`POST /api/v1/jobs/{job_id}/retry`):** Available on `failed` or `validation_failed` jobs; forwards retry to Python without duplicating queue state in Spring Boot.
5. **Stream & Download (`GET /api/v1/jobs/{job_id}/files/{artifact_name}`):** Proxies `mix_wav`, `mix_mp3`, `bass`, `drums`, `harmony`, `guitar`, `piano`, `vocals_residual`, and `manifest` via bounded streaming with `Range` / `If-Range` support.

---

## Technology Stack

- **Primary API Backend:** Java 17 (`17.0.12`), Spring Boot `3.4.4`, Maven (`spring-boot-starter-web`, `spring-boot-starter-validation`, `spring-boot-starter-actuator`, `spring-boot-starter-webflux`), JUnit 5
- **AI & Audio Engine:** Python 3.11, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, SQLite (WAL), ElevenLabs Music API (`music_v2_5`), Deezer Spleeter `2.4.2` (`spleeter:4stems`, MIT), FFmpeg, librosa, soundfile, NumPy, SciPy, pyloudnorm, pytest
- **Frontend Studio:** React 18, TypeScript `5.6`, Vite `6`, Tailwind CSS `3`, Three.js, `@react-three/fiber`, `@react-three/drei`, Framer Motion, Lucide React, Web Audio API, Vitest

---

## API Endpoint Documentation

See [openapi.yaml](openapi.yaml) for the complete OpenAPI 3.1 schema specification. All public routes below are served by Spring Boot on `http://127.0.0.1:8090` (and proxied by Vite on `:5173`).

| Method | Path | Success Status | Error Statuses | Purpose |
|---|---|---|---|---|
| `GET` | `/health` (`GET /api/v1/health`) | `200 OK` | `500` | Spring Boot liveness & non-failing Python engine reachability indicator |
| `GET` | `/ready` (`GET /api/v1/ready`) | `200 OK` | `503` | Deep readiness: `spring_backend`, `python_engine_reachable`, `python_database`, `python_storage` |
| `GET` | `/api/v1/health/python` | `200 OK` | `503`, `504` | Diagnostics fetching Python `/health` + `/ready` |
| `GET` | `/actuator/health` | `200 OK` | `503` | Minimal Spring Boot Actuator status (`show-details: never`) |
| `POST` | `/api/v1/music/jobs` | `202 Accepted` | `400`, `401`, `409`, `422`, `503`, `504` | Queue background generation (`Idempotency-Key`, `X-Correlation-Id`) |
| `GET` | `/api/v1/jobs/{job_id}` | `200 OK` | `400`, `401`, `404`, `502`, `503`, `504` | Job progress, validation breakdown & rewritten `result_urls` |
| `POST` | `/api/v1/jobs/{job_id}/retry` | `202 Accepted` | `400`, `401`, `404`, `409`, `503`, `504` | Re-queue a `failed` or `validation_failed` job |
| `GET` | `/api/v1/jobs/{job_id}/files/{artifact_name}` | `200` / `206` | `400`, `401`, `404`, `409`, `503`, `504` | Stream/download `mix_wav`, `mix_mp3`, `bass`, `drums`, `harmony`, `guitar`, `piano`, `vocals_residual`, `manifest` |

### Request & Response Examples

**Submit Job (`POST /api/v1/music/jobs`):**
```json
{
  "prompt": "Warm acoustic instrumental with piano and upright bass",
  "duration_seconds": 30.0,
  "instrumental": true,
  "requested_bpm": 88.0,
  "requested_key": "C major"
}
```
Response (`202 Accepted`):
```json
{
  "job_id": "173aac38-eba2-4398-abe8-fd436be4fdd4",
  "status": "queued",
  "created_at": "2026-12-25T10:08:23.565386Z",
  "status_url": "/api/v1/jobs/173aac38-eba2-4398-abe8-fd436be4fdd4"
}
```

**Structured Error Envelope (`400` / `404` / `409` / `422` / `503` / `504`):**
```json
{
  "error": {
    "code": "PYTHON_ENGINE_UNAVAILABLE",
    "message": "Unable to communicate with Python engine while fetching job status at http://127.0.0.1:8089",
    "retryable": true,
    "details": null
  }
}
```

---

## Configuration Variables

- **Root template:** [.env.example](.env.example) (copy to `.env`; **never commit `.env`**)
- **Frontend template:** [frontend/.env.example](frontend/.env.example) (leave `VITE_API_BASE_URL=` empty for Vite proxy)

| Variable | Default | Component | Description |
|---|---|---|---|
| `SPRING_BACKEND_PORT` | `8090` | Spring Boot | Public Spring Boot HTTP port |
| `PYTHON_ENGINE_BASE_URL` | `http://127.0.0.1:8089` | Spring Boot | Internal Python FastAPI engine URL |
| `PYTHON_ENGINE_TIMEOUT_MS` | `5000` | Spring Boot | Connect / JSON API request timeout (ms) |
| `PYTHON_ENGINE_STREAM_TIMEOUT_MS` | `120000` | Spring Boot | Streaming audio download timeout (ms) |
| `ELEVENLABS_API_KEY` | *(required)* | Python | ElevenLabs API key for live generation |
| `MUSIC_PROVIDER` / `SEPARATION_PROVIDER` | `elevenlabs` / `spleeter` | Python | Active providers (`ALLOW_MOCK_FALLBACK=false`) |
| `SPLEETER_MODEL` / `SPLEETER_PYTHON` | `spleeter:4stems` / auto | Python | Spleeter model & isolated `.venv_spleeter` interpreter |
| `ENABLE_BASS_REDISTRIBUTION` | `false` | Python | Opt-in upright-bass post-processor (kept off by default) |
| `TARGET_SAMPLE_RATE` / `TARGET_LUFS` / `MAX_TRUE_PEAK_DBTP` | `48000` / `-16.0` / `-1.0` | Python | Broadcast mastering audio targets |
| `OUTPUT_DIR` / `DATABASE_URL` | `outputs` / `sqlite:///./outputs/moodsync.db` | Python | Local job artifact directory & SQLite database |

---

## Windows Installation & Startup Guide (PowerShell)

### Prerequisites
- **Java 17 JDK** (`java -version` → `17.0.x`) and **Apache Maven 3.9+/3.10+**
- **Python 3.11+** and **FFmpeg** on `PATH`
- **Node.js 18+** & **npm**

### 1. First-Time Setup
```powershell
# 1. Create environment file (paste your ELEVENLABS_API_KEY into .env)
cd "M:\SonicFlow AI"
Copy-Item .env.example .env

# 2. Main Python virtual environment
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. Isolated Spleeter Python environment (prevents TF/numpy/httpx conflicts)
python -m venv .venv_spleeter
.\.venv_spleeter\Scripts\python.exe -m pip install "tensorflow==2.12.0" "numpy<2.0.0" "pandas<2.0.0,>=1.3.0" "norbert<0.3.0,>=0.2.1" "ffmpeg-python<0.3.0,>=0.2.0" "httpx[http2]<0.20.0,>=0.19.0" "typer<0.4.0,>=0.3.2" "protobuf<4.24"
.\.venv_spleeter\Scripts\python.exe -m pip install --no-deps spleeter==2.4.2

# 4. Frontend dependencies
cd "M:\SonicFlow AI\frontend"
npm ci
```

### 2. Running All Three Services

Open three PowerShell terminals:

**Terminal 1 — Internal Python Audio Engine (`127.0.0.1:8089`):**
```powershell
cd "M:\SonicFlow AI"
.\.venv\Scripts\python.exe -m uvicorn app.api.app:get_app --factory --host 127.0.0.1 --port 8089
```

**Terminal 2 — Primary Spring Boot Backend (`127.0.0.1:8090`):**
```powershell
cd "M:\SonicFlow AI\spring-backend"
$env:JAVA_HOME = "C:\Program Files\Java\jdk-17"
$env:MAVEN_HOME = "C:\apache-maven-3.10.0"
C:\apache-maven-3.10.0\bin\mvn.cmd spring-boot:run
```

**Terminal 3 — React Studio Frontend (`127.0.0.1:5173`):**
```powershell
cd "M:\SonicFlow AI\frontend"
npm run dev
```

Open **`http://127.0.0.1:5173`** in Chrome.

---

## Testing Instructions (Zero Paid API Calls)

```powershell
# 1. Spring Boot Maven test + package
cd "M:\SonicFlow AI\spring-backend"
$env:JAVA_HOME = "C:\Program Files\Java\jdk-17"
$env:MAVEN_HOME = "C:\apache-maven-3.10.0"
C:\apache-maven-3.10.0\bin\mvn.cmd clean test package

# 2. Python FastAPI, planner & DSP pytest suite
cd "M:\SonicFlow AI"
.\.venv\Scripts\python.exe -m pytest -q --basetemp=".cache\pytest_tmp"

# 3. Frontend Vitest, TypeScript check & production Vite build
cd "M:\SonicFlow AI\frontend"
npm test
npm run build
```

---

## Troubleshooting

- **Maven `ClassNotFoundException: org.codehaus.plexus.classworlds.launcher.Launcher` or wrong JDK:** Ensure `$env:MAVEN_HOME` matches your installed Maven directory (`C:\apache-maven-3.10.0`) and `$env:JAVA_HOME` points to `C:\Program Files\Java\jdk-17`.
- **Port conflict (`8089`, `8090`, or `5173`):** Run `Get-NetTCPConnection -LocalPort 8089,8090,5173 -ErrorAction SilentlyContinue | Select-Object LocalPort,OwningProcess` to identify existing listeners before restarting services.
- **Spleeter Python conflicts:** Always invoke Spleeter via `.venv_spleeter` (configured automatically by `AppConfig`), never install `spleeter` into `.venv`.
- **npm `ENOSPC` when system drive `C:` is low on space:** Check `C:` free space and keep `npm` cache/tmp variables redirected onto `M:\` via user-level `.npmrc` or `$env:TEMP`.

---

## Current Limitations & Planned Improvements

### Implemented vs. Current Limitations
- **4-Stem Separation Grouping:** Default `spleeter:4stems` produces `bass.wav`, `drums.wav`, and grouped `harmony.wav`; piano, guitar, strings, and cello share `harmony.wav` and are honestly reported as grouped rather than independently isolated stems.
- **Automated Objective Validation Only:** `human_listening_verified` remains pending manual review; automated spectral/extraction ratios cannot verify individual instrument identity inside a composite stem.
- **Single-Node Local Execution:** Background execution runs via `LocalJobExecutor` + SQLite WAL inside the Python engine (no Redis, Celery, PostgreSQL, MinIO, or Docker).
- **Direct Single-Job Archive Lookup:** `GET /api/v1/jobs` listing is not implemented; `My Creations` tracks local browser session IDs and supports retrieving any persisted SQLite job by UUID.
- **Static SSRF Defense Scope:** Spring Boot validates literal loopback/link-local/RFC1918/metadata callback URLs cleanly offline; full DNS-rebinding egress inspection at TCP socket connect time is left for a dedicated egress proxy if deployed publicly.

### Planned Future Improvements
- Add paginated job history search endpoints (`GET /api/v1/jobs`) backed by persistent DB queries.
- Support asynchronous non-blocking WebFlux reactive routing across long-running artifact downloads cleanly end-to-end.
- Upgrade JDK runtime to Java 21 LTS once installed on the host.
