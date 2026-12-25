"""Phase 2 tests covering 10 distinct prompts and 6 edge/safety cases."""

from __future__ import annotations

import pytest

from app.planner import MusicPlanner

TEN_DIVERSE_PROMPTS = [
    ("cinematic", "Create dramatic cinematic orchestral music that builds towards an exciting ending."),
    ("lo-fi", "Create lo-fi music with soft drums and relaxing piano."),
    ("corporate", "Generate uplifting corporate background music for a tech product launch."),
    ("electronic", "Generate energetic electronic music for a product advertisement."),
    ("acoustic", "Generate cheerful acoustic music with a warm feeling."),
    ("suspense", "Create tense suspense thriller underscore with dark pulsing strings."),
    ("playful", "Create playful quirky marimba music for a fun animated video."),
    ("meditation", "Create calm piano music for a meditation video."),
    ("emotional", "Create emotional heartfelt piano and cello soundtrack."),
    ("energetic", "Generate fast driving energetic synth rock instrumental."),
]


def test_ten_diverse_prompts_produce_meaningfully_different_plans() -> None:
    planner = MusicPlanner()
    plans = [planner.create_plan(prompt=p, duration_s=30.0) for _, p in TEN_DIVERSE_PROMPTS]

    for (label, _), plan in zip(TEN_DIVERSE_PROMPTS, plans):
        assert plan.validation_passed is True, f"Plan failed for {label}: {plan.validation_errors}"
        assert plan.vocals is False
        assert plan.duration_s == 30.0
        assert len(plan.sections) >= 3
        assert plan.sections[0].start_s == 0.0
        assert plan.sections[-1].end_s == 30.0
        # Ensure key_verified is False when auto-selected
        assert plan.key_source == "planner_inferred"
        assert plan.key_verified is False

    # Distinct prompts must produce distinct combinations of genre/mood/tempo/key/instruments
    signatures = {
        (p.genre, p.mood, p.tempo_bpm, p.key, tuple(p.instruments))
        for p in plans
    }
    assert len(signatures) >= 8


def test_contradictory_mood_prompt_handled_with_warning() -> None:
    planner = MusicPlanner()
    plan = planner.create_plan("Create calm but aggressive electronic music", duration_s=30.0)
    assert plan.validation_passed is True
    assert any("contradictory" in w.lower() or "contrasting" in w.lower() for w in plan.warnings)
    assert plan.energy == "low_to_high"
    assert all("_to_" not in s.mood for s in plan.sections)


def test_non_english_prompt_translated_and_preserved() -> None:
    planner = MusicPlanner()
    plan = planner.create_plan("Música relajante con piano suave y guitarra acústica para meditación.", duration_s=30.0)
    assert plan.detected_language == "es"
    assert plan.safety_flags["translated_from_non_english"] is True
    assert "M sica" not in plan.normalized_english_prompt
    assert "relaxing music with soft piano and acoustic guitar for meditation" in plan.normalized_english_prompt.lower()
    assert "piano" in plan.instruments
    assert plan.mood in ("calm", "meditative", "relaxing")


def test_vocal_request_stripped_and_warned() -> None:
    planner = MusicPlanner()
    plan = planner.create_plan("Upbeat pop music with female singing and choir vocals", duration_s=25.0)
    assert plan.vocals is False
    assert plan.safety_flags["vocals_stripped"] is True
    assert any("instrumental" in w.lower() for w in plan.warnings)


def test_existing_song_and_artist_sanitized_with_warning() -> None:
    planner = MusicPlanner()
    plan = planner.create_plan("Epic soundtrack like Hans Zimmer and Blinding Lights", duration_s=30.0)
    assert plan.safety_flags["copyright_sanitized"] is True
    assert plan.genre == "cinematic"
    assert "hans zimmer" not in plan.provider_prompt.lower()
    assert "blinding lights" not in plan.provider_prompt.lower()
    assert any("copyright" in w.lower() for w in plan.warnings)


def test_user_provided_tempo_and_key_honored() -> None:
    planner = MusicPlanner()
    plan = planner.create_plan(
        "energetic electronic music at 132 bpm in F# minor",
        duration_s=30.0,
    )
    assert plan.tempo_bpm == 132.0
    assert plan.tempo_source == "user"
    assert plan.key == "F# minor"
    assert plan.key_source == "user"
    assert plan.key_verified is False


def test_invalid_and_close_user_sections_validated_and_repaired() -> None:
    planner = MusicPlanner()
    plan = planner.create_plan(
        "warm acoustic music",
        duration_s=20.0,
        user_sections=[
            {"start_s": 0.0, "mood": "calm intro"},
            {"start_s": 0.8, "mood": "too close"},
            {"start_s": 10.0, "mood": "main"},
            {"start_s": 25.0, "mood": "after end"},
        ],
    )
    assert plan.validation_passed is True
    assert len(plan.sections) == 2
    assert any("<1.5s" in w for w in plan.warnings)
    assert any(">= track duration" in w for w in plan.warnings)


