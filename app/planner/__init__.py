"""Phase 2 Intelligent Music Planner: turns natural-language prompts into validated MusicPlans."""

from __future__ import annotations

from typing import Dict, List, Optional

from app.planner.instrument_selector import select_instruments_with_requirements
from app.planner.key_selector import select_key
from app.planner.mood_analyzer import analyze_mood_and_energy
from app.planner.prompt_parser import parse_prompt
from app.planner.schemas import MusicPlan
from app.planner.section_planner import plan_and_validate_sections
from app.planner.tempo_selector import select_tempo
from app.providers.base import MusicGenerationRequest, SectionSpec


def _build_instrument_role_guidance(
    instruments: List[str],
    excluded: List[str],
    opening_instruments: List[str],
) -> str:
    """Describe clear spectral and rhythmic role separation with honest opening-entry cues."""
    bass_items = [i for i in instruments if any(t in i.lower() for t in ("bass", "contrabass", "cello bass"))]
    drum_items = [i for i in instruments if any(t in i.lower() for t in ("drum", "percussion", "kick", "timpani"))]
    harm_items = [i for i in instruments if i not in bass_items and i not in drum_items]
    ex_low = " ".join(excluded).lower()
    open_low = {o.lower() for o in opening_instruments}

    if opening_instruments:
        clauses: List[str] = [
            f"Immediate musical entry at 0.0s on beat 1 featuring {', '.join(opening_instruments)} with no silent intro gap."
        ]
    else:
        clauses = ["Immediate musical entry at 0.0s on beat 1 with no silent intro gap."]

    if bass_items:
        bass_in_open = bass_items[0].lower() in open_low
        if bass_in_open:
            clauses.append(
                f"{bass_items[0]} enters immediately at 0.0s on beat 1 (do not delay bass entry) and plays a "
                "prominent, continuous, clearly articulated rhythmic bassline anchoring the 40-120 Hz low end throughout every bar."
            )
        else:
            clauses.append(
                f"{bass_items[0]} plays a prominent, continuous, clearly articulated rhythmic bassline "
                "anchoring the 40-120 Hz low end once introduced."
            )
    if harm_items and bass_items:
        clauses.append(
            f"{', '.join(harm_items)} stay in mid-to-upper harmonic registers with clear low-end headroom for the bass."
        )
    if drum_items and "drum" not in ex_low and "percussion" not in ex_low:
        drum_in_open = drum_items[0].lower() in open_low
        if drum_in_open:
            clauses.append(
                f"{drum_items[0]} enters immediately at 0.0s on the downbeat (no silent drum intro) and maintains a steady rhythmic pocket."
            )
        else:
            clauses.append(f"{drum_items[0]} enters smoothly in later sections as the arrangement builds.")
    return " ".join(clauses)


