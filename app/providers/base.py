"""Provider interfaces and shared data contracts for music generation and stem separation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class SectionSpec:
    start_s: float
    mood: str
    energy: str = "medium"
    end_s: Optional[float] = None
    instruments: List[str] = field(default_factory=list)


@dataclass
class MusicGenerationRequest:
    prompt: str
    duration_s: float
    sample_rate: int = 48000
    seed: Optional[int] = 42
    tempo_bpm: Optional[float] = None
    key: Optional[str] = None
    sections: List[SectionSpec] = field(default_factory=list)
    instruments: List[str] = field(default_factory=list)
    negative_styles: List[str] = field(default_factory=lambda: ["vocals", "singing", "spoken words", "rap"])
    force_instrumental: bool = True


@dataclass
class GeneratedAudioAsset:
    audio_path: Path
    provider: str
    model: str
    sample_rate: int
    duration_s: float
    generation_time_s: float
    cost_estimate_usd: float
    license_info: Dict[str, Any]
    seed: Optional[int] = None
    tempo_bpm: Optional[float] = None
    key: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)


@dataclass
class SeparationOutput:
    stems: Dict[str, Path]
    provider: str
    model: str
    sample_rate: int
    duration_s: float
    separation_time_s: float
    cost_estimate_usd: float
    license_info: Dict[str, Any]
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


class MusicProvider(ABC):
    """Abstract interface for text-to-music providers."""

    name: str = "base_music_provider"

    @abstractmethod
    def generate(self, request: MusicGenerationRequest, output_path: Path) -> GeneratedAudioAsset:
        """Generate an instrumental audio track at `output_path`."""


class SeparationProvider(ABC):
    """Abstract interface for source-separation providers."""

    name: str = "base_separation_provider"

    @abstractmethod
    def separate(
        self,
        input_wav_path: Path,
        stems_dir: Path,
        target_sample_rate: int = 48000,
    ) -> SeparationOutput:
        """Separate `input_wav_path` into instrument WAV stems inside `stems_dir`."""
