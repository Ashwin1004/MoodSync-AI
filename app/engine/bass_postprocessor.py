"""Evidence-gated, additive-conserving upright-bass post-processing for Spleeter 4-stem outputs.

This module is strictly opt-in (disabled by default via `ENABLE_BASS_REDISTRIBUTION=false`)
and preserves original Spleeter stems as the fallback whenever evidence is insufficient.
Additive conservation guarantees `(bass + delta) + (harmony - delta) == bass + harmony`,
keeping mix reconstruction intact while never claiming individual timbre verification.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

import librosa
import numpy as np
import soundfile as sf


@dataclass
class BassRedistributionResult:
    applied: bool
    reason: str
    elapsed_s: float
    before_metrics: Dict[str, float] = field(default_factory=dict)
    after_metrics: Dict[str, float] = field(default_factory=dict)
    evidence: Dict[str, Any] = field(default_factory=dict)


def _band_rms_db(mono: np.ndarray, sr: int, lo_hz: float, hi_hz: float) -> float:
    if mono.size == 0:
        return -120.0
    freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
    spec = np.fft.rfft(mono) * ((freqs >= lo_hz) & (freqs < hi_hz))
    y = np.fft.irfft(spec, n=len(mono))
    return round(float(20.0 * np.log10(np.sqrt(np.mean(y ** 2)) + 1e-12)), 2)


def _measure_low_band_state(mix: np.ndarray, bass: np.ndarray, harmony: np.ndarray, sr: int) -> Dict[str, float]:
    n = min(len(mix), len(bass), len(harmony))
    m_mono = np.mean(mix[:n], axis=1)
    b_mono = np.mean(bass[:n], axis=1)
    h_mono = np.mean(harmony[:n], axis=1)

    src_20_120 = _band_rms_db(m_mono, sr, 20.0, 120.0)
    src_20_60 = _band_rms_db(m_mono, sr, 20.0, 60.0)
    src_60_120 = _band_rms_db(m_mono, sr, 60.0, 120.0)
    bass_20_120 = _band_rms_db(b_mono, sr, 20.0, 120.0)
    harm_20_120 = _band_rms_db(h_mono, sr, 20.0, 120.0)

    src_p = 10.0 ** (src_20_120 / 10.0)
    ext_ratio = min(1.0, (10.0 ** (bass_20_120 / 10.0)) / (src_p + 1e-12))
    leak_ratio = min(1.0, (10.0 ** (harm_20_120 / 10.0)) / (src_p + 1e-12))
    return {
        "source_20_60hz_dbfs": src_20_60,
        "source_60_120hz_dbfs": src_60_120,
        "source_20_120hz_dbfs": src_20_120,
        "bass_rms_dbfs": round(float(20.0 * np.log10(np.sqrt(np.mean(bass[:n] ** 2)) + 1e-12)), 2),
        "bass_peak_dbfs": round(float(20.0 * np.log10(float(np.max(np.abs(bass[:n]))) + 1e-12)), 2),
        "harmony_rms_dbfs": round(float(20.0 * np.log10(np.sqrt(np.mean(harmony[:n] ** 2)) + 1e-12)), 2),
        "harmony_peak_dbfs": round(float(20.0 * np.log10(float(np.max(np.abs(harmony[:n]))) + 1e-12)), 2),
        "bass_extraction_ratio": round(ext_ratio, 4),
        "bass_misassigned_to_harmony_ratio": round(leak_ratio, 4),
    }


def apply_evidence_gated_bass_redistribution(
    *,
    mix_path: Path,
    stems: Dict[str, Path],
    bass_requested: bool,
    enabled: bool = True,
    write_output: bool = True,
) -> BassRedistributionResult:
    """Safely redistribute leaked mono-center 30-120 Hz bass fundamentals from harmony to bass when strongly evidenced."""
    t0 = time.perf_counter()
    if "bass" not in stems or "harmony" not in stems:
        return BassRedistributionResult(False, "missing_bass_or_harmony_stem", round(time.perf_counter() - t0, 3))

    mix, sr = sf.read(str(mix_path), dtype="float64", always_2d=True)
    bass, b_sr = sf.read(str(stems["bass"]), dtype="float64", always_2d=True)
    harmony, h_sr = sf.read(str(stems["harmony"]), dtype="float64", always_2d=True)
    if b_sr != sr or h_sr != sr:
        return BassRedistributionResult(False, "sample_rate_mismatch", round(time.perf_counter() - t0, 3))

    before = _measure_low_band_state(mix, bass, harmony, sr)
    if not enabled:
        return BassRedistributionResult(False, "disabled_by_config", round(time.perf_counter() - t0, 3), before, before)
    if not bass_requested:
        return BassRedistributionResult(False, "bass_not_requested", round(time.perf_counter() - t0, 3), before, before)
    if before["source_20_120hz_dbfs"] < -38.0:
        return BassRedistributionResult(False, "insufficient_source_bass_energy", round(time.perf_counter() - t0, 3), before, before)
    if before["bass_extraction_ratio"] >= 0.25 or before["bass_misassigned_to_harmony_ratio"] < 0.35:
        return BassRedistributionResult(
            False, "spleeter_extraction_already_adequate_or_no_harmony_leak", round(time.perf_counter() - t0, 3), before, before
        )

    n = min(len(mix), len(bass), len(harmony))
    harm_n = harmony[:n]
    mid = 0.5 * (harm_n[:, 0] + harm_n[:, 1])
    side = 0.5 * (harm_n[:, 0] - harm_n[:, 1])

    mid_low_db = _band_rms_db(mid, sr, 35.0, 125.0)
    side_low_db = _band_rms_db(side, sr, 35.0, 125.0)
    mid_body_db = _band_rms_db(mid, sr, 180.0, 600.0)
    mid_vs_side_db = round(mid_low_db - side_low_db, 2)
    low_vs_mid_db = round(mid_low_db - mid_body_db, 2)

    evidence: Dict[str, Any] = {
        "mid_low_35_125hz_dbfs": mid_low_db,
        "side_low_35_125hz_dbfs": side_low_db,
        "mid_body_180_600hz_dbfs": mid_body_db,
        "mid_vs_side_low_db": mid_vs_side_db,
        "low_vs_mid_db": low_vs_mid_db,
    }
    if mid_vs_side_db < 0.5:
        return BassRedistributionResult(
            False, "stereo_wide_low_end_not_center_bass", round(time.perf_counter() - t0, 3), before, before, evidence
        )
    if low_vs_mid_db < -4.5:
        return BassRedistributionResult(
            False, "harmony_mid_dominates_insufficient_bass_evidence", round(time.perf_counter() - t0, 3), before, before, evidence
        )

    # Adaptive tonal + prominence soft Wiener mask on Mid channel (30-120 Hz, rolloff to 155 Hz)
    n_fft, hop = 4096, 1024
    Z_mid = librosa.stft(mid.astype(np.float32), n_fft=n_fft, hop_length=hop)
    freqs = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    mag_mid = np.abs(Z_mid)
    mask = np.zeros_like(mag_mid, dtype=np.float32)

    bass_band = (freqs >= 30.0) & (freqs <= 122.0)
    roll_band = (freqs > 122.0) & (freqs <= 155.0)
    mid_band = (freqs >= 180.0) & (freqs <= 600.0)

    sub_mag = mag_mid[bass_band, :]
    if sub_mag.size > 0:
        frame_peak = np.max(sub_mag, axis=0, keepdims=True) + 1e-12
        rel_mag = sub_mag / frame_peak
        mid_ref = np.sqrt(np.mean(mag_mid[mid_band, :] ** 2, axis=0, keepdims=True)) + 1e-12
        low_rms_f = np.sqrt(np.mean(sub_mag ** 2, axis=0, keepdims=True))
        prom_gate = np.clip((low_rms_f / mid_ref - 0.35) / 1.15, 0.0, 1.0)
        soft_m = 0.82 * prom_gate * np.clip(rel_mag ** 1.5, 0.0, 1.0)
        mask[bass_band, :] = soft_m
        roll_w = np.cos(0.5 * np.pi * (freqs[roll_band] - 122.0) / 33.0)[:, None]
        mask[roll_band, :] = 0.30 * roll_w * np.mean(prom_gate)

    delta_mono = librosa.istft(Z_mid * mask, hop_length=hop, length=len(mid)).astype(np.float64)
    delta_stereo = np.column_stack([delta_mono, delta_mono])

    new_bass = bass.copy()
    new_harmony = harmony.copy()
    new_bass[:n] = new_bass[:n] + delta_stereo
    new_harmony[:n] = new_harmony[:n] - delta_stereo

    # Clipping safety check: revert if transfer induces clipping
    if float(np.max(np.abs(new_bass))) > 0.999 or float(np.max(np.abs(new_harmony))) > 0.999:
        return BassRedistributionResult(
            False, "aborted_to_prevent_clipping", round(time.perf_counter() - t0, 3), before, before, evidence
        )

    after = _measure_low_band_state(mix, new_bass, new_harmony, sr)
    evidence["mask_mean"] = round(float(np.mean(mask[bass_band, :])), 4) if sub_mag.size else 0.0
    if write_output:
        sf.write(str(stems["bass"]), new_bass, sr, subtype="PCM_24")
        sf.write(str(stems["harmony"]), new_harmony, sr, subtype="PCM_24")

    return BassRedistributionResult(
        applied=True,
        reason="applied_evidence_gated_mid_bass_mask",
        elapsed_s=round(time.perf_counter() - t0, 3),
        before_metrics=before,
        after_metrics=after,
        evidence=evidence,
    )