class MusicPlanner:
    """Interprets user requests into validated structured music plans and provider instructions."""

    def create_plan(
        self,
        prompt: str,
        duration_s: float = 30.0,
        tempo_bpm: Optional[float] = None,
        key: Optional[str] = None,
        user_sections: Optional[List[Dict]] = None,
    ) -> MusicPlan:
        hints, warnings, safety_flags = parse_prompt(prompt)

        resolved_duration = float(duration_s)
        genre = hints.detected_genre or "acoustic"
        mood_res = analyze_mood_and_energy(hints.normalized_prompt, genre=genre)
        warnings.extend(mood_res.warnings)

        tempo_res = select_tempo(
            user_tempo_bpm=tempo_bpm,
            parsed_tempo_bpm=hints.explicit_tempo_bpm,
            genre=genre,
            mood=mood_res.primary_mood,
            energy=mood_res.energy,
        )
        warnings.extend(tempo_res.warnings)

        key_res = select_key(
            user_key=key,
            parsed_key=hints.explicit_key,
            mood=mood_res.primary_mood,
            genre=genre,
        )
        warnings.extend(key_res.warnings)

        instruments, required_instruments, optional_instruments = select_instruments_with_requirements(
            explicit_instruments=hints.explicit_instruments,
            genre=genre,
            mood=mood_res.primary_mood,
            excluded_instruments=hints.excluded_instruments,
        )

        sec_res = plan_and_validate_sections(
            duration_s=resolved_duration,
            tempo_bpm=tempo_res.tempo_bpm,
            mood=mood_res.primary_mood,
            energy=mood_res.energy,
            instruments=instruments,
            has_dynamic_arc=hints.has_dynamic_arc or mood_res.contradictory_detected,
            user_sections=user_sections,
            prompt_text=hints.normalized_prompt,
        )
        warnings.extend(sec_res.warnings)

        section_summary = "; ".join(
            f"{s.start_s:.1f}s-{s.end_s:.1f}s [{s.role}] "
            f"(instruments: {', '.join(s.instruments)}): {s.mood} ({s.energy} energy)"
            for s in sec_res.sections
        )
        opening_instruments = list(sec_res.sections[0].instruments) if sec_res.sections else []
        role_guidance = _build_instrument_role_guidance(
            instruments, hints.excluded_instruments, opening_instruments
        )
        exclusions_clause = (
            f" Avoid / do not include: {', '.join(hints.excluded_instruments)}."
            if hints.excluded_instruments
            else ""
        )
        provider_prompt = (
            f"Original purely instrumental {genre} background music ({mood_res.musical_style}), "
            f"mood: {mood_res.primary_mood}, energy: {mood_res.energy}, "
            f"tempo: {int(round(tempo_res.tempo_bpm))} BPM, key: {key_res.key}, "
            f"instruments: {', '.join(instruments)}. "
            f"{role_guidance} "
            f"Structure: {section_summary}.{exclusions_clause} "
            "No vocals, no singing, no spoken words, clean bar-aligned ending."
        )

        # Deduplicate warnings preserving order
        dedup_warnings = list(dict.fromkeys(w for w in warnings if w))

        return MusicPlan(
            original_prompt=prompt,
            normalized_english_prompt=hints.normalized_prompt,
            detected_language=hints.detected_language,
            mood=mood_res.primary_mood,
            secondary_moods=mood_res.secondary_moods,
            genre=genre,
            energy=mood_res.energy,
            musical_style=mood_res.musical_style,
            tempo_bpm=tempo_res.tempo_bpm,
            tempo_source=tempo_res.source,
            tempo_verified=False,
            key=key_res.key,
            key_source=key_res.source,
            key_verified=key_res.verified,
            duration_s=resolved_duration,
            vocals=False,
            instruments=instruments,
            required_instruments=required_instruments,
            optional_instruments=optional_instruments,
            excluded_instruments=hints.excluded_instruments,
            sections=sec_res.sections,
            provider_prompt=provider_prompt,
            warnings=dedup_warnings,
            safety_flags=safety_flags,
            validation_passed=sec_res.validation_passed,
            validation_errors=sec_res.validation_errors,
        )

    def to_generation_request(
        self,
        plan: MusicPlan,
        sample_rate: int = 48000,
        seed: Optional[int] = 42,
    ) -> MusicGenerationRequest:
        neg_styles = ["vocals", "singing", "lyrics", "choir", "spoken word"]
        for ex in plan.excluded_instruments:
            if ex not in neg_styles:
                neg_styles.append(ex)
        return MusicGenerationRequest(
            prompt=plan.provider_prompt,
            duration_s=plan.duration_s,
            sample_rate=sample_rate,
            seed=seed,
            tempo_bpm=plan.tempo_bpm,
            key=plan.key,
            sections=[
                SectionSpec(
                    start_s=s.start_s,
                    end_s=s.end_s,
                    mood=s.mood,
                    energy=s.energy,
                    instruments=s.instruments,
                )
                for s in plan.sections
            ],
            instruments=plan.instruments,
            negative_styles=neg_styles,
            force_instrumental=True,
        )


__all__ = ["MusicPlan", "MusicPlanner"]
