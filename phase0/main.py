"""Phase 0 End-to-End Experiment Runner.

Executes:
1. Instrumental music generation via ElevenLabs Music API (or optional explicit --mock for offline testing)
2. Commercial-safe stem separation via Deezer Spleeter (or ElevenLabs Stem Separation API)
3. Stem-based mix reconstruction
4. Audio validation and quality reporting -> phase0/outputs/phase0_report.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Dict

import numpy as np
import soundfile as sf

# Allow running both `python phase0/main.py` and `python -m phase0.main`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if __package__ is None or __package__ == "":
    sys.path.insert(0, str(PROJECT_ROOT))

from phase0.generate_music import generate_instrumental_track, load_phase0_env, validate_phase0_credentials
from phase0.reconstruct_mix import reconstruct_mix
from phase0.separate_stems import COMMERCIAL_LICENSING_AUDIT, separate_stems
from phase0.validate_audio import validate_phase0_outputs


def _generate_offline_mock_track(output_wav: Path, duration_s: float = 30.0, sample_rate: int = 48000) -> dict:
    """Create a rich synthetic multi-instrument track (drums + bass + piano harmony) for offline testing."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    n_samples = int(round(duration_s * sample_rate))
    t = np.linspace(0.0, duration_s, n_samples, endpoint=False, dtype=np.float64)

    # 120 BPM beat grid (0.5s per beat)
    beat_period = 0.5
    phase_in_beat = np.mod(t, beat_period)

    # Kick on beats + snare/hat transients
    kick = 0.45 * np.sin(2 * np.pi * (110.0 * np.exp(-18.0 * phase_in_beat)) * phase_in_beat) * np.exp(-14.0 * phase_in_beat)
    rng = np.random.default_rng(42)
    hat_gate = np.exp(-35.0 * np.mod(t, beat_period / 2.0))
    hihat = 0.10 * rng.standard_normal(n_samples) * hat_gate
    drums = kick + hihat

    # Bass progression (C2 -> A1 -> F1 -> G1 every 4s)
    bass_freqs = np.select(
        [np.mod(t, 16.0) < 4.0, np.mod(t, 16.0) < 8.0, np.mod(t, 16.0) < 12.0],
        [65.41, 55.00, 43.65],
        default=49.00,
    )
    bass = 0.30 * np.sin(2 * np.pi * bass_freqs * t) + 0.08 * np.sin(4 * np.pi * bass_freqs * t)

    # Warm harmony pad / piano chords
    chord = (
        0.16 * np.sin(2 * np.pi * 261.63 * t)
        + 0.14 * np.sin(2 * np.pi * 329.63 * t)
        + 0.12 * np.sin(2 * np.pi * 392.00 * t)
        + 0.08 * np.sin(2 * np.pi * 523.25 * t)
    )
    envelope = np.ones(n_samples, dtype=np.float64)
    fade_samples = int(2.0 * sample_rate)
    envelope[: int(0.5 * sample_rate)] = np.linspace(0.0, 1.0, int(0.5 * sample_rate))
    envelope[-fade_samples:] = np.linspace(1.0, 0.0, fade_samples)

    stereo = np.column_stack([
        (drums + bass + chord) * envelope,
        (drums + bass + 0.95 * chord) * envelope,
    ])
    stereo = stereo / max(1.0, float(np.max(np.abs(stereo))) / 0.85)
    sf.write(str(output_wav), stereo.astype(np.float32), sample_rate, subtype="PCM_24")
    return {
        "provider": "offline_synthetic_mock",
        "model_id": "synthetic_multi_instrument_v1",
        "prompt": "offline synthetic test signal (not ElevenLabs)",
        "requested_duration_s": duration_s,
        "actual_duration_s": round(n_samples / sample_rate, 4),
        "sample_rate": sample_rate,
        "generation_time_s": 0.1,
        "force_instrumental": True,
        "commercial_license_note": "Offline synthetic test signal generated locally.",
    }


def validate_phase0_startup(separation_provider: str | None = None, use_mock: bool = False) -> None:
    """Validate `.env` and API credentials safely before starting Phase 0 execution."""
    load_phase0_env()
    selected_sep = (separation_provider or os.getenv("SEPARATION_PROVIDER", "spleeter")).strip().lower()
    if not use_mock or selected_sep == "elevenlabs":
        validate_phase0_credentials()


