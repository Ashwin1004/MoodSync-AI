"""Phase 0: Reconstruct the original mix by combining separated stems with gains."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import soundfile as sf


@dataclass
class MixReconstructionResult:
    output_wav_path: Path
    stem_gains: Dict[str, float]
    sample_rate: int
    duration_s: float
    peak_dbfs: float
    clipped_samples: int
    headroom_scale_applied: float


def reconstruct_mix(
    stems: Dict[str, Path],
    output_wav_path: Path,
    gains: Optional[Dict[str, float]] = None,
    prevent_clipping: bool = True,
) -> MixReconstructionResult:
    """Sum separated stems with per-stem linear gains and write reconstructed WAV."""
    if not stems:
        raise ValueError("No stems provided for mix reconstruction.")

    applied_gains: Dict[str, float] = {}
    mix: Optional[np.ndarray] = None
    sample_rate: Optional[int] = None

    for name, path in stems.items():
        data, sr = sf.read(str(path), dtype="float64", always_2d=True)
        if sample_rate is None:
            sample_rate = sr
        elif sr != sample_rate:
            raise ValueError(f"Stem '{name}' has sample rate {sr}, expected {sample_rate}.")

        gain = 1.0 if gains is None else float(gains.get(name, 1.0))
        applied_gains[name] = gain
        scaled = data * gain
        if mix is None:
            mix = scaled
        else:
            min_len = min(len(mix), len(scaled))
            mix = mix[:min_len] + scaled[:min_len]

    assert mix is not None and sample_rate is not None

    peak_linear = float(np.max(np.abs(mix))) if mix.size else 0.0
    headroom_scale = 1.0
    if prevent_clipping and peak_linear > 0.99:
        headroom_scale = 0.98 / peak_linear
        mix = mix * headroom_scale
        applied_gains = {k: round(v * headroom_scale, 6) for k, v in applied_gains.items()}
        peak_linear = float(np.max(np.abs(mix)))

    clipped = int(np.sum(np.abs(mix) > 1.0))
    peak_dbfs = float(20.0 * np.log10(peak_linear + 1e-12))

    output_wav_path = Path(output_wav_path)
    output_wav_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav_path), mix.astype(np.float32), sample_rate, subtype="PCM_24")

    return MixReconstructionResult(
        output_wav_path=output_wav_path,
        stem_gains=applied_gains,
        sample_rate=sample_rate,
        duration_s=round(len(mix) / sample_rate, 4),
        peak_dbfs=round(peak_dbfs, 3),
        clipped_samples=clipped,
        headroom_scale_applied=round(headroom_scale, 6),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 0: Reconstruct mix from separated stems.")
    parser.add_argument("--stems-dir", type=Path, default=Path("phase0/outputs/stems"))
    parser.add_argument("--output", type=Path, default=Path("phase0/outputs/reconstructed.wav"))
    parser.add_argument("--include-residual", action="store_true", help="Include vocals_residual stem if present")
    args = parser.parse_args()

    stems: Dict[str, Path] = {}
    for wav in sorted(args.stems_dir.glob("*.wav")):
        if wav.stem == "vocals_residual" and not args.include_residual:
            continue
        stems[wav.stem] = wav

    res = reconstruct_mix(stems=stems, output_wav_path=args.output)
    print(f"Reconstructed: {res.output_wav_path} ({res.duration_s}s @ {res.sample_rate} Hz, peak={res.peak_dbfs} dBFS)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
