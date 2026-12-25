"""Stem mixer that reconstructs the mix with configurable per-stem gains and anti-clipping."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import soundfile as sf

from app.config import AudioProcessingError


@dataclass
class MixResult:
    mix_wav_path: Path
    stem_gains: Dict[str, float]
    sample_rate: int
    duration_s: float
    peak_dbfs: float
    clipped_samples: int
    headroom_scale_applied: float


class StemMixer:
    """Combines separated stems into a unified stereo mix while guaranteeing stem-gain consistency."""

    def mix_stems(
        self,
        stems: Dict[str, Path],
        output_wav_path: Path,
        stem_gains: Optional[Dict[str, float]] = None,
        prevent_clipping: bool = True,
    ) -> MixResult:
        if not stems:
            raise AudioProcessingError("No stems provided to StemMixer.")

        applied_gains: Dict[str, float] = {}
        mix: Optional[np.ndarray] = None
        sample_rate: Optional[int] = None

        for name, path in stems.items():
            data, sr = sf.read(str(path), dtype="float64", always_2d=True)
            if sample_rate is None:
                sample_rate = sr
            elif sr != sample_rate:
                raise AudioProcessingError(f"Stem '{name}' has SR {sr} != {sample_rate}.")

            gain = 1.0 if stem_gains is None else float(stem_gains.get(name, 1.0))
            if gain < 0.0:
                raise AudioProcessingError(f"Stem gain for '{name}' must be >= 0, got {gain}.")
            applied_gains[name] = gain
            scaled = data * gain
            if mix is None:
                mix = scaled
            else:
                if len(scaled) != len(mix):
                    raise AudioProcessingError(
                        f"Stem '{name}' frame count {len(scaled)} != {len(mix)}."
                    )
                mix = mix + scaled

        assert mix is not None and sample_rate is not None

        headroom_scale = 1.0
        peak_linear = float(np.max(np.abs(mix))) if mix.size else 0.0
        if prevent_clipping and peak_linear > 0.98:
            headroom_scale = 0.95 / peak_linear
            mix = mix * headroom_scale
            applied_gains = {k: round(v * headroom_scale, 8) for k, v in applied_gains.items()}
            peak_linear = float(np.max(np.abs(mix)))

        clipped = int(np.sum(np.abs(mix) > 1.0))
        peak_dbfs = float(20.0 * np.log10(peak_linear + 1e-12))

        output_wav_path = Path(output_wav_path)
        output_wav_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_wav_path), mix.astype(np.float32), sample_rate, subtype="PCM_24")

        return MixResult(
            mix_wav_path=output_wav_path,
            stem_gains=applied_gains,
            sample_rate=sample_rate,
            duration_s=round(len(mix) / sample_rate, 6),
            peak_dbfs=round(peak_dbfs, 3),
            clipped_samples=clipped,
            headroom_scale_applied=round(headroom_scale, 8),
        )
