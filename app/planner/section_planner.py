"""Beat-aligned musical section planner and timestamp validator."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from app.planner.schemas import SectionPlan


@dataclass
class SectionPlanResult:
    sections: List[SectionPlan]
    validation_passed: bool
    validation_errors: List[str]
    warnings: List[str]


def _snap_to_beat(t: float, tempo_bpm: float, duration_s: float) -> float:
    beat_period = 60.0 / max(40.0, tempo_bpm)
    snapped = round(t / beat_period) * beat_period
    snapped = max(0.0, min(duration_s - 0.5, snapped))
    return round(snapped, 3)


def _detect_opening_intent(prompt_text: str, mood: str, instruments: List[str]) -> tuple[bool, List[str]]:
    """Determine whether intro opens gradually with a spotlight instrument or immediately as a full groove."""
    lower = (prompt_text or "").lower()
    explicit_immediate = bool(
        re.search(
            r"\b(?:immediate|immediately|right\s+away|from\s+(?:beat\s+1|the\s+downbeat|0\.0s|bar\s+1|the\s+start|the\s+beginning))\b",
            lower,
        )
    )
    gradual_cue = bool(
        re.search(
            r"\b(?:begin|start|open)(?:\s+[a-z,'-]+){0,6}\s+(?:solo|intimate|delicate|sparse|quiet|gentle)\b"
            r"|\b(?:gradually|slowly)\s+(?:introduce|add|bring\s+in|enter|build)\b"
            r"|\bfollowed\s+by\b",
            lower,
        )
    )
    gradual_intro = (not explicit_immediate) and (gradual_cue or mood in ("calm", "meditative", "relaxing"))

    # Inspect the opening sentence ("Begin with ..." / "Start with ...") to honor requested opening instruments
    intro_clause = ""
    m_open = re.search(r"\b(?:begin|start|open)\s+with\b([^.!?]{2,120})", lower)
    if m_open:
        intro_clause = m_open.group(1)

    clause_hits: List[str] = []
    if intro_clause:
        for inst in instruments:
            if inst.lower() in intro_clause and inst not in clause_hits:
                clause_hits.append(inst)

    if gradual_intro and clause_hits:
        return True, clause_hits
    if gradual_intro:
        return True, list(instruments[:1]) if len(instruments) > 2 else list(instruments[:2])

    bass_anchors = [i for i in instruments if any(b in i.lower() for b in ("bass", "contrabass"))]
    drum_anchors = [i for i in instruments if any(d in i.lower() for d in ("drum", "percussion"))]
    sec_inst = list(clause_hits or instruments[:2])
    for anchor in [*bass_anchors[:1], *drum_anchors[:1]]:
        if anchor not in sec_inst:
            sec_inst.append(anchor)
    return False, sec_inst


def plan_and_validate_sections(
    duration_s: float,
    tempo_bpm: float,
    mood: str,
    energy: str,
    instruments: List[str],
    has_dynamic_arc: bool = False,
    user_sections: Optional[List[Dict]] = None,
    prompt_text: str = "",
) -> SectionPlanResult:
    warnings: List[str] = []
    errors: List[str] = []

    if duration_s < 3.0 or duration_s > 600.0:
        errors.append(f"Track duration {duration_s}s is outside supported bounds [3s, 600s].")
        return SectionPlanResult(sections=[], validation_passed=False, validation_errors=errors, warnings=warnings)

    if user_sections:
        return _validate_user_sections(user_sections, duration_s, tempo_bpm, energy, instruments)

    gradual_intro, opening_instruments = _detect_opening_intent(prompt_text, mood, instruments)
    dramatic_or_somber = mood in ("emotional", "heartbreaking", "melancholic", "sorrowful", "romantic", "dramatic", "dark", "suspenseful")

    if "_to_" in mood:
        start_mood, end_mood = mood.split("_to_", 1)
        intro_mood = f"{start_mood} focused opening"
        build_mood = f"gradual transition from {start_mood} to {end_mood}"
        main_mood = f"dynamic {end_mood} main theme"
        peak_mood = f"intense {end_mood} peak"
        outro_mood = f"controlled resolving {start_mood} outro"
    elif gradual_intro:
        intro_mood = f"intimate {mood} opening" if dramatic_or_somber else f"calm {mood} introduction"
        build_mood = f"gradual {mood} build-up"
        main_mood = f"expressive {mood} main theme"
        peak_mood = f"powerful {mood} climax" if dramatic_or_somber else f"lifted {mood} climax"
        outro_mood = f"gentle resolving {mood} outro"
    else:
        intro_mood = f"{mood} immediate groove opening"
        build_mood = f"gradual {mood} build-up"
        main_mood = f"expressive {mood} main theme"
        peak_mood = (
            f"powerful {mood} peak"
            if dramatic_or_somber
            else (f"exciting {mood} peak" if has_dynamic_arc else f"lifted {mood} climax")
        )
        outro_mood = f"gentle resolving {mood} outro"

    intro_energy = "low" if gradual_intro and energy == "low" else ("low_to_medium" if gradual_intro else ("medium_to_high" if energy == "high" else "medium"))
    intro_transition = "gradual_swell" if gradual_intro else "immediate_entry"
    smooth_flow = dramatic_or_somber or gradual_intro or not any(
        any(d in i.lower() for d in ("drum", "percussion")) for i in instruments
    )
    build_transition = "smooth_crescendo" if smooth_flow else "rhythmic_lift"
    peak_transition = "emotional_swell" if smooth_flow else "drop_impact"

    # Auto-plan sections distributed across the requested duration
    if duration_s < 10.0:
        templates = [
            ("introduction", 0.0, intro_mood, intro_energy, intro_transition),
            ("main_section", 0.35, main_mood, energy, "smooth_crossfade"),
            ("outro", 0.72, outro_mood, "low", "melodic_resolve"),
        ]
    elif duration_s < 25.0:
        templates = [
            ("introduction", 0.0, intro_mood, intro_energy, intro_transition),
            ("build_up", 0.28, build_mood, "medium", build_transition),
            ("main_section", 0.55, main_mood, "medium_to_high" if has_dynamic_arc else energy, "smooth_crossfade"),
            ("outro", 0.82, outro_mood, "low", "melodic_resolve"),
        ]
    else:
        templates = [
            ("introduction", 0.0, intro_mood, intro_energy, intro_transition),
            ("build_up", 0.20, build_mood, "medium", build_transition),
            ("main_section", 0.45, main_mood, "medium_to_high", "smooth_crossfade"),
            ("peak", 0.72, peak_mood, "high" if has_dynamic_arc or "high" in energy else "medium_to_high", peak_transition),
            ("outro", 0.88, outro_mood, "low", "melodic_resolve"),
        ]

    # Compute beat-aligned start times ensuring >= 1.5s gap between adjacent sections
    min_gap = 1.5 if duration_s >= 8.0 else 1.0
    raw_starts = [0.0]
    for _, frac, _, _, _ in templates[1:]:
        candidate = _snap_to_beat(frac * duration_s, tempo_bpm, duration_s)
        if candidate - raw_starts[-1] < min_gap:
            candidate = round(raw_starts[-1] + min_gap, 3)
        if candidate < duration_s - 1.0:
            raw_starts.append(candidate)

    sections: List[SectionPlan] = []
    for idx, start in enumerate(raw_starts):
        role, _, sec_mood, sec_energy, trans = templates[idx]
        end = raw_starts[idx + 1] if idx + 1 < len(raw_starts) else round(duration_s, 3)
        if role == "introduction":
            sec_inst = list(opening_instruments)
        elif role == "build_up" and gradual_intro and len(instruments) > 2:
            # Gradually bring in melodic mid instruments before full rhythmic peak
            later_drum = {i for i in instruments if any(d in i.lower() for d in ("drum", "percussion"))}
            sec_inst = [i for i in instruments if i not in later_drum] or list(instruments)
        elif role == "outro":
            sec_inst = [i for i in instruments if "drum" not in i.lower() and "percussion" not in i.lower()][:2] or instruments[:2]
        else:
            sec_inst = list(instruments)

        sections.append(
            SectionPlan(
                role=role,
                start_s=round(start, 3),
                end_s=round(end, 3),
                duration_s=round(end - start, 3),
                mood=sec_mood,
                energy=sec_energy,
                instruments=sec_inst,
                transition=trans,
                beat_aligned=True,
            )
        )

    return SectionPlanResult(
        sections=sections,
        validation_passed=True,
        validation_errors=errors,
        warnings=warnings,
    )


def _validate_user_sections(
    user_sections: List[Dict],
    duration_s: float,
    tempo_bpm: float,
    default_energy: str,
    instruments: List[str],
) -> SectionPlanResult:
    warnings: List[str] = []
    errors: List[str] = []
    cleaned: List[Dict] = []

    for idx, raw in enumerate(sorted(user_sections, key=lambda x: float(x.get("start_s", 0.0)))):
        start = float(raw.get("start_s", 0.0))
        mood = str(raw.get("mood", "balanced")).strip() or "balanced"
        if start < 0.0:
            warnings.append(f"Section {idx} had negative start_s={start}; clamped to 0.0s.")
            start = 0.0
        if start >= duration_s:
            warnings.append(
                f"Section '{mood}' started at {start}s >= track duration {duration_s}s; ignored."
            )
            continue
        if cleaned and start - cleaned[-1]["start_s"] < 1.5:
            warnings.append(
                f"Section '{mood}' at {start}s is <1.5s after previous section ({cleaned[-1]['start_s']}s); "
                "merged/adjusted to maintain musical phrasing."
            )
            continue
        cleaned.append({"start_s": _snap_to_beat(start, tempo_bpm, duration_s) if start > 0 else 0.0, "mood": mood})

    if not cleaned:
        errors.append("No valid user sections remained within track duration.")
        return SectionPlanResult(sections=[], validation_passed=False, validation_errors=errors, warnings=warnings)

    if cleaned[0]["start_s"] > 0.0:
        cleaned[0]["start_s"] = 0.0
        warnings.append("Adjusted first section start_s to 0.0s.")

    roles = ["introduction", "build_up", "main_section", "peak", "outro"]
    built: List[SectionPlan] = []
    for idx, item in enumerate(cleaned):
        end = cleaned[idx + 1]["start_s"] if idx + 1 < len(cleaned) else round(duration_s, 3)
        role = roles[min(idx, len(roles) - 1)]
        built.append(
            SectionPlan(
                role=role,
                start_s=round(item["start_s"], 3),
                end_s=round(end, 3),
                duration_s=round(end - item["start_s"], 3),
                mood=item["mood"],
                energy=default_energy,
                instruments=list(instruments),
                transition="smooth_crossfade",
                beat_aligned=True,
            )
        )
    return SectionPlanResult(sections=built, validation_passed=True, validation_errors=errors, warnings=warnings)
