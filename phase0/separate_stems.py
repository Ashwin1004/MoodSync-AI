"""Phase 0: Commercially usable source separation into instrument stems.

Licensing audit (verified prior to selection):
1. Deezer Spleeter (`spleeter:4stems` / `spleeter:5stems`):
   - Code & Pre-trained Weights: MIT License (Deezer SA). Commercial use permitted.
   - Selected as the primary local open-source separator.
2. ElevenLabs Stem Separation API (`POST /v1/music/stem-separation`, `six_stems_v1`):
   - Hosted API: Commercial use permitted on paid ElevenLabs tiers.
   - Supported as an optional hosted provider (`--provider elevenlabs`).
3. Meta Demucs (`htdemucs` / `htdemucs_ft`):
   - REJECTED for commercial path: code is MIT, but pre-trained weights are explicitly
     research-only / non-commercial (trained on MUSDB18-HQ containing CC BY-NC-SA tracks).
4. Frequency-band EQ filtering:
   - REJECTED: does not produce genuine instrument stems because instruments overlap in spectrum.
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

import httpx
import numpy as np
import soundfile as sf
from dotenv import load_dotenv


COMMERCIAL_LICENSING_AUDIT = {
    "spleeter": {
        "provider": "deezer_spleeter",
        "model": "spleeter:4stems",
        "code_license": "MIT",
        "weights_license": "MIT",
        "commercial_use_permitted": True,
        "reference": "https://github.com/deezer/spleeter/blob/master/LICENSE",
    },
    "elevenlabs": {
        "provider": "elevenlabs",
        "model": "six_stems_v1",
        "code_license": "Proprietary API",
        "weights_license": "Proprietary Commercial API (paid plans)",
        "commercial_use_permitted": True,
        "reference": "https://elevenlabs.io/service-specific-terms",
    },
    "demucs_rejected": {
        "provider": "facebookresearch_demucs",
        "model": "htdemucs",
        "code_license": "MIT",
        "weights_license": "Non-commercial / research-only (MUSDB18-HQ CC BY-NC-SA)",
        "commercial_use_permitted": False,
        "reference": "https://github.com/facebookresearch/demucs/issues/327",
    },
}


@dataclass
class StemSeparationResult:
    provider: str
    model: str
    commercial_use_permitted: bool
    license_summary: str
    stems: Dict[str, Path]
    sample_rate: int
    duration_s: float
    separation_time_s: float
    notes: list[str]


def _resolve_spleeter_python() -> str:
    """Locate a Python executable that has `spleeter` installed."""
    configured = os.getenv("SPLEETER_PYTHON", "").strip()
    if configured and Path(configured).exists():
        return configured

    repo_root = Path(__file__).resolve().parent.parent
    candidate = repo_root / ".venv_spleeter" / "Scripts" / "python.exe"
    if candidate.exists():
        return str(candidate)
    unix_candidate = repo_root / ".venv_spleeter" / "bin" / "python"
    if unix_candidate.exists():
        return str(unix_candidate)
    return sys.executable


def _align_stem_to_reference(
    stem_path: Path,
    dest_path: Path,
    target_sr: int,
    target_frames: int,
) -> None:
    """Resample (via FFmpeg if needed) and pad/trim stem to exact sample rate and frame count."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    data, sr = sf.read(str(stem_path), dtype="float32", always_2d=True)
    if sr != target_sr:
        tmp_resampled = dest_path.with_suffix(".resampled.wav")
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(stem_path),
            "-ar",
            str(target_sr),
            "-ac",
            "2",
            "-c:a",
            "pcm_f32le",
            str(tmp_resampled),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg resample failed for {stem_path}: {proc.stderr.strip()}")
        data, sr = sf.read(str(tmp_resampled), dtype="float32", always_2d=True)
        tmp_resampled.unlink(missing_ok=True)

    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]

    if len(data) < target_frames:
        pad = np.zeros((target_frames - len(data), 2), dtype=np.float32)
        data = np.vstack([data, pad])
    elif len(data) > target_frames:
        data = data[:target_frames]

    sf.write(str(dest_path), data, target_sr, subtype="PCM_24")


