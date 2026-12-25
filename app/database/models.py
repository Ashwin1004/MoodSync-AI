"""SQLAlchemy models for persistent music job tracking and idempotency."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import JSON, Boolean, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class MusicJob(Base):
    __tablename__ = "music_jobs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    requested_duration_s: Mapped[float] = mapped_column(Float, nullable=False)
    instrumental: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requested_bpm: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    requested_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    callback_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)

    music_plan_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    processing_status: Mapped[str] = mapped_column(String(24), nullable=False, default="queued")
    validation_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    validation_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    technical_validation_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    stem_separation_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    source_presence_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    prompt_fidelity_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    vocal_compliance_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    requested_instruments_json: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    detected_instruments_json: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    missing_required_instruments_json: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    instrument_presence_checks_json: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON, nullable=True)
    validation_errors_json: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    validation_checks_json: Mapped[Optional[Dict[str, bool]]] = mapped_column(JSON, nullable=True)
    warnings_json: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Stores S3 bucket and object keys only (never local filesystem paths)
    output_objects_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    error_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    callback_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    callback_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    callback_last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    worker_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_music_jobs_status", "status"),
        Index("ix_music_jobs_created_at", "created_at"),
    )
