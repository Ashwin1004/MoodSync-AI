"""Mood, energy, musical style, and contradictory-mood analyzer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

_MOOD_LEXICON: Dict[str, Tuple[str, str]] = {
    # keyword -> (canonical_mood, typical_energy)
    "calm": ("calm", "low"),
    "peaceful": ("calm", "low"),
    "relaxing": ("relaxing", "low"),
    "serene": ("calm", "low"),
    "meditation": ("meditative", "low"),
    "meditative": ("meditative", "low"),
    "zen": ("meditative", "low"),
    "ambient": ("ambient", "low"),
    "warm": ("warm", "low_to_medium"),
    "gentle": ("gentle", "low_to_medium"),
    "soft": ("soft", "low_to_medium"),
    "cozy": ("warm", "low_to_medium"),
    "uplifting": ("uplifting", "medium_to_high"),
    "optimistic": ("uplifting", "medium_to_high"),
    "cheerful": ("cheerful", "medium_to_high"),
    "happy": ("cheerful", "medium_to_high"),
    "playful": ("playful", "medium_to_high"),
    "fun": ("playful", "medium_to_high"),
    "quirky": ("playful", "medium"),
    "energetic": ("energetic", "high"),
    "exciting": ("exciting", "high"),
    "intense": ("intense", "high"),
    "aggressive": ("aggressive", "high"),
    "driving": ("energetic", "high"),
    "epic": ("epic", "high"),
    "dramatic": ("dramatic", "medium_to_high"),
    "emotional": ("emotional", "medium"),
    "heartbreaking": ("heartbreaking", "medium"),
    "sorrowful": ("sorrowful", "low_to_medium"),
    "grief": ("sorrowful", "low_to_medium"),
    "romantic": ("romantic", "low_to_medium"),
    "tender": ("romantic", "low_to_medium"),
    "retro": ("retro", "medium_to_high"),
    "action": ("energetic", "high"),
    "touching": ("emotional", "low_to_medium"),
    "melancholic": ("melancholic", "low_to_medium"),
    "sad": ("melancholic", "low"),
    "suspense": ("suspenseful", "medium"),
    "suspenseful": ("suspenseful", "medium"),
    "tense": ("tense", "medium_to_high"),
    "dark": ("dark", "medium"),
    "mysterious": ("mysterious", "low_to_medium"),
    "corporate": ("confident", "medium"),
    "professional": ("confident", "medium"),
    "inspiring": ("inspiring", "medium_to_high"),
}

_LOW_MOODS = {"calm", "relaxing", "meditative", "ambient", "gentle", "soft", "melancholic", "sorrowful"}
_HIGH_MOODS = {"aggressive", "intense", "energetic", "exciting", "epic"}
# Warm / romantic express timbral warmth and do not contradict melancholic, sorrowful, or dark moods
_BRIGHT_MOODS = {"cheerful", "playful", "uplifting"}
_DARK_MOODS = {"dark", "tense", "suspenseful", "melancholic", "sorrowful", "heartbreaking", "aggressive"}


def _is_negated_mood(lower: str, match_start: int) -> bool:
    import re

    clause_start = max(
        lower.rfind(",", 0, match_start),
        lower.rfind(".", 0, match_start),
        lower.rfind(";", 0, match_start),
    )
    prefix = lower[clause_start + 1 : match_start]
    neg_matches = list(
        re.finditer(
            r"\b(?:no|without|avoid|exclude|excluding|skip|omit|never|neither|nor|not)\b",
            prefix,
        )
    )
    if not neg_matches:
        return False
    tail = prefix[neg_matches[-1].end() :]
    return (not re.search(r"\b(?:with|add|include|featuring|but)\b", tail)) and len(tail.split()) <= 4


@dataclass
class MoodAnalysisResult:
    primary_mood: str
    secondary_moods: List[str]
    energy: str
    musical_style: str
    contradictory_detected: bool = False
    warnings: List[str] = field(default_factory=list)


def analyze_mood_and_energy(prompt: str, genre: str) -> MoodAnalysisResult:
    import re

    lower = prompt.lower()
    positioned: List[Tuple[int, str, str]] = []
    for kw, (mood, energy) in _MOOD_LEXICON.items():
        for m in re.finditer(rf"\b{re.escape(kw)}\b", lower):
            if _is_negated_mood(lower, m.start()):
                continue
            positioned.append((m.start(), mood, energy))
            break

    # Preserve order of appearance in user's prompt and deduplicate moods
    positioned.sort(key=lambda item: item[0])
    found: List[Tuple[str, str]] = []
    for _, mood, energy in positioned:
        if not any(m == mood for m, _ in found):
            found.append((mood, energy))

    if not found:
        genre_defaults = {
            "meditation": ("meditative", "low"),
            "lo-fi": ("relaxing", "low_to_medium"),
            "corporate": ("confident", "medium"),
            "electronic": ("energetic", "high"),
            "cinematic": ("dramatic", "medium_to_high"),
            "suspense": ("suspenseful", "medium"),
            "acoustic": ("warm", "medium"),
        }
        default_pair = genre_defaults.get(genre, ("balanced", "medium"))
        found.append(default_pair)

    moods_only = [m for m, _ in found]
    has_low = any(m in _LOW_MOODS for m in moods_only)
    has_high = any(m in _HIGH_MOODS for m in moods_only)
    has_bright = any(m in _BRIGHT_MOODS for m in moods_only)
    has_dark = any(m in _DARK_MOODS for m in moods_only)

    explicit_transition = bool(
        re.search(r"\b(?:turning\s+(?:into|to)|transitions?\s+from|shifts?\s+to|shifts?\s+from)\b", lower)
    )
    contradictory = (has_low and has_high) or (has_bright and has_dark) or explicit_transition
    warnings: List[str] = []

    if contradictory:
        if len(moods_only) >= 2:
            if has_bright and has_dark:
                target_second = next((m for m in moods_only[1:] if m in _BRIGHT_MOODS or m in _DARK_MOODS), moods_only[1])
            elif has_low and has_high:
                target_second = next((m for m in moods_only[1:] if m in _HIGH_MOODS or m in _LOW_MOODS), moods_only[1])
            else:
                target_second = moods_only[1]
            primary_mood = f"{moods_only[0]}_to_{target_second}"
        else:
            primary_mood = moods_only[0]
        energy = "low_to_high" if (has_low and has_high) else "medium_to_high"
        warnings.append(
            f"Detected contrasting/contradictory mood cues ({', '.join(moods_only)}). "
            f"Resolved into a progressive dynamic arc ({primary_mood}) moving from restrained intro to intense climax."
        )
    else:
        primary_mood = moods_only[0]
        # Reflect energetic secondary cues if primary is stylistic (e.g. retro action)
        high_secondary = next((e for m, e in found[1:] if m in _HIGH_MOODS), None)
        energy = high_secondary if high_secondary and found[0][1] in ("medium", "medium_to_high") else found[0][1]
        if any(
            tok in lower
            for tok in (
                "builds",
                "build up",
                "build-up",
                "gradually build",
                "exciting ending",
                "climax",
                "swell",
                "powerful",
                "overwhelming",
            )
        ):
            if energy in ("low", "low_to_medium"):
                energy = "low_to_high"
            elif energy == "medium":
                energy = "low_to_high" if primary_mood in ("emotional", "heartbreaking", "melancholic", "sorrowful", "romantic") else "medium_to_high"

    style_map = {
        "cinematic": "orchestral film score",
        "orchestral": "symphonic chamber and orchestral arrangement",
        "lo-fi": "chill dusty beat-driven groove",
        "hip-hop": "groove-focused rhythmic beat production",
        "corporate": "clean modern uplifting commercial bed",
        "electronic": "synthesizer-driven rhythmic production",
        "rock": "live electric band with driving guitar and drums",
        "funk": "syncopated groove-heavy bass and rhythm ensemble",
        "pop": "polished melodic contemporary instrumental mix",
        "acoustic": "organic acoustic ensemble",
        "suspense": "atmospheric tension underscore",
        "meditation": "minimalist ambient drone and soft keys",
        "playful": "bouncy rhythmic melody",
        "jazz": "swinging acoustic jazz quartet",
    }
    musical_style = style_map.get(genre, f"{primary_mood} instrumental arrangement")

    return MoodAnalysisResult(
        primary_mood=primary_mood,
        secondary_moods=moods_only[1:],
        energy=energy,
        musical_style=musical_style,
        contradictory_detected=contradictory,
        warnings=warnings,
    )