def run_phase0(
    prompt: str,
    duration_s: float = 30.0,
    sample_rate: int | None = None,
    outputs_dir: Path = PROJECT_ROOT / "phase0/outputs",
    separation_provider: str | None = None,
    include_vocals_residual_in_mix: bool = True,
    use_mock: bool = False,
) -> Path:
    load_phase0_env()
    validate_phase0_startup(separation_provider=separation_provider, use_mock=use_mock)

    resolved_sr = int(sample_rate or os.getenv("TARGET_SAMPLE_RATE", "48000"))
    outputs_dir = Path(outputs_dir)
    original_wav = outputs_dir / "original.wav"
    stems_dir = outputs_dir / "stems"
    reconstructed_wav = outputs_dir / "reconstructed.wav"
    report_path = outputs_dir / "phase0_report.json"

    if use_mock:
        gen_meta = _generate_offline_mock_track(original_wav, duration_s=duration_s, sample_rate=resolved_sr)
    else:
        gen_res = generate_instrumental_track(
            prompt=prompt,
            output_wav_path=original_wav,
            duration_s=duration_s,
            target_sample_rate=resolved_sr,
        )
        gen_meta = {
            "provider": gen_res.provider,
            "model_id": gen_res.model_id,
            "prompt": gen_res.prompt,
            "requested_duration_s": gen_res.requested_duration_s,
            "actual_duration_s": gen_res.actual_duration_s,
            "sample_rate": gen_res.sample_rate,
            "generation_time_s": gen_res.generation_time_s,
            "force_instrumental": gen_res.force_instrumental,
            "commercial_license_note": gen_res.commercial_license_note,
        }

    sep_res = separate_stems(
        input_wav=original_wav,
        stems_dir=stems_dir,
        provider=separation_provider,
        target_sample_rate=resolved_sr,
    )

    mix_stems: Dict[str, Path] = {}
    for name, path in sep_res.stems.items():
        if name == "vocals_residual" and not include_vocals_residual_in_mix:
            continue
        mix_stems[name] = path

    recon_res = reconstruct_mix(stems=mix_stems, output_wav_path=reconstructed_wav)

    metadata = {
        "generation": gen_meta,
        "separation": {
            "provider": sep_res.provider,
            "model": sep_res.model,
            "commercial_use_permitted": sep_res.commercial_use_permitted,
            "license_summary": sep_res.license_summary,
            "separation_time_s": sep_res.separation_time_s,
            "notes": sep_res.notes,
        },
        "reconstruction": {
            "stem_gains": recon_res.stem_gains,
            "included_vocals_residual": include_vocals_residual_in_mix,
            "headroom_scale_applied": recon_res.headroom_scale_applied,
        },
        "licensing_audit": COMMERCIAL_LICENSING_AUDIT,
    }

    report = validate_phase0_outputs(
        original_wav=original_wav,
        stems_dir=stems_dir,
        reconstructed_wav=reconstructed_wav,
        metadata=metadata,
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report_path


def main() -> int:
    load_phase0_env()
    default_sr = int(os.getenv("TARGET_SAMPLE_RATE", "48000"))

    parser = argparse.ArgumentParser(description="Run Phase 0 feasibility experiment.")
    parser.add_argument(
        "--prompt",
        default="Warm uplifting cinematic acoustic piano, soft strings, gentle bass, and subtle drums, instrumental background music",
    )
    parser.add_argument("--duration", type=float, default=30.0)
    parser.add_argument("--sample-rate", type=int, default=default_sr)
    parser.add_argument("--outputs-dir", type=Path, default=PROJECT_ROOT / "phase0/outputs")
    parser.add_argument("--separation-provider", choices=["spleeter", "elevenlabs"], default=None)
    parser.add_argument(
        "--exclude-residual",
        action="store_true",
        help="Reconstruct using only primary instrumental stems (excluding Spleeter vocals_residual).",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Explicitly use offline synthetic multi-instrument signal instead of ElevenLabs API.",
    )
    args = parser.parse_args()

    try:
        report_path = run_phase0(
            prompt=args.prompt,
            duration_s=args.duration,
            sample_rate=args.sample_rate,
            outputs_dir=args.outputs_dir,
            separation_provider=args.separation_provider,
            include_vocals_residual_in_mix=not args.exclude_residual,
            use_mock=args.mock,
        )
    except EnvironmentError as exc:
        print(f"Startup configuration error: {exc}", file=sys.stderr)
        return 1

    print(f"Phase 0 complete. Report saved to: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
