"""MoodSync AI: Integrated Phase 1 + Phase 2 Music Pipeline and CLI."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import soundfile as sf

from app.config import AppConfig, MoodSyncError, get_logger
from app.engine.audio_processor import AudioProcessor
from app.engine.audio_validator import AudioValidationReport, AudioValidator, _map_instrument_to_stem_role
from app.engine.bass_postprocessor import apply_evidence_gated_bass_redistribution
from app.engine.duration_manager import DurationManager
from app.engine.loudness_manager import LoudnessManager
from app.engine.manifest_generator import ManifestGenerator
from app.engine.mixer import StemMixer
from app.engine.music_generator import MusicGenerator
from app.engine.stem_separator import StemSeparator
from app.planner import MusicPlan, MusicPlanner
from app.providers.base import MusicGenerationRequest, MusicProvider, SectionSpec, SeparationProvider

logger = get_logger(__name__)


@dataclass
class PipelineRunResult:
    output_dir: Path
    mix_wav_path: Path
    mix_mp3_path: Path
    stems: Dict[str, Path]
    manifest_path: Path
    ducked_mix_path: Optional[Path]
    plan: Optional[MusicPlan]
    validation_report: AudioValidationReport
    total_time_s: float


class MoodSyncPipeline:
    """End-to-end MoodSync AI music engine combining Phase 2 planning and Phase 1 audio processing."""

    def __init__(
        self,
        config: Optional[AppConfig] = None,
        music_provider: Optional[MusicProvider] = None,
        separation_provider: Optional[SeparationProvider] = None,
    ):
        self.config = config or AppConfig.from_env()
        if (music_provider is None and self.config.music_provider == "elevenlabs") or (
            separation_provider is None and self.config.separation_provider == "elevenlabs"
        ):
            self.config.validate_startup()
        self.planner = MusicPlanner()
        self.generator = MusicGenerator(self.config, provider=music_provider)
        self.separator = StemSeparator(self.config, provider=separation_provider)
        self.duration_manager = DurationManager()
        self.audio_processor = AudioProcessor()
        self.mixer = StemMixer()
        self.loudness_manager = LoudnessManager()
        self.validator = AudioValidator()
        self.manifest_generator = ManifestGenerator()

    def run(
        self,
        prompt: str,
        duration_s: float = 30.0,
        output_dir: Optional[Path] = None,
        *,
        tempo_bpm: Optional[float] = None,
        key: Optional[str] = None,
        seed: Optional[int] = 42,
        stem_gains: Optional[Dict[str, float]] = None,
        loopable: bool = False,
        narration_path: Optional[Path] = None,
        user_sections: Optional[List[Dict[str, Any]]] = None,
        use_planner: bool = True,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> PipelineRunResult:
        t0 = time.perf_counter()
        out_dir = Path(output_dir or self.config.default_output_dir).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        work_dir = out_dir / "_work"
        work_dir.mkdir(parents=True, exist_ok=True)
        stems_dir = out_dir / "stems"
        stems_dir.mkdir(parents=True, exist_ok=True)

        processing_steps: List[str] = []
        plan: Optional[MusicPlan] = None
        warnings: List[str] = []

        if use_planner:
            plan = self.planner.create_plan(
                prompt=prompt,
                duration_s=duration_s,
                tempo_bpm=tempo_bpm,
                key=key,
                user_sections=user_sections,
            )
            gen_request = self.planner.to_generation_request(
                plan,
                sample_rate=self.config.default_sample_rate,
                seed=seed,
            )
            planned_tempo = plan.tempo_bpm
            planned_key = plan.key
            tempo_source = plan.tempo_source
            key_source = plan.key_source
            sections = gen_request.sections
            warnings.extend(plan.warnings)
            processing_steps.append("intelligent_music_planning")
        else:
            planned_tempo = float(tempo_bpm or 110.0)
            planned_key = key
            tempo_source = "user" if tempo_bpm else "default"
            key_source = "user" if key else "unspecified"
            sections = [
                SectionSpec(
                    start_s=float(s.get("start_s", 0.0)),
                    mood=str(s.get("mood", "balanced")),
                )
                for s in (user_sections or [])
            ]
            gen_request = MusicGenerationRequest(
                prompt=prompt,
                duration_s=duration_s,
                sample_rate=self.config.default_sample_rate,
                seed=seed,
                tempo_bpm=tempo_bpm,
                key=key,
                sections=sections,
                force_instrumental=True,
            )

        # 1. Music Generation
        if progress_callback:
            progress_callback(25, "music_generation")
        stage_diagnostics: Dict[str, Any] = {}

        def _measure_wav(path: Path) -> Dict[str, Any]:
            arr, sr = sf.read(str(path), dtype="float64", always_2d=True)
            rms = float(20.0 * np.log10(np.sqrt(np.mean(arr ** 2)) + 1e-12)) if arr.size else -120.0
            peak = float(20.0 * np.log10(float(np.max(np.abs(arr))) + 1e-12)) if arr.size else -120.0
            return {
                "rms_dbfs": round(rms, 2),
                "peak_dbfs": round(peak, 2),
                "sample_rate": int(sr),
                "channels": int(arr.shape[1]),
                "frames": int(arr.shape[0]),
            }

        raw_generated_wav = work_dir / "raw_generated.wav"
        gen_asset = self.generator.generate(gen_request, raw_generated_wav)
        processing_steps.append(f"music_generation:{gen_asset.provider}:{gen_asset.model}")
        stage_diagnostics["raw_generated"] = _measure_wav(gen_asset.audio_path)

        # 2. Stem Separation
        if progress_callback:
            progress_callback(50, "stem_separation")
        raw_stems_dir = work_dir / "raw_stems"
        sep_output = self.separator.separate(
            input_wav_path=gen_asset.audio_path,
            stems_dir=raw_stems_dir,
            target_sample_rate=self.config.default_sample_rate,
        )
        processing_steps.append(f"stem_separation:{sep_output.provider}:{sep_output.model}")
        stage_diagnostics["post_separation_aligned"] = {
            name: _measure_wav(path) for name, path in sep_output.stems.items()
        }

        # Optional evidence-gated bass redistribution (off by default; preserves _work/raw_stems untouched)
        active_stems = dict(sep_output.stems)
        bass_requested = False
        if plan is not None:
            bass_excluded = any(_map_instrument_to_stem_role(e) == "bass" for e in (plan.excluded_instruments or []))
            bass_requested = (not bass_excluded) and any(
                _map_instrument_to_stem_role(r) == "bass" for r in (plan.required_instruments or [])
            )
        else:
            bass_requested = True

        if self.config.enable_bass_redistribution:
            enhanced_dir = work_dir / "enhanced_stems"
            enhanced_dir.mkdir(parents=True, exist_ok=True)
            candidate_stems: Dict[str, Path] = {}
            for k, p in sep_output.stems.items():
                dst = enhanced_dir / p.name
                shutil.copy2(p, dst)
                candidate_stems[k] = dst
            bass_pp_res = apply_evidence_gated_bass_redistribution(
                mix_path=gen_asset.audio_path,
                stems=candidate_stems,
                bass_requested=bass_requested,
                enabled=True,
                write_output=True,
            )
            if bass_pp_res.applied:
                active_stems = candidate_stems
                processing_steps.append("bass_redistribution_postprocessing")
                stage_diagnostics["post_bass_redistribution"] = {
                    "bass": _measure_wav(active_stems["bass"]),
                    "harmony": _measure_wav(active_stems["harmony"]),
                }
        else:
            bass_pp_res = apply_evidence_gated_bass_redistribution(
                mix_path=gen_asset.audio_path,
                stems=active_stems,
                bass_requested=bass_requested,
                enabled=False,
                write_output=False,
            )
        stage_diagnostics["bass_postprocessing"] = {
            "enabled": self.config.enable_bass_redistribution,
            "applied": bass_pp_res.applied,
            "reason": bass_pp_res.reason,
            "elapsed_s": bass_pp_res.elapsed_s,
            "before_metrics": bass_pp_res.before_metrics,
            "after_metrics": bass_pp_res.after_metrics,
            "evidence": bass_pp_res.evidence,
        }

        # 3. Exact Duration Processing & Musical Ending
        if progress_callback:
            progress_callback(70, "audio_processing")
        duration_res = self.duration_manager.process_stems_to_duration(
            stems=active_stems,
            output_dir=stems_dir,
            requested_duration_s=duration_s,
            tempo_bpm=planned_tempo,
            sample_rate=self.config.default_sample_rate,
        )
        processing_steps.append(f"duration_processing:{duration_res.ending_style}")
        stage_diagnostics["post_duration_processing"] = {
            name: _measure_wav(path) for name, path in duration_res.stems.items()
        }

        # 4. Synchronous Stem Conditioning (DC removal, section de-clicking, optional loop)
        proc_summary = self.audio_processor.process_stems(
            stems=duration_res.stems,
            sample_rate=self.config.default_sample_rate,
            sections=sections,
            loopable=loopable,
            tempo_bpm=planned_tempo,
        )
        processing_steps.extend(proc_summary.steps_applied)
        stage_diagnostics["post_audio_conditioning"] = {
            name: _measure_wav(path) for name, path in proc_summary.stems.items()
        }

        # 5. Stem Mixing
        mix_wav_path = out_dir / "mix.wav"
        mix_mp3_path = out_dir / "mix.mp3"
        mix_res = self.mixer.mix_stems(
            stems=proc_summary.stems,
            output_wav_path=mix_wav_path,
            stem_gains=stem_gains,
            prevent_clipping=True,
        )
        processing_steps.append("stem_mixing")

        # 6. Loudness Normalization (-16 LUFS, <= -1 dBTP) & MP3 Export
        loudness_res = self.loudness_manager.normalize_and_export(
            stems=proc_summary.stems,
            stem_gains=mix_res.stem_gains,
            mix_wav_path=mix_wav_path,
            mix_mp3_path=mix_mp3_path,
            target_lufs=self.config.default_target_lufs,
            max_true_peak_dbtp=self.config.max_true_peak_dbtp,
            sample_rate=self.config.default_sample_rate,
        )
        processing_steps.append(
            f"loudness_normalization:{self.config.default_target_lufs}LUFS_max_{self.config.max_true_peak_dbtp}dBTP"
        )
        stage_diagnostics["post_loudness_final"] = {
            "mix": _measure_wav(mix_wav_path),
            **{name: _measure_wav(path) for name, path in proc_summary.stems.items()},
        }

        # Optional: Voiceover ducking
        ducked_mix_path: Optional[Path] = None
        ducking_curve: Optional[List[Dict[str, float]]] = None
        if narration_path is not None:
            ducked_mix_path = out_dir / "mix_ducked.wav"
            ducking_curve = self.audio_processor.duck_mix_under_narration(
                mix_wav_path=mix_wav_path,
                narration_wav_path=Path(narration_path),
                output_ducked_path=ducked_mix_path,
            )
            processing_steps.append("voiceover_ducking")

        # 7. Audio Validation
        val_report = self.validator.validate(
            mix_wav_path=mix_wav_path,
            mix_mp3_path=mix_mp3_path,
            stems=proc_summary.stems,
            stem_gains=loudness_res.stem_gains,
            requested_duration_s=duration_s,
            target_sample_rate=self.config.default_sample_rate,
            target_lufs=self.config.default_target_lufs,
            loudness_tolerance_lu=self.config.loudness_tolerance_lu,
            max_true_peak_dbtp=self.config.max_true_peak_dbtp,
            duration_tolerance_s=self.config.duration_tolerance_s,
            separation_metadata=sep_output.metadata,
            generation_metadata=gen_asset.metadata,
            required_instruments=plan.required_instruments if plan else None,
            optional_instruments=plan.optional_instruments if plan else None,
            excluded_instruments=plan.excluded_instruments if plan else None,
        )
        processing_steps.append("audio_validation")

        total_time_s = round(time.perf_counter() - t0, 3)

        # 8. Manifest Generation
        manifest_path = self.manifest_generator.generate_manifest(
            output_path=out_dir / "music_manifest.json",
            prompt=prompt,
            provider_prompt=gen_request.prompt,
            requested_duration_s=duration_s,
            generation_asset=gen_asset,
            separation_output=sep_output,
            duration_result=duration_res,
            loudness_result=loudness_res,
            validation_report=val_report,
            processing_steps=processing_steps,
            sections=sections,
            planned_tempo_bpm=planned_tempo,
            planned_key=planned_key,
            tempo_source=tempo_source,
            key_source=key_source,
            warnings=warnings,
            music_plan=plan.model_dump() if plan else None,
            ducking_curve=ducking_curve,
            loopable=loopable,
            total_pipeline_time_s=total_time_s,
            stage_diagnostics=stage_diagnostics,
        )

        logger.info(
            "Pipeline finished",
            extra={"step": "complete", "duration_s": val_report.mix_duration_s},
        )
        return PipelineRunResult(
            output_dir=out_dir,
            mix_wav_path=mix_wav_path,
            mix_mp3_path=mix_mp3_path,
            stems=proc_summary.stems,
            manifest_path=manifest_path,
            ducked_mix_path=ducked_mix_path,
            plan=plan,
            validation_report=val_report,
            total_time_s=total_time_s,
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MoodSync AI – Background Music Generation Engine")
    parser.add_argument("--prompt", required=True, help="Natural-language music request")
    parser.add_argument("--duration", type=float, default=30.0, help="Target duration in seconds")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output directory (defaults to OUTPUT_DIR or ./outputs)")
    parser.add_argument("--provider", choices=["elevenlabs", "mock"], default=None, help="Override music generation provider")
    parser.add_argument("--separator", choices=["spleeter", "elevenlabs", "mock"], default=None, help="Override stem separation provider")
    parser.add_argument("--tempo", type=float, default=None, help="Optional fixed tempo BPM")
    parser.add_argument("--key", type=str, default=None, help="Optional fixed musical key (e.g. 'C major')")
    parser.add_argument("--seed", type=int, default=42, help="Optional deterministic seed")
    parser.add_argument("--stem-gains", type=str, default=None, help="JSON dict of per-stem linear gains")
    parser.add_argument("--loopable", action="store_true", help="Make track loop seamlessly")
    parser.add_argument("--narration", type=Path, default=None, help="Optional voiceover WAV for ducked mix")
    parser.add_argument("--no-planner", action="store_true", help="Bypass Phase 2 planner and pass raw prompt")
    parser.add_argument("--env-file", type=Path, default=None, help="Path to .env file")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    parsed_gains: Optional[Dict[str, float]] = None
    if args.stem_gains:
        parsed_gains = {str(k): float(v) for k, v in json.loads(args.stem_gains).items()}

    try:
        config = AppConfig.from_env(args.env_file)
        if args.provider:
            config.music_provider = args.provider
        if args.separator:
            config.separation_provider = args.separator

        pipeline = MoodSyncPipeline(config=config)
        res = pipeline.run(
            prompt=args.prompt,
            duration_s=args.duration,
            output_dir=args.output_dir,
            tempo_bpm=args.tempo,
            key=args.key,
            seed=args.seed,
            stem_gains=parsed_gains,
            loopable=args.loopable,
            narration_path=args.narration,
            use_planner=not args.no_planner,
        )
    except MoodSyncError as exc:
        print(json.dumps({"error": {"code": exc.code, "message": str(exc), "retryable": exc.retryable, "details": exc.details}}, indent=2), file=sys.stderr)
        return 1

    summary = {
        "output_dir": str(res.output_dir),
        "mix_wav": str(res.mix_wav_path),
        "mix_mp3": str(res.mix_mp3_path),
        "stems": {k: str(v) for k, v in res.stems.items()},
        "manifest": str(res.manifest_path),
        "duration_s": res.validation_report.mix_duration_s,
        "sample_rate": res.validation_report.sample_rate,
        "integrated_lufs": res.validation_report.integrated_lufs,
        "true_peak_dbtp": res.validation_report.true_peak_dbtp,
        "reconstruction_snr_db": res.validation_report.reconstruction_metrics["snr_db"],
        "validation_passed": res.validation_report.passed,
        "total_time_s": res.total_time_s,
    }
    print(json.dumps(summary, indent=2))
    return 0 if res.validation_report.passed else 2


if __name__ == "__main__":
    sys.exit(main())
