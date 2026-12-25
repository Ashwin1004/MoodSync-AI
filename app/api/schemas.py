"""Pydantic v2 request and response schemas for the MoodSync AI HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import AnyHttpUrl, BaseModel, Field, field_validator


class ErrorDetail(BaseModel):
    code: str = Field(..., description="UPPER_SNAKE_CASE machine-readable error code")
    message: str
    retryable: bool = False
    details: Optional[Any] = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class CreateMusicJobRequest(BaseModel):
    prompt: str = Field(..., min_length=2, max_length=2000, description="Natural-language music description")
    duration_seconds: float = Field(..., ge=3.0, le=600.0, description="Requested track duration in seconds (3-600)")
    instrumental: bool = Field(default=True, description="MoodSync AI generates purely instrumental music")
    requested_bpm: Optional[float] = Field(default=None, ge=40.0, le=210.0, description="Optional target tempo in BPM")
    requested_key: Optional[str] = Field(default=None, min_length=1, max_length=32, description="Optional target key (e.g. 'C major')")
    callback_url: Optional[AnyHttpUrl] = Field(default=None, description="Optional webhook URL for completion/failure notifications")

    @field_validator("prompt")
    @classmethod
    def _strip_prompt(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("prompt must contain at least 2 non-whitespace characters")
        return cleaned


class CreateMusicJobResponse(BaseModel):
    job_id: str
    status: Literal["queued", "processing", "completed", "validation_failed", "failed"]
    created_at: datetime
    status_url: str


class JobResultUrls(BaseModel):
    mix_wav: Optional[str] = None
    mix_mp3: Optional[str] = None
    drums: Optional[str] = None
    bass: Optional[str] = None
    guitar: Optional[str] = None
    piano: Optional[str] = None
    harmony: Optional[str] = None
    vocals_residual: Optional[str] = None
    manifest: Optional[str] = None


class JobStatusResponse(BaseModel):
    job_id: str
    status: Literal["queued", "processing", "completed", "validation_failed", "failed"]
    processing_status: Literal["queued", "processing", "completed", "failed"] = "queued"
    validation_status: Literal["pending", "passed", "failed", "not_run"] = "pending"
    validation_passed: Optional[bool] = None
    technical_validation_passed: Optional[bool] = None
    stem_separation_passed: Optional[bool] = None
    source_presence_passed: Optional[bool] = None
    prompt_fidelity_passed: Optional[bool] = None
    vocal_compliance_passed: Optional[bool] = None
    requested_instruments: List[str] = Field(default_factory=list)
    detected_instruments: List[str] = Field(default_factory=list)
    missing_required_instruments: List[str] = Field(default_factory=list)
    instrument_presence_checks: List[Dict[str, Any]] = Field(default_factory=list)
    validation_errors: List[str] = Field(default_factory=list)
    validation_checks: Optional[Dict[str, bool]] = None
    warnings: List[str] = Field(default_factory=list)
    progress: int = Field(..., ge=0, le=100)
    created_at: datetime
    updated_at: datetime
    error: Optional[ErrorDetail] = None
    result_urls: Optional[JobResultUrls] = None
    retry_url: Optional[str] = None


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str


class ReadyResponse(BaseModel):
    ready: bool
    checks: Dict[str, bool]