def test_ordinary_mood_words_do_not_trigger_copyright_false_positives() -> None:
    planner = MusicPlanner()
    prompts = [
        "Happy and uplifting acoustic background music with gentle guitar, cheerful piano, soft percussion and a warm positive atmosphere.",
        "Sad, relaxing, uplifting, cheerful, and energetic background music with time to breathe",
        "Acoustic guitar sounding like gentle rain at dawn",
    ]
    for prompt in prompts:
        plan = planner.create_plan(prompt, duration_s=30.0)
        assert plan.safety_flags["copyright_sanitized"] is False, f"False positive for: {prompt}"
        assert not any("copyright" in w.lower() or "existing song" in w.lower() for w in plan.warnings)

    happy_plan = planner.create_plan(prompts[0], duration_s=30.0)
    assert "happy" in happy_plan.normalized_english_prompt.lower()
    assert happy_plan.genre == "acoustic"


def test_genuine_song_cover_and_artist_imitation_requests_are_sanitized() -> None:
    planner = MusicPlanner()
    imitation_prompts = [
        "Cover of Happy by Pharrell Williams for a commercial",
        "Make an upbeat pop track in the style of Taylor Swift",
        "Create a remake of Bohemian Rhapsody with piano",
    ]
    for prompt in imitation_prompts:
        plan = planner.create_plan(prompt, duration_s=30.0)
        assert plan.safety_flags["copyright_sanitized"] is True, f"Missed copyright ref in: {prompt}"
        assert any("copyright" in w.lower() or "existing song" in w.lower() for w in plan.warnings)
        assert "taylor swift" not in plan.provider_prompt.lower()
        assert "pharrell" not in plan.provider_prompt.lower()
        assert "bohemian rhapsody" not in plan.provider_prompt.lower()


def test_bf1f8973_prompt_no_false_copyright_or_vocal_warnings() -> None:
    planner = MusicPlanner()
    prompt = (
        "Happy and uplifting acoustic instrumental music featuring a clearly audible warm upright bass "
        "playing a distinct rhythmic bassline, gentle acoustic guitar, cheerful piano and soft percussion. "
        "The bass must be a prominent independent instrument throughout the track. Original composition, no vocals."
    )
    plan = planner.create_plan(prompt, duration_s=30.0, tempo_bpm=110.0, key="G major")

    assert plan.safety_flags["copyright_sanitized"] is False
    assert plan.safety_flags["vocals_stripped"] is False
    assert plan.vocals is False
    assert plan.genre == "acoustic"
    assert plan.tempo_bpm == 110.0
    assert plan.key == "G major"
    assert "upright bass" in plan.instruments
    assert "acoustic guitar" in plan.instruments
    assert "piano" in plan.instruments
    assert set(["acoustic guitar", "upright bass", "percussion", "piano"]).issubset(set(plan.required_instruments))
    assert "soul-pop" not in plan.normalized_english_prompt.lower()
    assert "handclaps" not in plan.normalized_english_prompt.lower()
    assert "groovy bass" not in plan.normalized_english_prompt.lower()
    assert "no instrumental melody" not in plan.normalized_english_prompt.lower()
    assert "no vocals" in plan.normalized_english_prompt.lower()
    assert plan.warnings == []


def test_required_vs_optional_and_negated_instruments_in_planner() -> None:
    planner = MusicPlanner()
    # Explicit piano only; genre defaults (harp, synth pad, sub bass, pulse percussion) remain optional
    med = planner.create_plan("Calm piano music for a meditation video", duration_s=30.0)
    assert med.required_instruments == ["piano"]
    assert len(med.optional_instruments) >= 2
    assert "piano" not in med.optional_instruments

    # Ambient with no named instruments -> zero required instruments
    amb = planner.create_plan("Create calm electronic ambient music", duration_s=30.0)
    assert amb.required_instruments == []
    assert len(amb.optional_instruments) >= 3

    # Negated drums/bass must not become required instruments
    neg = planner.create_plan("Warm acoustic piano without drums and no bass", duration_s=30.0)
    assert neg.required_instruments == ["piano"]
    assert "drums" not in neg.required_instruments
    assert "bass" not in neg.required_instruments


