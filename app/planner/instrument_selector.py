"""Instrumentation selector ensuring coherent stem-friendly instrumental arrangements."""

from __future__ import annotations

from typing import List, Tuple

_GENRE_INSTRUMENTS = {
    "meditation": ["piano", "ambient synth pad", "soft harp", "warm sub bass"],
    "ambient": ["warm synth pad", "soft piano", "subtle bass", "light brushed percussion"],
    "lo-fi": ["rhodes electric piano", "dusty lo-fi drums", "warm sub bass", "muted guitar"],
    "cinematic": ["piano", "orchestral strings", "cinematic percussion", "deep cello bass"],
    "orchestral": ["violin", "cello", "orchestral strings", "brass", "timpani"],
    "suspense": ["tense pulsing strings", "deep synth bass", "cinematic percussion", "piano motif"],
    "corporate": ["bright muted guitar", "piano", "tight pop drums", "warm electric bass"],
    "electronic": ["analog synth lead", "punchy electronic drums", "synth bass", "arpeggiated synth pads"],
    "rock": ["electric guitar", "electric bass", "drums", "piano"],
    "hip-hop": ["sub bass", "drums", "rhodes", "synth pad"],
    "funk": ["electric bass", "electric guitar", "drums", "brass"],
    "pop": ["piano", "acoustic guitar", "drums", "electric bass"],
    "acoustic": ["acoustic guitar", "piano", "light drums", "warm upright bass"],
    "playful": ["marimba", "pizzicato strings", "bouncy bass", "light drums"],
    "jazz": ["warm piano", "upright bass", "brushed drums", "soft guitar"],
}


def _conflicts_with_excluded(candidate: str, excluded: List[str]) -> bool:
    if not excluded:
        return False
    low = candidate.lower()
    for ex in excluded:
        ex_low = ex.lower()
        if ex_low == low or ex_low in low:
            return True
        if ex_low in ("drums", "percussion") and any(w in low for w in ("drum", "percussion", "kick", "timpani")):
            return True
        if "bass" in ex_low and "bass" in low:
            return True
    return False


def select_instruments_with_requirements(
    explicit_instruments: List[str],
    genre: str,
    mood: str,
    excluded_instruments: List[str] | None = None,
) -> Tuple[List[str], List[str], List[str]]:
    """Return `(all_instruments, required_instruments, optional_instruments)`.

    Explicitly user-named instruments are required for prompt-fidelity validation;
    genre-default or structural coverage instruments remain optional and never override
    explicit user exclusions (e.g. 'no drums', 'without bass').
    """
    excluded = [e.strip().lower() for e in (excluded_instruments or []) if e and e.strip()]
    required: List[str] = []
    for inst in explicit_instruments:
        norm = inst.strip().lower()
        if norm and norm not in required and norm not in excluded:
            required.append(norm)

    defaults = list(_GENRE_INSTRUMENTS.get(genre, _GENRE_INSTRUMENTS["acoustic"]))
    combined: List[str] = list(required)
    optional: List[str] = []
    for inst in defaults:
        norm = inst.strip().lower()
        if norm and norm not in combined and not _conflicts_with_excluded(norm, excluded):
            combined.append(norm)
            optional.append(norm)

    # Ensure rhythmic & harmonic coverage unless user explicitly excluded that role
    has_drums = any(any(w in i for w in ("drum", "percussion", "kick", "timpani")) for i in combined)
    has_bass = any("bass" in i or "cello" in i for i in combined)
    if not has_drums and not _conflicts_with_excluded("drums", excluded):
        default_drum = "soft ambient pulse percussion" if genre == "meditation" else "subtle drums"
        combined.append(default_drum)
        optional.append(default_drum)
    if not has_bass and not _conflicts_with_excluded("bass", excluded):
        combined.append("warm bass")
        optional.append("warm bass")

    trimmed = combined[: max(5, len(required))]
    required_set = set(required)
    final_optional = [i for i in trimmed if i not in required_set]
    return trimmed, required, final_optional


def select_instruments(
    explicit_instruments: List[str],
    genre: str,
    mood: str,
) -> List[str]:
    all_inst, _, _ = select_instruments_with_requirements(explicit_instruments, genre, mood)
    return all_inst
