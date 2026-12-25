"""Stem separation orchestrator guaranteeing >=3 distinct WAV stems."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import soundfile as sf

from app.config import AppConfig, AudioProcessingError, get_logger
from app.providers.base import SeparationOutput, SeparationProvider
from app.providers.separation_provider import create_separation_provider

logger = get_logger(__name__)


class StemSeparator:
    """Coordinates source separation and verifies output stem count, sample rate, and alignment."""

    def __init__(self, config: AppConfig, provider: Optional[SeparationProvider] = None):
        self.config = config
        self.provider = provider or create_separation_provider(config)

    def separate(
        self,
        input_wav_path: Path,
        stems_dir: Path,
        target_sample_rate: Optional[int] = None,
    ) -> SeparationOutput:
        sr = target_sample_rate or self.config.default_sample_rate
        result = self.provider.separate(
            input_wav_path=input_wav_path,
            stems_dir=stems_dir,
            target_sample_rate=sr,
        )
        if len(result.stems) < 3:
            raise AudioProcessingError(
                f"Expected at least 3 separated stems, got {len(result.stems)}: {list(result.stems.keys())}"
            )

        frame_counts = {}
        for name, path in result.stems.items():
            info = sf.info(str(path))
            if int(info.samplerate) != sr:
                raise AudioProcessingError(
                    f"Stem '{name}' sample rate {info.samplerate} Hz does not match target {sr} Hz."
                )
            frame_counts[name] = int(info.frames)

        if len(set(frame_counts.values())) > 1:
            raise AudioProcessingError(f"Separated stems have mismatched frame counts: {frame_counts}")

        logger.info(
            f"Separated {len(result.stems)} aligned stems via {result.provider}",
            extra={"provider": result.provider, "step": "stem_separation", "duration_s": result.duration_s},
        )
        return result