def test_negative_vocal_phrases_preserved_while_positive_vocals_still_stripped() -> None:
    planner = MusicPlanner()
    for neg_prompt in (
        "Sad romantic piano melody without singing or lyrics, instrumental only",
        "Energetic uplifting acoustic groove, no vocals, avoid rap, vocals prohibited",
        "Calm ambient meditation pad without female voice or choir",
    ):
        plan = planner.create_plan(neg_prompt, duration_s=20.0)
        assert plan.safety_flags["copyright_sanitized"] is False, neg_prompt
        assert plan.safety_flags["vocals_stripped"] is False, neg_prompt
        assert "no instrumental melody" not in plan.normalized_english_prompt.lower()
        assert "without instrumental melody" not in plan.normalized_english_prompt.lower()

    mixed = planner.create_plan("Upbeat pop with female singing, no rap", duration_s=20.0)
    assert mixed.safety_flags["vocals_stripped"] is True
    assert "no rap" in mixed.normalized_english_prompt.lower()
    assert "no instrumental melody" not in mixed.normalized_english_prompt.lower()

    musical_role = planner.create_plan(
        "Create an original cheerful acoustic instrumental with acoustic guitar, piano, upright bass and soft percussion. "
        "Give each instrument a distinct musical role. No vocals.",
        duration_s=30.0,
    )
    assert musical_role.detected_language == "en"
    assert musical_role.safety_flags["translated_from_non_english"] is False


def test_language_detection_english_spanish_tamil_and_mixed_prompts() -> None:
    planner = MusicPlanner()

    # English prompt including Latin-looking tokens ('con' / 'musical') must stay English and untranslated
    en_prompt = (
        "Original upbeat acoustic track with upright bass con arco, acoustic guitar, piano and light drums. "
        "Give each instrument a distinct musical role. No vocals."
    )
    en_plan = planner.create_plan(en_prompt, duration_s=20.0)
    assert en_plan.detected_language == "en"
    assert en_plan.safety_flags["translated_from_non_english"] is False
    assert en_plan.normalized_english_prompt == en_prompt
    assert set(["upright bass", "acoustic guitar", "piano"]).issubset(set(en_plan.required_instruments))

    # Pure Tamil prompt -> detected 'ta', translated into English preserving instruments
    ta_prompt = "அமைதியான தியான பியானோ இசை, குரல் இல்லாமல்"
    ta_plan = planner.create_plan(ta_prompt, duration_s=20.0)
    assert ta_plan.detected_language == "ta"
    assert ta_plan.safety_flags["translated_from_non_english"] is True
    assert "piano" in ta_plan.required_instruments
    assert ta_plan.vocals is False

    # Mixed Tamil + English prompt -> preserves multi-word English technical instrument names
    mixed_ta_en = "அமைதியான இசை with upright bass and acoustic guitar, no vocals"
    mixed_ta_plan = planner.create_plan(mixed_ta_en, duration_s=20.0)
    assert mixed_ta_plan.detected_language == "ta"
    assert "upright bass" in mixed_ta_plan.normalized_english_prompt.lower()
    assert "acoustic guitar" in mixed_ta_plan.normalized_english_prompt.lower()
    assert set(["upright bass", "acoustic guitar"]).issubset(set(mixed_ta_plan.required_instruments))

    # Mixed Spanish + English prompt -> detects 'es' and keeps technical English instruments intact
    mixed_es_en = "Música relajante con upright bass y piano suave, sin voz"
    mixed_es_plan = planner.create_plan(mixed_es_en, duration_s=20.0)
    assert mixed_es_plan.detected_language == "es"
    assert "upright bass" in mixed_es_plan.normalized_english_prompt.lower()
    assert set(["upright bass", "piano"]).issubset(set(mixed_es_plan.required_instruments))


