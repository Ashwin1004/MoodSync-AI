"""Pydantic schemas for structured music planning and section validation."""

from __future__ import annotations

from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class SectionPlan(BaseModel):
    role: str = Field(..., description="One of: introduction, build_up, main_section, peak, outro")
    start_s: float = Field(..., ge=0.0)
    end_s: float = Field(..., gt=0.0)
    duration_s: float = Field(..., gt=0.0)
    mood: str
    energy: str
    instruments: List[str] = Field(default_factory=list)
    transition: str = "smooth_crossfade"
    beat_aligned: bool = True


class ParsedPromptHints(BaseModel):
    raw_prompt: str
    normalized_prompt: str
    detected_language: str = "en"
    explicit_tempo_bpm: Optional[float] = None
    explicit_key: Optional[str] = None
    explicit_duration_s: Optional[float] = None
    explicit_instruments: List[str] = Field(default_factory=list)
    excluded_instruments: List[str] = Field(default_factory=list)
    detected_genre: Optional[str] = None
    detected_style: Optional[str] = None
    requests_vocals: bool = False
    has_dynamic_arc: bool = False


class MusicPlan(BaseModel):
    original_prompt: str
    normalized_english_prompt: str
    detected_language: str
    mood: str
    secondary_moods: List[str] = Field(default_factory=list)
    genre: str
    energy: str
    musical_style: str
    tempo_bpm: float
    tempo_source: str = Field(..., description="'user' or 'planner_inferred'")
    tempo_verified: bool = False
    key: str
    key_source: str = Field(..., description="'user' or 'planner_inferred'")
    key_verified: bool = False
    duration_s: float
    vocals: bool = False
    instruments: List[str]
    required_instruments: List[str] = Field(default_factory=list)
    optional_instruments: List[str] = Field(default_factory=list)
    excluded_instruments: List[str] = Field(default_factory=list)
    sections: List[SectionPlan]
    provider_prompt: str
    warnings: List[str] = Field(default_factory=list)
    safety_flags: Dict[str, bool] = Field(default_factory=dict)
    validation_passed: bool = True
    validation_errors: List[str] = Field(default_factory=list)

    def to_compact_json_dict(self) -> dict:
        return {
            "mood": self.mood,
            "genre": self.genre,
            "energy": self.energy,
            "musical_style": self.musical_style,
            "tempo_bpm": self.tempo_bpm,
            "tempo_source": self.tempo_source,
            "key": self.key,
            "key_source": self.key_source,
            "key_verified": self.key_verified,
            "duration_s": self.duration_s,
            "instruments": self.instruments,
            "vocals": self.vocals,
            "sections": [
                {
                    "role": s.role,
                    "start_s": s.start_s,
                    "end_s": s.end_s,
                    "mood": s.mood,
                    "energy": s.energy,
                }
                for s in self.sections
            ],
        }
