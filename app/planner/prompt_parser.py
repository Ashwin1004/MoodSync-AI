"""Natural-language prompt parser for genre, instruments, tempo, key, and duration hints."""

from __future__ import annotations

import re
from typing import List, Optional

from app.planner.language_handler import normalize_prompt_language
from app.planner.safety_filter import sanitize_prompt_safety
from app.planner.schemas import ParsedPromptHints

_GENRE_KEYWORDS = {
    "lo-fi": ("lo-fi", "lofi", "lo fi", "chillhop"),
    "meditation": ("meditation", "meditative", "yoga", "mindfulness", "sleep", "healing", "zen"),
    "electronic": ("electronic", "edm", "synthwave", "techno", "house", "electro", "cyberpunk", "synth"),
    "rock": ("rock", "indie rock", "classic rock", "alternative rock", "pop rock"),
    "orchestral": ("orchestral", "orchestra", "symphony", "symphonic", "classical", "chamber"),
    "cinematic": ("cinematic", "trailer", "film", "epic", "movie", "soundtrack"),
    "suspense": ("suspense", "thriller", "mystery", "tension", "tense", "horror", "chase"),
    "jazz": ("jazz", "bossa", "swing", "lounge"),
    "hip-hop": ("hip-hop", "hip hop", "trap", "boom bap"),
    "funk": ("funk", "funky", "disco", "groove"),
    "acoustic": ("acoustic", "folk", "unplugged", "campfire", "indie folk"),
    "playful": ("playful", "cartoon", "comedy", "kids", "quirky", "game"),
    "corporate": ("corporate", "advertisement", "commercial", "presentation", "startup", "product", "tech"),
    "ambient": ("ambient", "soundscape", "drone", "atmospheric"),
    "pop": ("pop", "indie pop", "synth pop"),
}

# Surface phrase -> canonical instrument name (longest matched first)
_INSTRUMENT_ALIASES = {
    "upright double bass": "upright bass",
    "double bass": "upright bass",
    "contrabass": "upright bass",
    "acoustic bass": "upright bass",
    "upright bass": "upright bass",
    "electric bass": "electric bass",
    "bass guitar": "electric bass",
    "fretless bass": "electric bass",
    "synth bass": "synth bass",
    "sub bass": "sub bass",
    "808 bass": "sub bass",
    "bassline": "bass",
    "bass": "bass",
    "acoustic guitar": "acoustic guitar",
    "nylon guitar": "acoustic guitar",
    "classical guitar": "acoustic guitar",
    "electric guitar": "electric guitar",
    "guitar": "guitar",
    "grand piano": "piano",
    "electric piano": "rhodes",
    "fender rhodes": "rhodes",
    "rhodes": "rhodes",
    "wurlitzer": "rhodes",
    "piano": "piano",
    "keyboard": "piano",
    "harpsichord": "harpsichord",
    "organ": "organ",
    "string section": "strings",
    "strings": "strings",
    "violin": "violin",
    "cello": "cello",
    "viola": "strings",
    "french horn": "brass",
    "trumpet": "brass",
    "trombone": "brass",
    "brass": "brass",
    "saxophone": "saxophone",
    "sax": "saxophone",
    "clarinet": "flute",
    "flute": "flute",
    "synth pad": "synth pad",
    "synthesizer": "synth",
    "lead synth": "synth",
    "arpeggiator": "synth",
    "synth": "synth",
    "pad": "synth pad",
    "drum kit": "drums",
    "kick drum": "drums",
    "drum machine": "drums",
    "drums": "drums",
    "percussion": "percussion",
    "shaker": "percussion",
    "tambourine": "percussion",
    "tabla": "percussion",
    "conga": "percussion",
    "bongo": "percussion",
    "marimba": "marimba",
    "vibraphone": "marimba",
    "glockenspiel": "marimba",
    "harp": "harp",
    "ukulele": "ukulele",
    "banjo": "guitar",
}

_KNOWN_INSTRUMENTS = tuple(_INSTRUMENT_ALIASES.keys())


def _extract_tempo(text: str) -> Optional[float]:
    m = re.search(r"(?i)\b(\d{2,3})\s*bpm\b", text)
    if m:
        return float(m.group(1))
    m2 = re.search(r"(?i)\btempo\s*[:=]?\s*(\d{2,3})\b", text)
    if m2:
        return float(m2.group(1))
    return None


def _extract_key(text: str) -> Optional[str]:
    # Matches "in C major", "in F# minor", "key: Bb min", "in Am", etc.
    m = re.search(
        r"(?i)\b(?:in|key\s*[:=]?)\s+([A-G](?:#|b)?)\s*(major|minor|maj|min|m)?\b",
        text,
    )
    if not m:
        return None
    root = m.group(1)[0].upper() + (m.group(1)[1:] if len(m.group(1)) > 1 else "")
    mode_raw = (m.group(2) or "").lower()
    if mode_raw in ("min", "minor", "m"):
        return f"{root} minor"
    if mode_raw in ("maj", "major", ""):
        # Require explicit major/minor/m or "key" prefix so "in A hurry" doesn't match "A major"!
        if mode_raw == "" and not re.search(r"(?i)\bkey\b", m.group(0)):
            return None
        return f"{root} major"
    return None