def test_e45913d2_heartbreaking_scene_and_diverse_scene_mood_regressions() -> None:
    planner = MusicPlanner()

    # 1. Heartbreaking man-and-mother scene (exact e45913d2 prompt pattern)
    hb_prompt = (
        "Create a deeply emotional and heartbreaking modern Indian cinematic instrumental soundtrack "
        "for a scene where a grown man breaks down in tears in front of his mother. Begin with intimate, "
        "delicate piano notes expressing loneliness, regret and vulnerability. Introduce warm acoustic "
        "guitar arpeggios with gentle fingerpicking, followed by expressive orchestral strings and rich "
        "cello harmonies. Gradually build the emotional intensity with soft cinematic percussion and a "
        "powerful, beautiful string arrangement towards the ending. No vocals, no dialogue, "
        "no aggressive electronic sounds. emotional and melancholic mood."
    )
    hb = planner.create_plan(hb_prompt, duration_s=30.0)
    assert hb.mood == "emotional"
    assert "_to_" not in hb.mood
    assert "aggressive" not in hb.secondary_moods
    assert "melancholic" in hb.secondary_moods
    assert not any("contradictory" in w.lower() for w in hb.warnings)
    assert hb.instruments[:2] == ["piano", "acoustic guitar"]
    # Piano leads the intimate opening; percussion enters gradually later rather than beat-1 pocket
    assert hb.sections[0].instruments == ["piano"]
    assert "percussion" not in hb.sections[0].instruments
    assert "percussion maintains a steady rhythmic pocket" not in hb.provider_prompt.lower()
    assert hb.key == "D minor"
    assert hb.key_verified is False

    # 1b. Heartbreaking man-and-mother scene with drums/percussion explicitly excluded
    hb_no_drums = (
        "Create a deeply emotional and heartbreaking modern Indian cinematic instrumental soundtrack "
        "for a scene where a grown man breaks down in tears in front of his mother. Begin with intimate, "
        "delicate piano notes expressing loneliness, regret and vulnerability. Introduce expressive solo cello "
        "and emotional orchestral strings with warm acoustic guitar arpeggios. Gradually build the emotion "
        "slowly with rich string harmonies, gentle guitar textures and a powerful cinematic orchestral swell "
        "towards the ending. Maintain a natural melodic flow, beautiful harmonies and smooth transitions. "
        "Instrumental only. No vocals, no dialogue, no drums, no percussion and no aggressive electronic sounds. "
        "emotional and melancholic mood."
    )
    hb_nd = planner.create_plan(hb_no_drums, duration_s=30.0)
    assert hb_nd.mood == "emotional"
    assert "aggressive" not in hb_nd.secondary_moods and "cheerful" not in hb_nd.secondary_moods
    assert set(["percussion", "drums"]).issubset(set(hb_nd.excluded_instruments))
    assert all("drum" not in i and "percussion" not in i for i in hb_nd.instruments)
    assert hb_nd.sections[0].instruments == ["piano"]
    assert set(["cello", "strings", "acoustic guitar"]).issubset(set(hb_nd.sections[1].instruments))
    assert all(s.transition != "drop_impact" for s in hb_nd.sections)
    assert hb_nd.key == "D minor" and hb_nd.key_verified is False

    # 2. Melancholic romantic scene (no false bright-vs-dark contradiction from warm/romantic)
    rom = planner.create_plan(
        "A melancholic romantic scene with warm cello, tender piano, and violin, no drums",
        duration_s=30.0,
    )
    assert rom.mood == "melancholic"
    assert "romantic" in rom.secondary_moods
    assert not any("contradictory" in w.lower() for w in rom.warnings)
    assert "drums" in rom.excluded_instruments
    assert all("drum" not in i for i in rom.instruments)
    assert all(all("drum" not in i for i in s.instruments) for s in rom.sections)

    # 3. Retro action scene -> high/energetic groove, immediate opening entry for bass & drums
    retro = planner.create_plan(
        "Retro action chase scene with driving synth bass, punchy drums and lead synth",
        duration_s=30.0,
    )
    assert retro.mood in ("retro", "energetic")
    assert retro.energy in ("high", "medium_to_high")
    assert not any("contradictory" in w.lower() for w in retro.warnings)
    assert "synth bass" in retro.sections[0].instruments
    assert "drums" in retro.sections[0].instruments
    assert retro.sections[0].transition == "immediate_entry"
    assert "enters immediately at 0.0s" in retro.provider_prompt.lower()

    # 4. Happy acoustic scene -> bright positive mood, no copyright false positive
    happy = planner.create_plan(
        "Happy sunny acoustic guitar and cheerful piano with upright bass and light percussion, no vocals",
        duration_s=30.0,
    )
    assert happy.mood == "cheerful"
    assert happy.safety_flags["copyright_sanitized"] is False
    assert happy.safety_flags["vocals_stripped"] is False
    assert "upright bass" in happy.sections[0].instruments
    assert "percussion" in happy.sections[0].instruments

    # 5. Explicit immediate bass & percussion entry requested -> beat-1 entry in both plan and provider_prompt
    imm = planner.create_plan(
        "Calm jazz lounge track with immediate upright bass and brushed drums from beat 1 plus piano",
        duration_s=30.0,
    )
    assert "upright bass" in imm.sections[0].instruments
    assert "drums" in imm.sections[0].instruments
    assert imm.sections[0].transition == "immediate_entry"
    assert "do not delay bass entry" in imm.provider_prompt.lower()
    assert "no silent drum intro" in imm.provider_prompt.lower()

    # 6. Genuine contradictory mood still produces arc & warning without breaking negated scenes
    contra = planner.create_plan(
        "Create a sad melancholic piano piece turning cheerful and uplifting at the end",
        duration_s=30.0,
    )
    assert "_to_" in contra.mood
    assert any("contradictory" in w.lower() for w in contra.warnings)
