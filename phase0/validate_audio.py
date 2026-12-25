"""Phase 0: Validate audio properties, stem distinctness, and reconstruction error."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict

import librosa
import numpy as np
import pyloudnorm as pyln
import soundfile as sf


def _compute_true_peak_dbtp(audio: np.ndarray, oversample: int = 4) -> float:
    """Estimate true peak (dBTP) using 4x polyphase resampling."""
    from scipy.signal import resample_poly

    if audio.size == 0:
        return -120.0
    upsampled = resample_poly(audio, oversample, 1, axis=0)
    peak = float(np.max(np.abs(upsampled)))
    return float(20.0 * np.log10(peak + 1e-12))


def _compute_lufs(audio: np.ndarray, sample_rate: int) -> float:
    meter = pyln.Meter(sample_rate)
    return float(meter.integrated_loudness(audio))


def _compare_waveforms(reference: np.ndarray, candidate: np.ndarray) -> Dict[str, float]:
    n = min(len(reference), len(candidate))
    ref = reference[:n]
    cand = candidate[:n]
    diff = ref - cand

    rmse = float(np.sqrt(np.mean(diff ** 2)))
    ref_rms = float(np.sqrt(np.mean(ref ** 2)))
    snr_db = float(20.0 * np.log10((ref_rms + 1e-12) / (rmse + 1e-12)))
    max_abs_err = float(np.max(np.abs(diff)))

    ref_flat = ref.reshape(-1)
    cand_flat = cand.reshape(-1)
    if np.std(ref_flat) > 1e-9 and np.std(cand_flat) > 1e-9:
        pearson_r = float(np.corrcoef(ref_flat, cand_flat)[0, 1])
    else:
        pearson_r = 0.0

    return {
        "rmse": round(rmse, 6),
        "snr_db": round(snr_db, 3),
        "max_abs_error": round(max_abs_err, 6),
        "pearson_correlation": round(pearson_r, 6),
    }


def _analyze_stem_features(stem_audio: np.ndarray, sr: int) -> Dict[str, Any]:
    """Compute acoustic descriptors to verify stems represent distinct instrument roles (not EQ splits)."""
    mono = np.mean(stem_audio, axis=1).astype(np.float32)
    rms = float(np.sqrt(np.mean(mono ** 2)))
    rms_db = float(20.0 * np.log10(rms + 1e-12))

    # Spectral centroid, flatness, and onset strength
    centroid = float(np.mean(librosa.feature.spectral_centroid(y=mono, sr=sr)))
    onset_env = librosa.onset.onset_strength(y=mono, sr=sr)
    onset_std = float(np.std(onset_env))
    onset_mean = float(np.mean(onset_env))
    percussive_crest = float(onset_std / (onset_mean + 1e-9))

    # Energy distribution across bass (<250 Hz), mid (250-4000 Hz), high (>4000 Hz)
    spectrum = np.abs(np.fft.rfft(mono)) ** 2
    freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
    total_energy = float(np.sum(spectrum) + 1e-12)
    low_ratio = float(np.sum(spectrum[freqs < 250.0]) / total_energy)
    mid_ratio = float(np.sum(spectrum[(freqs >= 250.0) & (freqs < 4000.0)]) / total_energy)
    high_ratio = float(np.sum(spectrum[freqs >= 4000.0]) / total_energy)

    return {
        "rms_dbfs": round(rms_db, 2),
        "spectral_centroid_hz": round(centroid, 1),
        "transient_percussive_index": round(percussive_crest, 3),
        "energy_ratio_low_lt_250hz": round(low_ratio, 4),
        "energy_ratio_mid_250_4000hz": round(mid_ratio, 4),
        "energy_ratio_high_gt_4000hz": round(high_ratio, 4),
    }


def _compute_pairwise_stem_correlation(stems_audio: Dict[str, np.ndarray]) -> Dict[str, float]:
    names = sorted(stems_audio.keys())
    correlations: Dict[str, float] = {}
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a = stems_audio[names[i]].reshape(-1)
            b = stems_audio[names[j]].reshape(-1)
            n = min(len(a), len(b))
            a, b = a[:n], b[:n]
            if np.std(a) > 1e-9 and np.std(b) > 1e-9:
                corr = float(np.corrcoef(a, b)[0, 1])
            else:
                corr = 0.0
            correlations[f"{names[i]}__vs__{names[j]}"] = round(corr, 5)
    return correlations


def validate_phase0_outputs(
    original_wav: Path,
    stems_dir: Path,
    reconstructed_wav: Path,
    metadata: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Run all Phase 0 measurements and return a structured validation report."""
    orig_audio, orig_sr = sf.read(str(original_wav), dtype="float64", always_2d=True)
    orig_duration = len(orig_audio) / orig_sr

    recon_audio, recon_sr = sf.read(str(reconstructed_wav), dtype="float64", always_2d=True)
    recon_duration = len(recon_audio) / recon_sr

    stem_files = sorted(stems_dir.glob("*.wav"))
    stem_reports: Dict[str, Any] = {}
    stems_audio: Dict[str, np.ndarray] = {}

    for sf_path in stem_files:
        s_audio, s_sr = sf.read(str(sf_path), dtype="float64", always_2d=True)
        stems_audio[sf_path.stem] = s_audio
        s_dur = len(s_audio) / s_sr
        s_peak = float(20.0 * np.log10(np.max(np.abs(s_audio)) + 1e-12))
        stem_reports[sf_path.stem] = {
            "path": str(sf_path),
            "sample_rate": int(s_sr),
            "duration_s": round(s_dur, 4),
            "duration_diff_from_original_s": round(abs(s_dur - orig_duration), 5),
            "sample_rate_matches_original": int(s_sr) == int(orig_sr),
            "peak_dbfs": round(s_peak, 3),
            "clipped_samples": int(np.sum(np.abs(s_audio) > 1.0)),
            "features": _analyze_stem_features(s_audio, s_sr),
        }

    # Check both 3-stem reconstruction (without vocals_residual) and all-stem reconstruction
    recon_vs_orig = _compare_waveforms(orig_audio, recon_audio)
    all_sum = None
    for name, s_audio in stems_audio.items():
        all_sum = s_audio.copy() if all_sum is None else (all_sum[:len(s_audio)] + s_audio[:len(all_sum)])
    all_stems_vs_orig = _compare_waveforms(orig_audio, all_sum) if all_sum is not None else {}

    primary_stems = [k for k in stems_audio if k != "vocals_residual"]
    all_durations_match = all(
        stem_reports[k]["duration_diff_from_original_s"] <= 0.05 for k in stem_reports
    )
    all_sr_match = all(stem_reports[k]["sample_rate_matches_original"] for k in stem_reports)

    orig_peak_dbfs = float(20.0 * np.log10(np.max(np.abs(orig_audio)) + 1e-12))
    recon_peak_dbfs = float(20.0 * np.log10(np.max(np.abs(recon_audio)) + 1e-12))

    report: Dict[str, Any] = {
        "original": {
            "path": str(original_wav),
            "sample_rate": int(orig_sr),
            "channels": int(orig_audio.shape[1]),
            "duration_s": round(orig_duration, 4),
            "integrated_lufs": round(_compute_lufs(orig_audio, orig_sr), 2),
            "true_peak_dbtp": round(_compute_true_peak_dbtp(orig_audio), 2),
            "peak_dbfs": round(orig_peak_dbfs, 3),
            "clipped_samples": int(np.sum(np.abs(orig_audio) > 1.0)),
        },
        "stems": {
            "count_total": len(stem_reports),
            "count_primary_instrumental": len(primary_stems),
            "all_sample_rates_match": all_sr_match,
            "all_durations_within_50ms": all_durations_match,
            "pairwise_waveform_correlations": _compute_pairwise_stem_correlation(stems_audio),
            "details": stem_reports,
        },
        "reconstructed": {
            "path": str(reconstructed_wav),
            "sample_rate": int(recon_sr),
            "duration_s": round(recon_duration, 4),
            "integrated_lufs": round(_compute_lufs(recon_audio, recon_sr), 2),
            "true_peak_dbtp": round(_compute_true_peak_dbtp(recon_audio), 2),
            "peak_dbfs": round(recon_peak_dbfs, 3),
            "clipped_samples": int(np.sum(np.abs(recon_audio) > 1.0)),
            "reconstruction_error_vs_original": recon_vs_orig,
            "all_separated_stems_sum_vs_original": all_stems_vs_orig,
        },
        "listening_quality_checklist": [
            {
                "item": "Instrumental purity",
                "check": "Listen to original.wav and all stems: confirm zero vocals, singing, or speech.",
                "status": "pending_human_listen",
            },
            {
                "item": "Drum stem isolation",
                "check": "Listen to stems/drums.wav: confirm transients/percussion dominate without heavy melodic bleed.",
                "status": "pending_human_listen",
            },
            {
                "item": "Bass stem isolation",
                "check": "Listen to stems/bass.wav: confirm low-end bassline is clear without hi-hat or chord bleed.",
                "status": "pending_human_listen",
            },
            {
                "item": "Harmony/Other stem isolation",
                "check": "Listen to stems/harmony.wav: confirm piano/strings/pads are natural without metallic phase artifacts.",
                "status": "pending_human_listen",
            },
            {
                "item": "Mix reconstruction A/B",
                "check": "Compare original.wav vs reconstructed.wav for phase cancellation, level shifts, or missing leads.",
                "status": "pending_human_listen",
            },
            {
                "item": "Ending and clicks",
                "check": "Listen to last 3 seconds and full track for hard cuts, clicks, or digital distortion.",
                "status": "pending_human_listen",
            },
        ],
    }
    if metadata:
        report["experiment_metadata"] = metadata
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 0: Validate generated audio, stems, and reconstruction.")
    parser.add_argument("--original", type=Path, default=Path("phase0/outputs/original.wav"))
    parser.add_argument("--stems-dir", type=Path, default=Path("phase0/outputs/stems"))
    parser.add_argument("--reconstructed", type=Path, default=Path("phase0/outputs/reconstructed.wav"))
    parser.add_argument("--report", type=Path, default=Path("phase0/outputs/phase0_report.json"))
    args = parser.parse_args()

    report = validate_phase0_outputs(
        original_wav=args.original,
        stems_dir=args.stems_dir,
        reconstructed_wav=args.reconstructed,
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote validation report: {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
