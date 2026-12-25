"""Commercially usable stem separation adapters (Deezer Spleeter MIT & factory)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import soundfile as sf

from app.config import AppConfig, ConfigurationError, ProviderError, get_logger
from app.providers.base import SeparationOutput, SeparationProvider

logger = get_logger(__name__)


def _format_worker_failure(stderr: str, stdout: str) -> str:
    """Extract the actionable Python traceback or exception instead of TensorFlow deprecation banners."""
    combined = (stderr or "").strip()
    for marker in ("Traceback (most recent call last):", "Fatal Python error:"):
        idx = combined.rfind(marker)
        if idx != -1:
            snippet = combined[idx:].strip()
            return snippet[-1200:] if len(snippet) > 1200 else snippet

    filtered_lines = [
        line
        for line in combined.splitlines()
        if line.strip()
        and not line.lstrip().startswith("WARNING:tensorflow:")
        and "Use tf.keras instead." not in line
        and not line.lstrip().startswith("Instructions for updating:")
    ]
    if filtered_lines:
        joined = "\n".join(filtered_lines).strip()
        return joined[-1200:] if len(joined) > 1200 else joined
    if combined:
        return combined[-1200:] if len(combined) > 1200 else combined
    out_clean = (stdout or "").strip()
    return (out_clean[-800:] if out_clean else "No stderr/stdout captured from separation worker.")


def _align_wav_frames(src: Path, target_sr: int, target_frames: int) -> np.ndarray:
    data, sr = sf.read(str(src), dtype="float32", always_2d=True)
    if sr != target_sr:
        tmp = src.with_suffix(".resampled.wav")
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-ar",
            str(target_sr),
            "-ac",
            "2",
            "-c:a",
            "pcm_f32le",
            str(tmp),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise ProviderError(f"FFmpeg stem resampling failed: {proc.stderr.strip()}", retryable=False)
        data, sr = sf.read(str(tmp), dtype="float32", always_2d=True)
        tmp.unlink(missing_ok=True)

    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]

    if len(data) < target_frames:
        data = np.vstack([data, np.zeros((target_frames - len(data), 2), dtype=np.float32)])
    elif len(data) > target_frames:
        data = data[:target_frames]
    return data


class SpleeterSeparationProvider(SeparationProvider):
    """Local neural stem separation using Deezer Spleeter (MIT-licensed code and weights)."""

    name = "deezer_spleeter"

    def __init__(self, config: AppConfig):
        self.config = config

    def separate(
        self,
        input_wav_path: Path,
        stems_dir: Path,
        target_sample_rate: int = 48000,
    ) -> SeparationOutput:
        t0 = time.perf_counter()
        input_wav_path = Path(input_wav_path).resolve()
        stems_dir = Path(stems_dir).resolve()
        stems_dir.mkdir(parents=True, exist_ok=True)

        if not input_wav_path.exists() or not input_wav_path.is_file():
            raise ProviderError(
                f"Input audio file missing prior to separation: {input_wav_path}",
                code="INVALID_AUDIO_INPUT",
                retryable=False,
            )
        if input_wav_path.stat().st_size <= 44:
            raise ProviderError(
                f"Input audio file is empty or corrupt ({input_wav_path.stat().st_size} bytes): {input_wav_path}",
                code="INVALID_AUDIO_INPUT",
                retryable=False,
            )

        try:
            ref_info = sf.info(str(input_wav_path))
        except Exception as exc:
            raise ProviderError(
                f"Unable to read input WAV metadata before separation: {exc}",
                code="INVALID_AUDIO_INPUT",
                retryable=False,
            ) from exc
        if ref_info.frames <= 0 or ref_info.samplerate <= 0:
            raise ProviderError(
                f"Input audio contains no valid frames (frames={ref_info.frames}, sr={ref_info.samplerate}).",
                code="INVALID_AUDIO_INPUT",
                retryable=False,
            )
        target_frames = int(round(ref_info.duration * target_sample_rate))
        warnings: List[str] = []

        repo_root = Path(__file__).resolve().parent.parent.parent
        workspace_tmp = repo_root / ".cache" / "tmp"
        workspace_tmp.mkdir(parents=True, exist_ok=True)
        sub_env = os.environ.copy()
        keras_dir = repo_root / ".cache" / "keras"
        keras_dir.mkdir(parents=True, exist_ok=True)
        sub_env["KERAS_HOME"] = str(keras_dir)
        sub_env["MODEL_PATH"] = str(repo_root / "pretrained_models")
        # Keep subprocess temp/scratch files on workspace drive (avoids C: Errno 28 full-disk errors)
        sub_env["TMP"] = str(workspace_tmp)
        sub_env["TEMP"] = str(workspace_tmp)
        sub_env["TMPDIR"] = str(workspace_tmp)
        # Mitigate TensorFlow 2.12 Windows native 0xC0000409 stack-buffer/thread-pool aborts in oneDNN
        sub_env.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
        sub_env.setdefault("OMP_NUM_THREADS", "1")
        sub_env.setdefault("MKL_NUM_THREADS", "1")
        sub_env.setdefault("OPENBLAS_NUM_THREADS", "1")
        sub_env.setdefault("NUMEXPR_NUM_THREADS", "1")
        sub_env.setdefault("TF_NUM_INTRAOP_THREADS", "1")
        sub_env.setdefault("TF_NUM_INTEROP_THREADS", "1")
        sub_env.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

        if shutil.which("ffmpeg") is None:
            raise ProviderError(
                "FFmpeg binary was not found on PATH; Spleeter stem separation cannot decode or resample audio.",
                code="FFMPEG_MISSING",
                retryable=False,
            )

        spleeter_python = self.config.spleeter_python
        if not spleeter_python:
            candidate_win = repo_root / ".venv_spleeter" / "Scripts" / "python.exe"
            candidate_posix = repo_root / ".venv_spleeter" / "bin" / "python"
            spleeter_python = str(candidate_win if candidate_win.exists() else (candidate_posix if candidate_posix.exists() else sys.executable))

        worker_script = repo_root / "scripts" / "run_spleeter_worker.py"
        with tempfile.TemporaryDirectory(prefix="spleeter_sep_", dir=str(workspace_tmp)) as tmp_dir:
            tmp_out = Path(tmp_dir)
            cmd = [
                spleeter_python,
                "-X",
                "faulthandler",
                str(worker_script),
                "--input",
                str(input_wav_path),
                "--output-dir",
                str(tmp_out),
                "--model",
                self.config.spleeter_model,
            ]
            proc = None
            max_subprocess_attempts = 2
            for sub_attempt in range(1, max_subprocess_attempts + 1):
                proc = subprocess.run(cmd, capture_output=True, text=True, env=sub_env)
                if proc.returncode == 0:
                    break
                is_native_crash = proc.returncode < 0 or proc.returncode >= 0x80000000
                exit_hex = f"0x{proc.returncode & 0xFFFFFFFF:08X}"
                logger.error(
                    "Spleeter worker subprocess failed",
                    extra={
                        "provider": self.name,
                        "step": "separate",
                        "status": f"exit_{proc.returncode}_{exit_hex}",
                    },
                )
                logger.error(
                    f"Spleeter full stdout: {(proc.stdout or '').strip()!r} | "
                    f"Spleeter full stderr: {(proc.stderr or '').strip()}",
                    extra={"provider": self.name, "step": "separate"},
                )
                if is_native_crash and sub_attempt < max_subprocess_attempts:
                    logger.warning(
                        f"Spleeter worker exited natively (exit {proc.returncode} / {exit_hex}); retrying once safely.",
                        extra={"provider": self.name, "step": "separate"},
                    )
                    continue
                summary = _format_worker_failure(proc.stderr or "", proc.stdout or "")
                raise ProviderError(
                    f"Spleeter separation failed (exit {proc.returncode} / {exit_hex}): {summary}",
                    code="SEPARATION_FAILED",
                    retryable=is_native_crash,
                    details={"exit_code": proc.returncode, "exit_hex": exit_hex},
                )

            out_subdir = tmp_out
            required_raw = ("drums.wav", "bass.wav", "other.wav")
            missing_raw = [fname for fname in required_raw if not (out_subdir / fname).exists()]
            if missing_raw:
                raise ProviderError(
                    f"Spleeter separation output missing expected stem files ({', '.join(missing_raw)}) at {out_subdir}",
                    code="SEPARATION_FAILED",
                    retryable=True,
                )

            worker_meta: Dict[str, object] = {}
            meta_file = out_subdir / "_spleeter_meta.json"
            if meta_file.exists():
                try:
                    worker_meta = json.loads(meta_file.read_text(encoding="utf-8"))
                except Exception:
                    worker_meta = {}

            drums = _align_wav_frames(out_subdir / "drums.wav", target_sample_rate, target_frames)
            bass = _align_wav_frames(out_subdir / "bass.wav", target_sample_rate, target_frames)
            harmony = _align_wav_frames(out_subdir / "other.wav", target_sample_rate, target_frames)

            # Check `vocals.wav` residual on instrumental tracks:
            vocals_path = out_subdir / "vocals.wav"
            vocal_bleed_db = -120.0
            vocal_speech_band_ratio = 0.0
            if vocals_path.exists():
                vocals_bleed = _align_wav_frames(vocals_path, target_sample_rate, target_frames)
                vocal_bleed_db = float(20.0 * np.log10(np.sqrt(np.mean(vocals_bleed ** 2)) + 1e-12))
                v_mono = np.mean(vocals_bleed, axis=1)
                v_spec = np.abs(np.fft.rfft(v_mono)) ** 2
                v_freqs = np.fft.rfftfreq(len(v_mono), d=1.0 / target_sample_rate)
                vocal_speech_band_ratio = float(
                    np.sum(v_spec[(v_freqs >= 300.0) & (v_freqs <= 3400.0)]) / (np.sum(v_spec) + 1e-12)
                )
                if self.config.merge_vocal_bleed_into_harmony:
                    harmony = harmony + vocals_bleed
                    if vocal_bleed_db > -35.0:
                        warnings.append(
                            f"Spleeter's 4th (`vocals`) mask captured {vocal_bleed_db:.1f} dBFS of melodic instrumental "
                            "energy; merged into `harmony.wav` to preserve full instrumental mix energy."
                        )

            stems_arrays: Dict[str, np.ndarray] = {
                "drums": drums,
                "bass": bass,
                "harmony": harmony,
            }
            if (out_subdir / "piano.wav").exists():
                piano = _align_wav_frames(out_subdir / "piano.wav", target_sample_rate, target_frames)
                stems_arrays["harmony"] = stems_arrays["harmony"] + piano

        saved_paths: Dict[str, Path] = {}
        for stem_name, arr in stems_arrays.items():
            dest = stems_dir / f"{stem_name}.wav"
            sf.write(str(dest), arr, target_sample_rate, subtype="PCM_24")
            saved_paths[stem_name] = dest

        vocals_residual_dest: Optional[str] = None
        if vocals_path.exists():
            residual_path = stems_dir / "vocals_residual.wav"
            sf.write(str(residual_path), vocals_bleed, target_sample_rate, subtype="PCM_24")
            vocals_residual_dest = str(residual_path)

        elapsed = round(time.perf_counter() - t0, 3)
        logger.info(
            "Spleeter stem separation complete",
            extra={"provider": self.name, "step": "separate", "duration_s": round(target_frames / target_sample_rate, 3)},
        )
        return SeparationOutput(
            stems=saved_paths,
            provider=self.name,
            model=self.config.spleeter_model,
            sample_rate=target_sample_rate,
            duration_s=round(target_frames / target_sample_rate, 4),
            separation_time_s=elapsed,
            cost_estimate_usd=0.0,
            license_info={
                "commercial_use_permitted": True,
                "code_license": "MIT",
                "weights_license": "MIT",
                "source_url": "https://github.com/deezer/spleeter/blob/master/LICENSE",
            },
            warnings=warnings,
            metadata={
                "vocal_mask_residual_dbfs": round(vocal_bleed_db, 2),
                "vocal_mask_speech_band_ratio": round(vocal_speech_band_ratio, 4),
                "vocals_residual_path": vocals_residual_dest,
                "stem_mapping": {
                    "drums": "drums.wav",
                    "bass": "bass.wav",
                    "harmony": "other.wav (+ vocals residual if merged)"
                    if self.config.merge_vocal_bleed_into_harmony
                    else "other.wav",
                    "vocals_residual": "vocals.wav",
                },
                "spleeter_worker_diagnostics": worker_meta,
            },
        )


def create_separation_provider(config: AppConfig) -> SeparationProvider:
    selected = config.separation_provider
    if selected == "spleeter":
        return SpleeterSeparationProvider(config)
    if selected == "elevenlabs":
        from app.providers.elevenlabs_provider import ElevenLabsSeparationProvider

        return ElevenLabsSeparationProvider(config)
    if selected == "mock":
        from app.providers.mock_provider import MockSeparationProvider

        return MockSeparationProvider(config)
    raise ConfigurationError(f"Unknown SEPARATION_PROVIDER '{selected}'.")