def separate_with_spleeter(
    input_wav: Path,
    stems_dir: Path,
    model_name: str = "spleeter:4stems",
    target_sample_rate: Optional[int] = None,
) -> StemSeparationResult:
    """Run Deezer Spleeter locally via isolated Python environment and align stems."""
    t0 = time.perf_counter()
    input_wav = Path(input_wav).resolve()
    stems_dir = Path(stems_dir).resolve()
    stems_dir.mkdir(parents=True, exist_ok=True)

    ref_info = sf.info(str(input_wav))
    ref_sr = target_sample_rate or int(ref_info.samplerate)
    ref_frames = int(round(ref_info.duration * ref_sr)) if target_sample_rate else int(ref_info.frames)

    spleeter_python = _resolve_spleeter_python()
    repo_root = Path(__file__).resolve().parent.parent
    notes: list[str] = []

    sub_env = os.environ.copy()
    keras_dir = repo_root / ".cache" / "keras"
    keras_dir.mkdir(parents=True, exist_ok=True)
    sub_env.setdefault("KERAS_HOME", str(keras_dir))
    sub_env.setdefault("MODEL_PATH", str(repo_root / "pretrained_models"))

    worker_script = repo_root / "scripts" / "run_spleeter_worker.py"
    with tempfile.TemporaryDirectory(prefix="spleeter_out_") as tmp_dir:
        tmp_out = Path(tmp_dir)
        cmd = [
            spleeter_python,
            str(worker_script),
            "--input",
            str(input_wav),
            "--output-dir",
            str(tmp_out),
            "--model",
            model_name,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=sub_env)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Spleeter failed (exit {proc.returncode}) using '{spleeter_python}':\n{proc.stderr.strip()}"
            )

        stem_subdir = tmp_out
        if not (stem_subdir / "drums.wav").exists():
            raise FileNotFoundError(f"Expected Spleeter output stems missing in: {stem_subdir}")

        mapping = {
            "drums.wav": "drums",
            "bass.wav": "bass",
            "other.wav": "harmony",
            "piano.wav": "piano",
            "vocals.wav": "vocals_residual",
        }
        saved_stems: Dict[str, Path] = {}
        for src_name, canonical_name in mapping.items():
            src_file = stem_subdir / src_name
            if src_file.exists():
                dest_file = stems_dir / f"{canonical_name}.wav"
                _align_stem_to_reference(src_file, dest_file, ref_sr, ref_frames)
                saved_stems[canonical_name] = dest_file

        # Note on instrumental track residual in Spleeter's 4th (`vocals`) mask:
        if "vocals_residual" in saved_stems:
            v_data, _ = sf.read(str(saved_stems["vocals_residual"]), dtype="float32")
            v_rms_db = float(20.0 * np.log10(np.sqrt(np.mean(v_data ** 2)) + 1e-12))
            notes.append(
                f"Spleeter 4-stem `vocals` residual RMS on instrumental input is {v_rms_db:.2f} dBFS "
                "(kept as `vocals_residual.wav` to measure both 3-stem and 4-stem reconstruction)."
            )

    elapsed = round(time.perf_counter() - t0, 3)
    return StemSeparationResult(
        provider="deezer_spleeter",
        model=model_name,
        commercial_use_permitted=True,
        license_summary="MIT License (both Spleeter source code and pre-trained weights)",
        stems=saved_stems,
        sample_rate=ref_sr,
        duration_s=round(ref_frames / ref_sr, 4),
        separation_time_s=elapsed,
        notes=notes,
    )


