"""Multilingual prompt detection and musical-concept translation into English."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Tuple

# Offline multilingual musical lexicon covering Spanish, French, German, Portuguese,
# Italian, Hindi (Devanagari + transliterated), Japanese, Korean, Chinese, and Arabic.
_PHRASE_MAP: List[Tuple[str, str]] = [
    # Spanish
    ("música", "music"),
    ("musica", "music"),
    ("relajante", "relaxing"),
    ("tranquila", "calm"),
    ("tranquilo", "calm"),
    ("energética", "energetic"),
    ("energetica", "energetic"),
    ("alegre", "cheerful"),
    ("triste", "melancholic"),
    ("épica", "epic"),
    ("epica", "epic"),
    ("cinematográfica", "cinematic"),
    ("cinematografica", "cinematic"),
    ("suave", "soft"),
    ("rápida", "fast"),
    ("lenta", "slow"),
    ("guitarra acústica", "acoustic guitar"),
    ("batería", "drums"),
    ("bajo", "bass"),
    ("cuerdas", "strings"),
    ("sin voz", "instrumental"),
    ("para meditación", "for meditation"),
    ("para", "for"),
    ("con", "with"),
    ("y", "and"),
    ("de", "of"),
    ("sin", "without"),
    ("avec", "with"),
    ("et", "and"),
    ("pour", "for"),
    ("mit", "with"),
    ("und", "and"),
    ("für", "for"),
    ("meditación", "meditation"),
    # French
    ("musique", "music"),
    ("calme", "calm"),
    ("douce", "soft"),
    ("doux", "soft"),
    ("énergique", "energetic"),
    ("joyeuse", "cheerful"),
    ("mélancolique", "melancholic"),
    ("cinématographique", "cinematic"),
    ("guitare acoustique", "acoustic guitar"),
    ("batterie", "drums"),
    ("basse", "bass"),
    ("cordes", "strings"),
    ("électronique", "electronic"),
    ("méditation", "meditation"),
    # German
    ("musik", "music"),
    ("ruhige", "calm"),
    ("ruhig", "calm"),
    ("entspannend", "relaxing"),
    ("fröhlich", "cheerful"),
    ("traurig", "melancholic"),
    ("episch", "epic"),
    ("elektronisch", "electronic"),
    ("klavier", "piano"),
    ("akustische gitarre", "acoustic guitar"),
    ("schlagzeug", "drums"),
    ("streicher", "strings"),
    ("spannung", "suspense"),
    # Portuguese
    ("animada", "energetic"),
    ("suave", "soft"),
    ("violão", "acoustic guitar"),
    ("bateria", "drums"),
    ("cordas", "strings"),
    # Hindi (Devanagari)
    ("शांत", "calm"),
    ("ध्यान", "meditation"),
    ("पियानो", "piano"),
    ("संगीत", "music"),
    ("ऊर्जावान", "energetic"),
    ("खुश", "cheerful"),
    ("उदास", "emotional melancholic"),
    ("इलेक्ट्रॉनिक", "electronic"),
    ("गिटार", "guitar"),
    ("तबला", "percussion"),
    # Japanese
    ("穏やかな", "calm"),
    ("静かな", "quiet soft"),
    ("ピアノ", "piano"),
    ("音楽", "music"),
    ("楽しい", "playful cheerful"),
    ("悲しい", "emotional melancholic"),
    ("映画", "cinematic"),
    ("電子音楽", "electronic music"),
    ("瞑想", "meditation"),
    ("激しい", "intense energetic"),
    ("ギター", "guitar"),
    ("ドラム", "drums"),
    # Korean
    ("차분한", "calm"),
    ("피아노", "piano"),
    ("음악", "music"),
    ("신나는", "energetic uplifting"),
    ("슬픈", "melancholic emotional"),
    ("명상", "meditation"),
    ("전자음악", "electronic music"),
    # Chinese
    ("平静", "calm"),
    ("放松", "relaxing"),
    ("钢琴", "piano"),
    ("音乐", "music"),
    ("欢快", "cheerful playful"),
    ("史诗", "epic cinematic"),
    ("电子", "electronic"),
    ("冥想", "meditation"),
    ("吉他", "guitar"),
    ("鼓", "drums"),
    # Arabic
    ("هادئة", "calm"),
    ("موسيقى", "music"),
    ("بيانو", "piano"),
    ("حماسية", "energetic"),
    ("حزينة", "melancholic"),
    ("تأمل", "meditation"),
    # Tamil
    ("பின்னணி இசை", "background music"),
    ("குரல் இல்லாமல்", "no vocals"),
    ("பாடல் இல்லாமல்", "instrumental no vocals"),
    ("வாத்திய இசை", "instrumental music"),
    ("அகௌஸ்டிக் கிட்டார்", "acoustic guitar"),
    ("அமைதியான", "calm"),
    ("இனிமையான", "warm pleasant"),
    ("மகிழ்ச்சியான", "happy cheerful"),
    ("உற்சாகமான", "energetic uplifting"),
    ("சோகமான", "melancholic sad"),
    ("மென்மையான", "soft gentle"),
    ("தியானம்", "meditation"),
    ("தியான", "meditation"),
    ("இசை", "music"),
    ("பியானோ", "piano"),
    ("கிட்டார்", "guitar"),
    ("டிரம்ஸ்", "drums"),
    ("பேஸ்", "bass"),
    ("தபேலா", "percussion"),
    ("வயலின்", "violin"),
]

_LANG_MARKERS = {
    "es": ("música", "musica", "relajante", "tranquila", "tranquilo", "energética", "alegre", "cuerdas", "guitarra", "batería", "bajo", "suave", "sin voz", "meditación", "para", "con"),
    "fr": ("musique", "douce", "doux", "énergique", "joyeuse", "mélancolique", "cinématographique", "guitare", "batterie", "cordes", "électronique", "méditation", "avec", "pour"),
    "de": ("musik", "ruhige", "ruhig", "entspannend", "fröhlich", "traurig", "elektronisch", "klavier", "gitarre", "schlagzeug", "streicher", "spannung", "für", "mit"),
    "pt": ("violão", "animada", "música", "bateria", "cordas"),
}

_ENGLISH_DOMINANCE_WORDS = {
    "the", "with", "and", "for", "of", "from", "this", "that", "throughout", "into",
    "music", "track", "instrumental", "featuring", "create", "generate", "playing",
    "warm", "happy", "uplifting", "calm", "soft", "gentle", "cheerful", "energetic",
    "acoustic", "upright", "guitar", "piano", "bass", "drums", "percussion", "strings",
    "no", "vocals", "without", "singing", "original", "distinct", "musical", "role",
}


@dataclass
class LanguageNormalizationResult:
    detected_language: str
    normalized_english_prompt: str
    was_translated: bool
    notes: List[str]


def detect_language(text: str) -> str:
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta"
    if re.search(r"[\u3040-\u30FF]", text):
        return "ja"
    if re.search(r"[\uAC00-\uD7AF]", text):
        return "ko"
    if re.search(r"[\u4E00-\u9FFF]", text):
        return "zh"
    if re.search(r"[\u0600-\u06FF]", text):
        return "ar"

    lower = text.lower()
    ascii_tokens = re.findall(r"[a-z]+", lower)
    english_hits = sum(1 for tok in ascii_tokens if tok in _ENGLISH_DOMINANCE_WORDS)

    best_lang = "en"
    best_score = 0
    for lang, markers in _LANG_MARKERS.items():
        score = 0
        for m in markers:
            token = m.strip()
            if re.search(rf"(?<!\w){re.escape(token)}(?!\w)", lower):
                # Non-ASCII diacritic words and multi-char non-ambiguous terms carry higher weight
                score += 2 if not token.isascii() or len(token) >= 5 else 1
        if score > best_score:
            best_score = score
            best_lang = lang

    if best_lang == "en" or best_score == 0:
        return "en"
    # Prevent single borrowed words in predominantly English prompts from misclassifying as non-English
    if english_hits >= 3 and best_score < 3:
        return "en"
    if english_hits >= 2 and best_score <= 1:
        return "en"
    return best_lang


def normalize_prompt_language(prompt: str) -> LanguageNormalizationResult:
    """Detect non-English prompts and translate musical terms into clean English instructions."""
    lang = detect_language(prompt)
    if lang == "en":
        return LanguageNormalizationResult(
            detected_language="en",
            normalized_english_prompt=prompt.strip(),
            was_translated=False,
            notes=[],
        )

    translated = prompt
    matched_concepts: List[str] = []
    # Sort longest phrases first so multi-word phrases translate cleanly
    for src, dst in sorted(_PHRASE_MAP, key=lambda kv: len(kv[0]), reverse=True):
        if src.isascii():
            pattern = re.compile(rf"(?i)(?<!\w){re.escape(src)}(?!\w)")
            if pattern.search(translated):
                translated = pattern.sub(f" {dst} ", translated)
                matched_concepts.append(dst)
        else:
            if src.lower() in translated.lower():
                translated = re.sub(rf"(?i){re.escape(src)}", f" {dst} ", translated)
                matched_concepts.append(dst)

    # Reorder common Spanish/Romance post-nominal adjectives for natural English phrasing
    translated = re.sub(r"\s+", " ", translated).strip()
    translated = re.sub(r"(?i)\bmusic relaxing\b", "relaxing music", translated)
    translated = re.sub(r"(?i)\bpiano soft\b", "soft piano", translated)
    translated = re.sub(r"(?i)\bmusic calm\b", "calm music", translated)

    # Remove leftover stray non-ASCII tokens cleanly without splitting ASCII words
    cleaned_tokens = [tok for tok in translated.split() if tok.isascii()]
    ascii_clean = re.sub(r"\s+([.,;!?])", r"\1", " ".join(cleaned_tokens)).strip(" .")
    if ascii_clean:
        normalized = ascii_clean
    elif matched_concepts:
        normalized = ", ".join(dict.fromkeys(matched_concepts))
    else:
        normalized = "calm instrumental background music"

    note = f"Translated non-English prompt (detected language '{lang}') into English musical intent: '{normalized}'."
    return LanguageNormalizationResult(
        detected_language=lang,
        normalized_english_prompt=normalized,
        was_translated=True,
        notes=[note],
    )
