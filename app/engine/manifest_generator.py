"""Manifest generator producing music_manifest.json with full provenance and measurements."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.engine.audio_validator import AudioValidationReport
from app.engine.duration_manager import DurationProcessResult
from app.engine.loudness_manager import LoudnessResult
from app.providers.base import GeneratedAudioAsset, SectionSpec, SeparationOutput


class ManifestGenerator:
    """Writes structured `music_manifest.json` matching Phase 1 and IncuBrix specs."""

    def generate_manifest(
        self,
        output_path: Path,
        *,
        prompt: str,
        provider_prompt: Optional[str],
        requested_duration_s: float,
        generation_asset: GeneratedAudioAsset,
        separation_output: SeparationOutput,
        duration_result: DurationProcessResult,
        loudness_result: LoudnessResult,
        validation_report: AudioValidationReport,
        processing_steps: List[str],
        sections: List[SectionSpec],
        planned_tempo_bpm: Optional[float],
        planned_key: Optional[str],
        tempo_source: str = "inferred",
        key_source: str = "inferred",
        warnings: Optional[List[str]] = None,
        music_plan: Optional[Dict[str, Any]] = None,
        ducking_curve: Optional[List[Dict[str, float]]] = None,
        loopable: bool = False,
        total_pipeline_time_s: float = 0.0,
        stage_diagnostics: Optional[Dict[str, Any]] = None,
    ) -> Path:
        all_warnings: List[str] = []
        for src in (generation_asset.warnings, separation_output.warnings, validation_report.warnings, warnings or []):
            for w in src:
                if w and w not in all_warnings:
                    all_warnings.append(w)

        tempo_verified = False
        if planned_tempo_bpm is not None and validation_report.measured_tempo_bpm > 0:
            tempo_verified = abs(float(planned_tempo_bpm) - validation_report.measured_tempo_bpm) <= 8.0

        key_verified = False
        if planned_key and validation_report.measured_key_estimate != "unknown":
            key_verified = planned_key.strip().lower() == validation_report.measured_key_estimate.strip().lower()

        recon_metrics = dict(validation_report.reconstruction_metrics)
        recon_metrics.setdefault(
            "note",
            "Mix-sum reconstruction measures additive stem summing accuracy only and does not imply isolated stem extraction.",
        )
        has_excluded_or_unrequested = bool(
            (music_plan or {}).get("excluded_instruments")
            or any(
                isinstance(sd, dict) and sd.get("status") == "not_requested"
                for sd in validation_report.stem_metrics.values()
            )
        )
        has_requested_group_only = any(
            chk.get("requested") and (chk.get("group_only_verification") or chk.get("verification_level") == "harmonic_group_only")
            for chk in validation_report.instrument_presence_checks
        )
        all_requested_verified_individually = bool(validation_report.instrument_presence_checks) and all(
            (not chk.get("requested")) or bool(chk.get("individual_instrument_verified"))
            for chk in validation_report.instrument_presence_checks
        )
        validation_summary = {
            "technical_pipeline": "PASS" if validation_report.technical_validation_passed else "FAIL",
            "reconstruction": "PASS" if validation_report.checks.get("stem_sum_matches_mix") else "FAIL",
            "requested_stem_extraction": "PASS" if validation_report.stem_separation_passed else "FAIL",
            "source_instrument_presence": "PASS" if validation_report.source_presence_passed else "WARNING",
            "excluded_instruments": "NOT_REQUESTED" if has_excluded_or_unrequested else "NONE",
            "individual_instrument_identity": (
                "PASS"
                if (all_requested_verified_individually and not has_requested_group_only)
                else "INCONCLUSIVE"
            ),
            "requested_instrument_missing": "WARNING" if validation_report.missing_required_instruments else "PASS",
            "human_listening_verification": (
                "VERIFIED"
                if validation_report.instrumental_check.get("human_listening_verified")
                else "PENDING"
            ),
        }

        manifest: Dict[str, Any] = {
            "schema_version": "1.0.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "ai_generated": bool(generation_asset.license_info.get("ai_generated", True)),
            "prompt": prompt,
            "provider_prompt": provider_prompt or prompt,
            "duration": {
                "requested_s": requested_duration_s,
                "actual_s": validation_report.mix_duration_s,
                "max_stem_duration_error_s": validation_report.max_duration_error_s,
                "ending_style": duration_result.ending_style,
                "ending_fade_start_s": duration_result.ending_fade_start_s,
            },
            "sample_rate": validation_report.sample_rate,
            "tempo": {
                "requested_bpm": planned_tempo_bpm if tempo_source == "user" else None,
                "planned_bpm": planned_tempo_bpm,
                "source": tempo_source,
                "measured_bpm": validation_report.measured_tempo_bpm,
                "verified": tempo_verified,
            },
            "key": {
                "requested": planned_key if key_source == "user" else None,
                "planned": planned_key,
                "source": key_source,
                "measured_estimate": validation_report.measured_key_estimate,
                "verified": key_verified,
                "note": "Tempo and key are only marked verified when audio measurement matches the target.",
            },
            "beat_times_s": duration_result.beat_times_s,
            "bar_times_s": duration_result.bar_times_s,
            "section_times": [
                {
                    "start_s": s.start_s,
                    "end_s": s.end_s,
                    "mood": s.mood,
                    "energy": s.energy,
                    "instruments": s.instruments,
                }
                for s in sections
            ],
            "loopable": loopable,
            "stem_names": list(loudness_result.stem_gains.keys()),
            "stem_gains": loudness_result.stem_gains,
            "stem_details": validation_report.stem_metrics,
            "providers": {
                "music_generation": {
                    "provider": generation_asset.provider,
                    "model": generation_asset.model,
                    "seed": generation_asset.seed,
                },
                "stem_separation": {
                    "provider": separation_output.provider,
                    "model": separation_output.model,
                },
            },
            "separation_diagnostics": {
                "source_role_energies_dbfs": validation_report.source_role_energies_dbfs,
                "provider_metadata": separation_output.metadata,
                "stages": stage_diagnostics or {},
            },
            "processing_steps": processing_steps,
            "processing_status": "completed",
            "loudness": {
                "target_lufs": loudness_result.target_lufs,
                "integrated_lufs": validation_report.integrated_lufs,
                "true_peak_dbtp": validation_report.true_peak_dbtp,
                "max_true_peak_dbtp": loudness_result.max_true_peak_dbtp,
                "gain_applied_db": loudness_result.gain_applied_db,
                "limiter_applied": loudness_result.limiter_applied,
                "clipped_samples": validation_report.clipped_samples,
            },
            "reconstruction_error": recon_metrics,
            "instrumental_validation": validation_report.instrumental_check,
            "requested_instruments": validation_report.requested_instruments,
            "detected_instruments": validation_report.detected_instruments,
            "missing_required_instruments": validation_report.missing_required_instruments,
            "instrument_presence_checks": validation_report.instrument_presence_checks,
            "validation_summary": validation_summary,
            "validation_checks": validation_report.checks,
            "technical_validation_passed": validation_report.technical_validation_passed,
            "stem_separation_passed": validation_report.stem_separation_passed,
            "source_presence_passed": validation_report.source_presence_passed,
            "prompt_fidelity_passed": validation_report.prompt_fidelity_passed,
            "vocal_compliance_passed": validation_report.vocal_compliance_passed,
            "validation_status": "passed" if validation_report.passed else "failed",
            "validation_passed": validation_report.passed,
            "validation_errors": validation_report.validation_errors,
            "timings_s": {
                "music_generation": generation_asset.generation_time_s,
                "stem_separation": separation_output.separation_time_s,
                "total_pipeline": round(total_pipeline_time_s, 3),
            },
            "cost_estimate_usd": {
                "music_generation": generation_asset.cost_estimate_usd,
                "stem_separation": separation_output.cost_estimate_usd,
                "total": round(generation_asset.cost_estimate_usd + separation_output.cost_estimate_usd, 4),
            },
            "licensing": {
                "music_generation": generation_asset.license_info,
                "stem_separation": separation_output.license_info,
            },
            "warnings": all_warnings,
        }
        if music_plan is not None:
            synced_plan = dict(music_plan)
            synced_plan["tempo_verified"] = tempo_verified
            synced_plan["key_verified"] = key_verified
            synced_plan["validation_passed"] = bool(validation_report.passed)
            plan_errors = list(synced_plan.get("validation_errors") or [])
            for err in validation_report.validation_errors:
                if err not in plan_errors:
                    plan_errors.append(err)
            synced_plan["validation_errors"] = plan_errors
            manifest["music_plan"] = synced_plan
        if ducking_curve is not None:
            manifest["voiceover_ducking_curve"] = ducking_curve

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return output_path
