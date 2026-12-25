"""Copyright, artist imitation, and instrumental-only safety filter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

# Known artists/composers -> generic non-infringing musical descriptors
_ARTIST_STYLE_MAP: Dict[str, str] = {
    "hans zimmer": "sweeping orchestral brass, pulsing strings, and deep cinematic percussion",
    "ludovico einaudi": "minimalist expressive solo piano with subtle warm strings",
    "taylor swift": "upbeat bright acoustic-pop chords and polished rhythm section",
    "drake": "moody nocturnal synth pads, deep sub bass, and crisp trap percussion",
    "daft punk": "retro analog synth bassline, crisp electronic drums, and funk-inspired chords",
    "coldplay": "anthemic atmospheric guitar pads, warm piano, and driving steady drums",
    "the beatles": "classic melodic pop-rock guitar, warm bass, and acoustic drums",
    "ed sheeran": "warm rhythmic acoustic guitar and light organic percussion",
    "billie eilish": "minimalist dark sub bass, sparse percussion, and moody synth textures",
    "beethoven": "dramatic classical orchestral strings and expressive piano",
    "mozart": "bright classical chamber strings and delicate harpsichord-like piano",
    "john williams": "heroic symphonic orchestra with soaring strings and brass",
    "nujabes": "warm jazzy lo-fi piano chords, mellow bass, and dusty boom-bap drums",
    "deadmau5": "progressive house melodic synth arpeggios and steady four-on-the-floor kick",
    "marshmello": "bright upbeat future-bass synth chords and energetic electronic drums",
    "alan walker": "melodic electronic synth lead with steady mid-tempo EDM drums",
    "a.r. rahman": "lush orchestral textures with warm melodic phrasing and expressive percussion",
    "pharrell williams": "bright upbeat soul-pop handclaps, groovy bass, and cheerful chords",
    "pharrell": "bright upbeat soul-pop handclaps, groovy bass, and cheerful chords",
    "imagine dragons": "punchy stomping rhythmic percussion and driving dark bass",
}

# Unambiguous multi-word copyrighted song titles (lowercase)
_KNOWN_SONGS: Dict[str, str] = {
    "bohemian rhapsody": "dramatic multi-section classic rock arrangement with piano and electric guitar",
    "shape of you": "upbeat tropical-pop marimba synth groove and rhythmic bass",
    "blinding lights": "driving 1980s-inspired retro pulse with bright arpeggiated keyboards",
    "interstellar": "expansive contemplative pipe-organ and warm orchestral pads",
    "despacito": "sunny latin-pop acoustic guitar groove with warm percussion",
    "never gonna give you up": "bright 80s dance-pop synth chords and upbeat bassline",
    "stairway to heaven": "gradually building acoustic folk-rock ballad into energetic guitar climax",
    "take five": "relaxed cool-jazz piano, walking upright bass, and brushed drums",
    "clair de lune": "gentle impressionistic solo piano with soft legato phrasing",
}

# Single-word titles that are also ordinary English / mood words (only match in explicit song/imitation context)
_CONTEXTUAL_SONG_TITLES: Dict[str, str] = {
    "time": "slow-building emotional orchestral strings and repeating piano motif",
    "happy": "bright upbeat soul-pop handclaps, groovy bass, and cheerful chords",
    "believer": "punchy stomping rhythmic percussion and driving dark bass",
}

_VOCAL_KEYWORDS = (
    "vocal",
    "vocals",
    "singing",
    "singer",
    "lyrics",
    "lyric",
    "choir",
    "rap",
    "rapper",
    "spoken word",
    "voiceover",
    "narration",
    "a cappella",
    "acapella",
    "chorus singing",
    "female voice",
    "male voice",
)


_NEGATION_TRIGGER_RE = re.compile(
    r"(?i)\b(?:no|without|non|zero|free\s+of|avoid|exclude|excluding|skip|omit|never|"
    r"don'?t\s+(?:include|add|want|use)|do\s+not\s+(?:include|add|want|use))\b"
)
_POSITIVE_OVERRIDE_RE = re.compile(r"(?i)\b(?:with|add|include|featuring|plus|but|except)\b")
_NEGATION_AFTER_RE = re.compile(
    r"(?i)^\s*(?:prohibited|forbidden|excluded|disabled|omitted|not\s+(?:allowed|included|needed|wanted))\b"
)


def _is_negated_vocal_mention(full_text: str, start: int, end: int) -> bool:
    """Return True when a vocal keyword appears in an explicit negative/exclusion instruction."""
    clause_start = max(
        full_text.rfind(".", 0, start),
        full_text.rfind(",", 0, start),
        full_text.rfind(";", 0, start),
        full_text.rfind("!", 0, start),
        full_text.rfind("?", 0, start),
    )
    prefix = full_text[clause_start + 1 : start]
    if re.search(r"(?i)\bnon-?$", prefix):
        return True
    neg_matches = list(_NEGATION_TRIGGER_RE.finditer(prefix))
    if neg_matches:
        between = prefix[neg_matches[-1].end() :]
        if not _POSITIVE_OVERRIDE_RE.search(between) and len(re.findall(r"[a-zA-Z0-9']+", between)) <= 4:
            return True
    suffix = full_text[end:]
    if _NEGATION_AFTER_RE.search(suffix):
        return True
    return False


@dataclass
class SafetyFilterResult:
    sanitized_prompt: str
    warnings: List[str] = field(default_factory=list)
    copyright_sanitized: bool = False
    vocals_stripped: bool = False
    matched_entities: List[str] = field(default_factory=list)


def sanitize_prompt_safety(prompt: str) -> SafetyFilterResult:
    """Enforce commercial safety: strip real artist/song references and enforce instrumental-only."""
    text = prompt.strip()
    warnings: List[str] = []
    matched: List[str] = []
    copyright_sanitized = False
    vocals_stripped = False

    # 1. Replace unambiguous copyrighted songs
    for song, generic_desc in _KNOWN_SONGS.items():
        pat = re.compile(rf"(?i)\b{re.escape(song)}\b")
        if pat.search(text):
            text = pat.sub(generic_desc, text)
            copyright_sanitized = True
            matched.append(song)

    # 1b. Replace single-word ambiguous song titles ONLY when referenced as a song/cover/imitation
    for song, generic_desc in _CONTEXTUAL_SONG_TITLES.items():
        ctx_pat = re.compile(
            rf"(?i)\b(?:cover of|remake of|recreate|copy|clone|exact version of|song|track)\s+['\"]?{re.escape(song)}['\"]?\b"
            rf"|\b['\"]{re.escape(song)}['\"]\s+by\s+[a-z][a-z\s]{{1,30}}\b"
            rf"|\b{re.escape(song)}\s+by\s+[a-z][a-z\s]{{1,30}}\b"
        )
        if ctx_pat.search(text):
            text = ctx_pat.sub(generic_desc, text)
            copyright_sanitized = True
            matched.append(song)

    # 2. Replace known artists/composers
    for artist, generic_desc in _ARTIST_STYLE_MAP.items():
        pat = re.compile(rf"(?i)(?:in the style of |like |by |sounding like |inspired by )?\b{re.escape(artist)}\b")
        if pat.search(text):
            text = pat.sub(generic_desc, text)
            copyright_sanitized = True
            matched.append(artist)

    # 3. Catch generic artist/song imitation phrasing ("in the style of <Name>", "cover of <Title>", "recreate <Song>")
    # Scope (?i:...) only to the trigger phrase so proper-noun patterns require Title Case names
    # and never false-match phrases like "music like warm acoustic guitar".
    imitation_patterns: List[Tuple[str, str]] = [
        (
            r"(?i:\b(?:cover of|remake of|recreate|copy|clone|exact version of))\s+['\"]?([a-zA-Z0-9\s\-']{2,40})['\"]?",
            "original instrumental inspired by the mood of",
        ),
        (
            r"(?i:\b(?:in the style of|sound(?:ing)? like))\s+([A-Z][a-zA-Z']+(?:\s+[A-Z][a-zA-Z']+){0,2})",
            "original stylistic arrangement",
        ),
    ]
    for pat_str, repl in imitation_patterns:
        m = re.search(pat_str, text)
        if m:
            matched.append(m.group(0).strip())
            text = re.sub(pat_str, repl, text)
            copyright_sanitized = True

    if copyright_sanitized:
        warnings.append(
            "Prompt referenced an existing song, artist, or copyrighted imitation request "
            f"({', '.join(dict.fromkeys(matched))}). Replaced with original generic musical descriptors "
            "to guarantee copyright-safe commercial output."
        )

    # 4. Strip positive vocal / singing / lyrics requests while preserving explicit negative instructions
    for kw in sorted(_VOCAL_KEYWORDS, key=len, reverse=True):
        pat = re.compile(rf"(?i)\b(?:with\s+|featuring\s+|add\s+|include\s+)?{re.escape(kw)}\b")

        def _replace_if_positive(match: re.Match[str]) -> str:
            nonlocal vocals_stripped
            if _is_negated_vocal_mention(text, match.start(), match.end()):
                return match.group(0)
            vocals_stripped = True
            return "instrumental melody"

        text = pat.sub(_replace_if_positive, text)

    if vocals_stripped:
        warnings.append(
            "Prompt requested vocals, singing, or lyrics. MoodSync AI outputs purely instrumental "
            "background music only; vocal request was converted to instrumental lead phrasing."
        )

    text = re.sub(r"\s+", " ", text).strip(" ,;")
    return SafetyFilterResult(
        sanitized_prompt=text or "original instrumental background music",
        warnings=warnings,
        copyright_sanitized=copyright_sanitized,
        vocals_stripped=vocals_stripped,
        matched_entities=matched,
    )
