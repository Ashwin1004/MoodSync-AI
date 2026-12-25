"""Musical key selection module with honest provenance tracking."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

_MOOD_KEY_MAP = {
    "calm": "C major",
    "meditative": "F major",
    "relaxing": "Eb major",
    "warm": "G major",
    "uplifting": "C major",
    "cheerful": "D major",
    "playful": "G major",
    "confident": "A major",
    "inspiring": "D major",
    "energetic": "E minor",
    "exciting": "D major",
    "dramatic": "D minor",
    "epic": "D minor",
    "suspenseful": "C minor",
    "tense": "F# minor",
    "dark": "C# minor",
    "melancholic": "A minor",
    "heartbreaking": "D minor",
    "sorrowful": "D minor",
    "romantic": "F major",
    "retro": "A minor",
    "emotional": "A minor",
    "aggressive": "E minor",
    "mysterious": "B minor",
}


@dataclass
class KeySelection:
    key: str
    source: str  # "user" or "planner_inferred"
    verified: bool
    warnings: List[str]


def _normalize_key_string(raw: str) -> str:
    m = re.match(r"^\s*([A-Ga-g])([#b]?)\s*(major|minor|maj|min|m)?\s*$", raw)
    if not m:
        return raw.strip()
    root = m.group(1).upper() + m.group(2)
    mode = (m.group(3) or "major").lower()
    if mode in ("min", "minor", "m"):
        return f"{root} minor"
    return f"{root} major"


def select_key(
    user_key: Optional[str],
    parsed_key: Optional[str],
    mood: str,
    genre: str,
) -> KeySelection:
    explicit = user_key or parsed_key
    if explicit:
        normalized = _normalize_key_string(explicit)
        return KeySelection(key=normalized, source="user", verified=False, warnings=[])

    # Handle composite moods like "calm_to_aggressive"
    primary_token = mood.split("_to_")[0]
    if "_to_" in mood:
        # Contrasting arc works naturally in minor or modal keys
        selected = "D minor" if genre in ("cinematic", "electronic", "suspense") else "A minor"
    else:
        if genre in ("cinematic", "suspense") and primary_token in ("emotional", "dramatic", "heartbreaking", "sorrowful"):
            selected = "D minor"
        else:
            selected = _MOOD_KEY_MAP.get(primary_token)
        if not selected:
            selected = "D minor" if genre in ("suspense", "cinematic") else "C major"

    return KeySelection(
        key=selected,
        source="planner_inferred",
        verified=False,  # Never claim an auto-selected key is verified before measurement
        warnings=[],
    )
