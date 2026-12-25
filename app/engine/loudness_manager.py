"""ITU-R BS.1770 loudness normalization, true-peak protection, and MP3 export."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.ndimage import uniform_filter1d
from scipy.signal import resample_poly

from app.config import AudioProcessingError


@dataclass
class LoudnessResult:
    mix_wav_path: Path
    mix_mp3_path: Path
    stem_gains: Dict[str, float]
    integrated_lufs: float
    true_peak_dbtp: float
    target_lufs: float
    max_true_peak_dbtp: float
    gain_applied_db: float
    limiter_applied: bool
    processing_notes: List[str]


def measure_true_peak_dbtp(audio: np.ndarray, oversample: int = 4) -> float:
    """Measure true peak (dBTP) using 4x polyphase oversampling."""
    if audio.size == 0:
        return -120.0
    upsampled = resample_poly(audio, oversample, 1, axis=0)
    peak = float(np.max(np.abs(upsampled)))
    return float(20.0 * np.log10(peak + 1e-12))


def measure_integrated_lufs(audio: np.ndarray, sample_rate: int) -> float:
    meter = pyln.Meter(sample_rate)
    return float(meter.integrated_loudness(audio))


def export_mp3(wav_path: Path, mp3_path: Path, bitrate: str = "192k") -> Path:
    mp3_path = Path(mp3_path)
    mp3_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(wav_path),
        "-codec:a",
        "libmp3lame",
        "-b:a",
        bitrate,
        str(mp3_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise AudioProcessingError(f"FFmpeg MP3 export failed: {proc.stderr.strip()}")
    return mp3_path


class LoudnessManager:
    """Normalizes mix and stems synchronously to -16 LUFS and <= -1 dBTP while preserving sum(stems) == mix."""

    def normalize_and_export(
        self,
        stems: Dict[str, Path],
        stem_gains: Dict[str, float],
        mix_wav_path: Path,
        mix_mp3_path: Path,
        target_lufs: float = -16.0,
        max_true_peak_dbtp: float = -1.0,
        sample_rate: int = 48000,
    ) -> LoudnessResult:
        notes: List[str] = []
        mix_audio, sr = sf.read(str(mix_wav_path), dtype="float64", always_2d=True)
        if sr != sample_rate:
            raise AudioProcessingError(f"Mix sample rate {sr} != {sample_rate}.")

        current_lufs = measure_integrated_lufs(mix_audio, sr)
        if not np.isfinite(current_lufs):
            # Silence guard
            current_lufs = -70.0
            gain_db = 0.0
            notes.append("Mix is near-silent (-inf LUFS); skipped loudness boost.")
        else:
            gain_db = target_lufs - current_lufs

        linear_gain = 10.0 ** (gain_db / 20.0)
        scaled_mix = mix_audio * linear_gain
        updated_gains = {k: float(v) * linear_gain for k, v in stem_gains.items()}

        # Check true peak after linear LUFS gain
        tp_after_gain = measure_true_peak_dbtp(scaled_mix)
        limiter_applied = False

        if tp_after_gain > max_true_peak_dbtp:
            # Apply a smooth lookahead gain-reduction envelope identically to BOTH mix and every stem
            # so that (a) True Peak <= max_true_peak_dbtp, (b) LUFS stays within +-1 LU, and
            # (c) sum(updated_gains[s] * stem_s) == mix strictly holds!
            ceiling_linear = 10.0 ** ((max_true_peak_dbtp - 0.15) / 20.0)  # small safety margin below -1.0 dBTP
            inst_abs = np.max(np.abs(scaled_mix), axis=1)
            # 10 ms lookahead peak hold + 60 ms smooth release
            from scipy.ndimage import maximum_filter1d

            lookahead_win = max(1, int(0.015 * sr))
            peak_env = maximum_filter1d(inst_abs, size=lookahead_win)
            desired_gain = np.minimum(1.0, ceiling_linear / np.maximum(peak_env, 1e-12))
            smooth_win = max(1, int(0.025 * sr))
            gain_curve = uniform_filter1d(desired_gain, size=smooth_win)
            gain_curve = np.minimum(gain_curve, ceiling_linear / np.maximum(inst_abs, 1e-12))

            # Apply shared gain_curve to all stems and recompute scaled_mix identically
            rebuilt_mix = np.zeros_like(scaled_mix)
            for name, path in stems.items():
                s_arr, _ = sf.read(str(path), dtype="float64", always_2d=True)
                s_limited = s_arr * gain_curve[:, None]
                sf.write(str(path), s_limited.astype(np.float32), sr, subtype="PCM_24")
                rebuilt_mix += s_limited * updated_gains[name]

            scaled_mix = rebuilt_mix
            limiter_applied = True
            notes.append(
                f"Applied synchronous true-peak lookahead gain envelope across mix and all stems "
                f"(pre-limit TP={tp_after_gain:.2f} dBTP -> post-limit TP={measure_true_peak_dbtp(scaled_mix):.2f} dBTP)."
            )

            # Re-verify integrated LUFS; if limiting dropped LUFS slightly, apply a small residual trim if headroom permits
            post_lufs = measure_integrated_lufs(scaled_mix, sr)
            if np.isfinite(post_lufs) and abs(post_lufs - target_lufs) > 0.5:
                headroom_db = (max_true_peak_dbtp - 0.1) - measure_true_peak_dbtp(scaled_mix)
                needed_db = target_lufs - post_lufs
                adj_db = min(needed_db, headroom_db)
                if adj_db > 0.05:
                    adj_lin = 10.0 ** (adj_db / 20.0)
                    scaled_mix *= adj_lin
                    updated_gains = {k: v * adj_lin for k, v in updated_gains.items()}

        # If we did NOT limit, make sure stems themselves stay clean float32 PCM_24;
        # we only update manifest stem_gains (OR keep stems normalized and store gains cleanly).
        #Wait: check if updated_gains * stem_peak could look huge or if normalizing stem files directly is cleaner!
        # Actually, keeping stem WAVs at comfortable audible levels (~ -16 to -22 LUFS) by applying `linear_gain`
        # to the stem WAVs too makes playing an individual stem on its own pleasant and audible AND keeps manifest gains ~1.0!
        if not limiter_applied:
            rebuilt_mix = np.zeros_like(scaled_mix)
            for name, path in stems.items():
                s_arr, _ = sf.read(str(path), dtype="float64", always_2d=True)
                s_scaled = s_arr * linear_gain
                sf.write(str(path), s_scaled.astype(np.float32), sr, subtype="PCM_24")
                rebuilt_mix += s_scaled * stem_gains[name]
            scaled_mix = rebuilt_mix
            updated_gains = {k: round(float(v), 8) for k, v in stem_gains.items()}
        else:
            # Also fold scalar linear_gain into stems so manifest stem_gains remain clean (~1.0)!
            rebuilt_mix = np.zeros_like(scaled_mix)
            for name, path in stems.items():
                s_arr, _ = sf.read(str(path), dtype="float64", always_2d=True)
                s_scaled = s_arr * linear_gain
                sf.write(str(path), s_scaled.astype(np.float32), sr, subtype="PCM_24")
                rebuilt_mix += s_scaled * stem_gains[name]
            scaled_mix = rebuilt_mix
            updated_gains = {k: round(float(v), 8) for k, v in stem_gains.items()}

        # Final true-peak safety check (handles PCM_24 rounding)
        final_tp = measure_true_peak_dbtp(scaled_mix)
        if final_tp > max_true_peak_dbtp:
            trim_lin = 10.0 ** ((max_true_peak_dbtp - 0.1 - final_tp) / 20.0)
            scaled_mix *= trim_lin
            for name, path in stems.items():
                s_arr, _ = sf.read(str(path), dtype="float64", always_2d=True)
                sf.write(str(path), (s_arr * trim_lin).astype(np.float32), sr, subtype="PCM_24")
            final_tp = measure_true_peak_dbtp(scaled_mix)

        final_lufs = measure_integrated_lufs(scaled_mix, sr)
        sf.write(str(mix_wav_path), scaled_mix.astype(np.float32), sr, subtype="PCM_24")
        export_mp3(mix_wav_path, mix_mp3_path)

        return LoudnessResult(
            mix_wav_path=mix_wav_path,
            mix_mp3_path=mix_mp3_path,
            stem_gains=updated_gains,
            integrated_lufs=round(final_lufs, 3) if np.isfinite(final_lufs) else -70.0,
            true_peak_dbtp=round(final_tp, 3),
            target_lufs=target_lufs,
            max_true_peak_dbtp=max_true_peak_dbtp,
            gain_applied_db=round(gain_db, 3),
            limiter_applied=limiter_applied,
            processing_notes=notes,
        )