def _extract_duration(text: str) -> Optional[float]:
    m = re.search(r"(?i)\b(\d+(?:\.\d+)?)\s*(?:seconds?|secs?|s)\b", text)
    if m:
        return float(m.group(1))
    m_min = re.search(r"(?i)\b(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b", text)
    if m_min:
        return float(m_min.group(1)) * 60.0
    return None


def _is_negated_cue(lower: str, match_start: int) -> bool:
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


def _detect_genre(text: str, pre_sanitized_text: Optional[str] = None) -> str:
    # Prefer genre cues from the user's pre-sanitized prompt so copyright replacement
    # descriptors never override the user's intended genre.
    for candidate in ([pre_sanitized_text, text] if pre_sanitized_text else [text]):
        lower = candidate.lower()
        hits: List[tuple[int, int, str]] = []
        for priority_idx, (genre, kws) in enumerate(_GENRE_KEYWORDS.items()):
            for kw in kws:
                for m in re.finditer(rf"\b{re.escape(kw)}\b", lower):
                    if _is_negated_cue(lower, m.start()):
                        continue
                    hits.append((m.start(), priority_idx, genre))
                    break
                if any(h[2] == genre for h in hits):
                    break
        if hits:
            hits.sort(key=lambda item: (item[0], item[1]))
            return hits[0][2]
    lower = text.lower()
    if "piano" in lower and any(w in lower for w in ("emotional", "sad", "heartfelt", "heartbreaking", "sorrowful")):
        return "cinematic"
    return "ambient" if "calm" in lower else "acoustic"


def _extract_instruments_and_exclusions(text: str) -> tuple[List[str], List[str]]:
    lower = text.lower()
    positive_matches: List[tuple[int, str]] = []
    excluded: List[str] = []
    # Match longest aliases first to prevent overlapping sub-spans, then restore prompt appearance order.
    occupied_spans: List[tuple[int, int]] = []
    for phrase in sorted(_KNOWN_INSTRUMENTS, key=len, reverse=True):
        for m in re.finditer(rf"(?<!\w){re.escape(phrase)}(?!\w)", lower):
            if any(not (m.end() <= s or m.start() >= e) for s, e in occupied_spans):
                continue
            occupied_spans.append((m.start(), m.end()))
            canonical = _INSTRUMENT_ALIASES[phrase]
            if _is_negated_cue(lower, m.start()):
                if canonical not in excluded:
                    excluded.append(canonical)
                continue
            positive_matches.append((m.start(), canonical))

    positive_matches.sort(key=lambda item: item[0])
    has_specific_guitar = any("guitar" in c and c != "guitar" for _, c in positive_matches)
    has_specific_bass = any("bass" in c and c != "bass" for _, c in positive_matches)

    found: List[str] = []
    for _, canonical in positive_matches:
        if canonical == "guitar" and has_specific_guitar:
            continue
        if canonical == "bass" and has_specific_bass:
            continue
        if canonical not in excluded and canonical not in found:
            found.append(canonical)
    return found, excluded


def _extract_instruments(text: str) -> List[str]:
    found, _ = _extract_instruments_and_exclusions(text)
    return found


def parse_prompt(raw_prompt: str) -> tuple[ParsedPromptHints, List[str], dict]:
    """Normalize language, enforce safety filter, and extract structured musical hints."""
    lang_res = normalize_prompt_language(raw_prompt)
    safety_res = sanitize_prompt_safety(lang_res.normalized_english_prompt)

    warnings = list(lang_res.notes) + list(safety_res.warnings)
    clean_text = safety_res.sanitized_prompt
    lower = clean_text.lower()

    explicit_inst, excluded_inst = _extract_instruments_and_exclusions(clean_text)
    hints = ParsedPromptHints(
        raw_prompt=raw_prompt,
        normalized_prompt=clean_text,
        detected_language=lang_res.detected_language,
        explicit_tempo_bpm=_extract_tempo(clean_text),
        explicit_key=_extract_key(clean_text),
        explicit_duration_s=_extract_duration(clean_text),
        explicit_instruments=explicit_inst,
        excluded_instruments=excluded_inst,
        detected_genre=_detect_genre(clean_text, pre_sanitized_text=lang_res.normalized_english_prompt),
        requests_vocals=safety_res.vocals_stripped,
        has_dynamic_arc=any(
            tok in lower for tok in ("build", "builds", "climax", "ending", "finish", "drop", "grow", "escalat")
        ),
    )
    safety_flags = {
        "copyright_sanitized": safety_res.copyright_sanitized,
        "vocals_stripped": safety_res.vocals_stripped,
        "translated_from_non_english": lang_res.was_translated,
    }
    return hints, warnings, safety_flags
