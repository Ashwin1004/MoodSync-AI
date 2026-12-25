"""Offline A/B listening evaluation for evidence-gated bass redistribution on existing jobs."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import soundfile as sf

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.engine.bass_postprocessor import apply_evidence_gated_bass_redistribution
from app.engine.loudness_manager import measure_integrated_lufs, measure_true_peak_dbtp


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _resolve_job_dir(jobs_root: Path, prefix: str) -> Path:
    matches = [p for p in jobs_root.iterdir() if p.is_dir() and p.name.startswith(prefix)]
    if not matches:
        raise FileNotFoundError(f"No job directory found matching '{prefix}' under {jobs_root}")
    return matches[0]


def _measure_mix_and_recon(mix_path: Path, ref_arr: np.ndarray, ref_sr: int) -> Dict[str, Any]:
    arr, sr = sf.read(str(mix_path), dtype="float64", always_2d=True)
    n = min(len(arr), len(ref_arr))
    a = arr[:n]
    r = ref_arr[:n]
    diff = r - a
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    ref_rms = float(np.sqrt(np.mean(r ** 2)))
    snr_db = float(20.0 * np.log10((ref_rms + 1e-12) / (rmse + 1e-12)))
    rms_db = float(20.0 * np.log10(np.sqrt(np.mean(a ** 2)) + 1e-12))
    peak_db = float(20.0 * np.log10(float(np.max(np.abs(a))) + 1e-12))
    lufs = measure_integrated_lufs(a, sr)
    tp = measure_true_peak_dbtp(a)
    clipped = int(np.sum(np.abs(a) > 1.0))
    return {
        "duration_s": round(len(arr) / sr, 4),
        "sample_rate": int(sr),
        "rms_dbfs": round(rms_db, 2),
        "peak_dbfs": round(peak_db, 2),
        "true_peak_dbtp": round(tp, 3),
        "integrated_lufs": round(lufs, 3) if np.isfinite(lufs) else -70.0,
        "clipped_samples": clipped,
        "reconstruction_snr_db": round(snr_db, 2),
        "reconstruction_rmse": round(rmse, 8),
    }


def run_ab_evaluation(
    job_prefixes: Optional[List[str]] = None,
    *,
    jobs_root: Path = REPO_ROOT / "outputs" / "jobs",
    eval_dir: Path = REPO_ROOT / "outputs" / "ab_bass_evaluation",
) -> Path:
    prefixes = job_prefixes or ["9ac63d67", "0cf7c809"]
    eval_dir.mkdir(parents=True, exist_ok=True)
    report_jobs: Dict[str, Any] = {}

    for pref in prefixes:
        src_dir = _resolve_job_dir(jobs_root, pref)
        src_mix = src_dir / "mix.wav"
        src_stems = {
            "bass": src_dir / "stems" / "bass.wav",
            "harmony": src_dir / "stems" / "harmony.wav",
            "drums": src_dir / "stems" / "drums.wav",
        }
        before_hashes = {
            "mix.wav": _sha256(src_mix),
            **{f"stems/{k}.wav": _sha256(p) for k, p in src_stems.items()},
        }

        out_job_dir = eval_dir / src_dir.name
        out_job_dir.mkdir(parents=True, exist_ok=True)

        # Copy untouched originals side by side
        copy_mix = out_job_dir / "source_mix.wav"
        orig_bass = out_job_dir / "original_bass.wav"
        orig_harm = out_job_dir / "original_harmony.wav"
        orig_drums = out_job_dir / "original_drums.wav"
        shutil.copy2(src_mix, copy_mix)
        shutil.copy2(src_stems["bass"], orig_bass)
        shutil.copy2(src_stems["harmony"], orig_harm)
        shutil.copy2(src_stems["drums"], orig_drums)

        # Reconstruct original mix
        ref_arr, sr = sf.read(str(src_mix), dtype="float64", always_2d=True)
        ob_arr, _ = sf.read(str(orig_bass), dtype="float64", always_2d=True)
        oh_arr, _ = sf.read(str(orig_harm), dtype="float64", always_2d=True)
        od_arr, _ = sf.read(str(orig_drums), dtype="float64", always_2d=True)
        n_orig = min(len(ob_arr), len(oh_arr), len(od_arr))
        orig_recon_arr = ob_arr[:n_orig] + oh_arr[:n_orig] + od_arr[:n_orig]
        orig_recon_path = out_job_dir / "original_reconstructed_mix.wav"
        sf.write(str(orig_recon_path), orig_recon_arr, sr, subtype="PCM_24")

        # Prepare enhanced copies and apply evidence-gated bass redistribution strictly in eval_dir
        enh_bass = out_job_dir / "enhanced_bass.wav"
        enh_harm = out_job_dir / "enhanced_harmony.wav"
        shutil.copy2(orig_bass, enh_bass)
        shutil.copy2(orig_harm, enh_harm)

        pp_res = apply_evidence_gated_bass_redistribution(
            mix_path=copy_mix,
            stems={"bass": enh_bass, "harmony": enh_harm, "drums": orig_drums},
            bass_requested=True,
            enabled=True,
            write_output=True,
        )

        # Reconstruct enhanced mix
        eb_arr, _ = sf.read(str(enh_bass), dtype="float64", always_2d=True)
        eh_arr, _ = sf.read(str(enh_harm), dtype="float64", always_2d=True)
        n_enh = min(len(eb_arr), len(eh_arr), len(od_arr))
        enh_recon_arr = eb_arr[:n_enh] + eh_arr[:n_enh] + od_arr[:n_enh]
        enh_recon_path = out_job_dir / "enhanced_reconstructed_mix.wav"
        sf.write(str(enh_recon_path), enh_recon_arr, sr, subtype="PCM_24")

        after_hashes = {
            "mix.wav": _sha256(src_mix),
            **{f"stems/{k}.wav": _sha256(p) for k, p in src_stems.items()},
        }
        source_files_unchanged = before_hashes == after_hashes

        report_jobs[src_dir.name] = {
            "source_job_dir": str(src_dir),
            "evaluation_dir": str(out_job_dir),
            "source_files_unchanged": source_files_unchanged,
            "source_sha256_verified": before_hashes,
            "gate_decision": {
                "applied": pp_res.applied,
                "reason": pp_res.reason,
                "elapsed_s": pp_res.elapsed_s,
                "evidence": pp_res.evidence,
            },
            "stem_metrics": {
                "before": pp_res.before_metrics,
                "after": pp_res.after_metrics,
            },
            "mix_comparison": {
                "original_source_mix": _measure_mix_and_recon(copy_mix, ref_arr, sr),
                "original_reconstructed_mix": _measure_mix_and_recon(orig_recon_path, ref_arr, sr),
                "enhanced_reconstructed_mix": _measure_mix_and_recon(enh_recon_path, ref_arr, sr),
            },
            "files": {
                "source_mix": str(copy_mix),
                "original_bass": str(orig_bass),
                "enhanced_bass": str(enh_bass),
                "original_harmony": str(orig_harm),
                "enhanced_harmony": str(enh_harm),
                "original_drums": str(orig_drums),
                "original_reconstructed_mix": str(orig_recon_path),
                "enhanced_reconstructed_mix": str(enh_recon_path),
            },
            "honesty_checks": {
                "individual_instrument_identity": "INCONCLUSIVE",
                "human_listening_verification": "PENDING",
                "listening_questions": [
                    "Does enhanced_bass.wav play a clear upright bassline without guitar/piano melody bleed?",
                    "Does enhanced_harmony.wav keep piano/guitar chords natural without hollowing out?",
                    "Does enhanced_reconstructed_mix.wav match original_reconstructed_mix.wav cleanly without artifacts?",
                ],
            },
            "human_listening_record": {
                "status": "PENDING",
                "verified_by_human": False,
                "approved_for_controlled_live_test": None,
                "checklist_results": {
                    "original_bass_comparison": None,
                    "enhanced_bass_clarity_and_continuity": None,
                    "enhanced_bass_no_harmony_bleed": None,
                    "original_vs_enhanced_harmony_preserved": None,
                    "no_clicks_pumping_or_phase_artifacts": None,
                    "reconstructed_mix_transparency": None,
                },
                "heard_bass_timbre_identity": "INCONCLUSIVE",
                "reviewer_notes": "",
            },
        }

    report = {
        "evaluation_type": "offline_ab_bass_redistribution",
        "enable_bass_redistribution_default": False,
        "external_api_calls": 0,
        "individual_instrument_identity": "INCONCLUSIVE",
        "human_listening_verification": "PENDING",
        "jobs": report_jobs,
    }
    report_path = eval_dir / "ab_evaluation_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report_path


if __name__ == "__main__":
    out_report = run_ab_evaluation()
    print(str(out_report))