def separate_with_elevenlabs(
    input_wav: Path,
    stems_dir: Path,
    variation_id: str = "six_stems_v1",
    target_sample_rate: Optional[int] = None,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    timeout_s: float = 180.0,
) -> StemSeparationResult:
    """Separate stems using ElevenLabs `POST /v1/music/stem-separation`."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)
    else:
        load_dotenv(override=False)
    resolved_key = (api_key if api_key is not None else os.getenv("ELEVENLABS_API_KEY", "")).strip()
    if not resolved_key or resolved_key.lower() in {"your_elevenlabs_api_key_here", "changeme", "replace_me"}:
        raise EnvironmentError("ELEVENLABS_API_KEY is required for ElevenLabs stem separation.")
    resolved_base = (base_url or os.getenv("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io")).rstrip("/")

    t0 = time.perf_counter()
    input_wav = Path(input_wav).resolve()
    stems_dir = Path(stems_dir).resolve()
    stems_dir.mkdir(parents=True, exist_ok=True)
    ref_info = sf.info(str(input_wav))
    ref_sr = target_sample_rate or int(ref_info.samplerate)
    ref_frames = int(round(ref_info.duration * ref_sr)) if target_sample_rate else int(ref_info.frames)

    endpoint = f"{resolved_base}/v1/music/stem-separation"
    with open(input_wav, "rb") as fh:
        files = {"file": (input_wav.name, fh, "audio/wav")}
        data = {"stem_variation_id": variation_id, "output_format": "mp3_44100_192"}
        with httpx.Client(timeout=timeout_s) as client:
            resp = client.post(endpoint, headers={"xi-api-key": resolved_key}, files=files, data=data)

    if resp.status_code >= 400:
        raise RuntimeError(f"ElevenLabs stem separation failed ({resp.status_code}): {resp.text[:500]}")

    saved_stems: Dict[str, Path] = {}
    with tempfile.TemporaryDirectory(prefix="el_stems_") as tmp_dir:
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            zf.extractall(tmp_dir)
        for extracted in Path(tmp_dir).rglob("*"):
            if extracted.is_file() and extracted.suffix.lower() in {".wav", ".mp3", ".flac"}:
                stem_key = extracted.stem.lower()
                if stem_key == "other":
                    stem_key = "harmony"
                dest = stems_dir / f"{stem_key}.wav"
                _align_stem_to_reference(extracted, dest, ref_sr, ref_frames)
                saved_stems[stem_key] = dest

    elapsed = round(time.perf_counter() - t0, 3)
    return StemSeparationResult(
        provider="elevenlabs",
        model=variation_id,
        commercial_use_permitted=True,
        license_summary="ElevenLabs Music Terms (commercial rights on paid subscription tiers)",
        stems=saved_stems,
        sample_rate=ref_sr,
        duration_s=round(ref_frames / ref_sr, 4),
        separation_time_s=elapsed,
        notes=[],
    )


def separate_stems(
    input_wav: Path,
    stems_dir: Path,
    provider: Optional[str] = None,
    target_sample_rate: Optional[int] = None,
) -> StemSeparationResult:
    """Dispatch stem separation to the configured commercially licensed provider."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)
    else:
        load_dotenv(override=False)
    selected = (provider or os.getenv("SEPARATION_PROVIDER", "spleeter")).strip().lower()
    if selected == "spleeter":
        model_name = os.getenv("SPLEETER_MODEL", "spleeter:4stems")
        return separate_with_spleeter(
            input_wav=input_wav,
            stems_dir=stems_dir,
            model_name=model_name,
            target_sample_rate=target_sample_rate,
        )
    if selected == "elevenlabs":
        variation = os.getenv("ELEVENLABS_STEM_VARIATION", "six_stems_v1")
        return separate_with_elevenlabs(
            input_wav=input_wav,
            stems_dir=stems_dir,
            variation_id=variation,
            target_sample_rate=target_sample_rate,
        )
    raise ValueError(f"Unsupported separation provider '{selected}'. Use 'spleeter' or 'elevenlabs'.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 0: Separate generated track into instrument stems.")
    parser.add_argument("--input", type=Path, default=Path("phase0/outputs/original.wav"))
    parser.add_argument("--output-dir", type=Path, default=Path("phase0/outputs/stems"))
    parser.add_argument("--provider", default=None, choices=["spleeter", "elevenlabs"])
    parser.add_argument("--sample-rate", type=int, default=48000)
    args = parser.parse_args()

    res = separate_stems(
        input_wav=args.input,
        stems_dir=args.output_dir,
        provider=args.provider,
        target_sample_rate=args.sample_rate,
    )
    print(f"Separated {len(res.stems)} stems via {res.provider} ({res.model}) in {res.separation_time_s}s:")
    for name, path in res.stems.items():
        print(f"  - {name}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
