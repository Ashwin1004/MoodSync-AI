"""Tempo selection module honoring user BPM or inferring from genre, mood, and energy."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

_GENRE_BASE_BPM = {
    "meditation": 62.0,
    "ambient": 72.0,
    "lo-fi": 78.0,
    "hip-hop": 88.0,
    "suspense": 92.0,
    "orchestral": 94.0,
    "cinematic": 96.0,
    "jazz": 104.0,
    "acoustic": 112.0,
    "funk": 114.0,
    "pop": 116.0,
    "corporate": 118.0,
    "rock": 122.0,
    "playful": 122.0,
    "electronic": 126.0,
}

_ENERGY_OFFSET = {
    "low": -8.0,
    "low_to_medium": -2.0,
    "medium": 0.0,
    "medium_to_high": 6.0,
    "low_to_high": 4.0,
    "high": 12.0,
}


@dataclass
class TempoSelection:
    tempo_bpm: float
    source: str  # "user" or "planner_inferred"
    warnings: List[str]


def select_tempo(
    user_tempo_bpm: Optional[float],
    parsed_tempo_bpm: Optional[float],
    genre: str,
    mood: str,
    energy: str,
) -> TempoSelection:
    warnings: List[str] = []
    explicit = user_tempo_bpm if user_tempo_bpm is not None else parsed_tempo_bpm
    if explicit is not None:
        bpm = float(explicit)
        if bpm < 40.0 or bpm > 210.0:
            clamped = max(40.0, min(210.0, bpm))
            warnings.append(f"Requested tempo {bpm} BPM was outside safe range [40, 210]; clamped to {clamped} BPM.")
            bpm = clamped
        return TempoSelection(tempo_bpm=round(bpm, 1), source="user", warnings=warnings)

    base = _GENRE_BASE_BPM.get(genre, 105.0)
    offset = _ENERGY_OFFSET.get(energy, 0.0)
    if "melancholic" in mood or "sad" in mood:
        offset -= 8.0
    elif "energetic" in mood or "exciting" in mood:
        offset += 6.0
    elif "meditative" in mood:
        offset -= 6.0

    selected = max(55.0, min(155.0, round(base + offset)))
    return TempoSelection(tempo_bpm=float(selected), source="planner_inferred", warnings=warnings)
