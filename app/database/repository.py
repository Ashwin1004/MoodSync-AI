"""Database repository handling atomic job creation, idempotency, and progress updates."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import IdempotencyConflictError, JobNotFoundError
from app.database.models import MusicJob, utc_now


def compute_request_hash(
    *,
    prompt: str,
    duration_seconds: float,
    instrumental: bool,
    requested_bpm: Optional[float],
    requested_key: Optional[str],
    callback_url: Optional[str],
) -> str:
    canonical = {
        "prompt": prompt.strip(),
        "duration_seconds": round(float(duration_seconds), 4),
        "instrumental": bool(instrumental),
        "requested_bpm": round(float(requested_bpm), 3) if requested_bpm is not None else None,
        "requested_key": requested_key.strip() if requested_key else None,
        "callback_url": callback_url.strip() if callback_url else None,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class JobRepository:
    """Thread- and concurrency-safe persistence operations for `MusicJob` records."""

    def __init__(self, session_factory: sessionmaker[Session]):
        self.session_factory = session_factory

    def create_or_get_idempotent(
        self,
        *,
        idempotency_key: Optional[str],
        prompt: str,
        duration_seconds: float,
        instrumental: bool,
        requested_bpm: Optional[float],
        requested_key: Optional[str],
        callback_url: Optional[str],
        correlation_id: str,
    ) -> Tuple[MusicJob, bool]:
        """Create a job atomically, returning `(job, True)` or `(existing_job, False)` on idempotent replay.

        Raises `IdempotencyConflictError` (HTTP 409) if the same `Idempotency-Key` is reused
        with a different request payload.
        """
        norm_key = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else None
        req_hash = compute_request_hash(
            prompt=prompt,
            duration_seconds=duration_seconds,
            instrumental=instrumental,
            requested_bpm=requested_bpm,
            requested_key=requested_key,
            callback_url=callback_url,
        )

        session = self.session_factory()
        try:
            if norm_key is not None:
                existing = session.execute(
                    select(MusicJob).where(MusicJob.idempotency_key == norm_key)
                ).scalar_one_or_none()
                if existing is not None:
                    if existing.request_hash != req_hash:
                        raise IdempotencyConflictError(
                            "Idempotency-Key was already used with a different request payload.",
                            details={"idempotency_key": norm_key, "existing_job_id": existing.job_id},
                        )
                    return existing, False

            job = MusicJob(
                job_id=str(uuid.uuid4()),
                idempotency_key=norm_key,
                request_hash=req_hash,
                prompt=prompt,
                requested_duration_s=float(duration_seconds),
                instrumental=bool(instrumental),
                requested_bpm=requested_bpm,
                requested_key=requested_key,
                callback_url=callback_url,
                correlation_id=correlation_id,
                status="queued",
                processing_status="queued",
                validation_status="pending",
                validation_passed=None,
                progress=0,
                callback_status="pending" if callback_url else "not_configured",
            )
            session.add(job)
            session.commit()
            session.refresh(job)
            return job, True
        except IntegrityError:
            session.rollback()
            if norm_key is None:
                raise
            existing = session.execute(
                select(MusicJob).where(MusicJob.idempotency_key == norm_key)
            ).scalar_one_or_none()
            if existing is None:
                raise
            if existing.request_hash != req_hash:
                raise IdempotencyConflictError(
                    "Idempotency-Key was already used with a different request payload.",
                    details={"idempotency_key": norm_key, "existing_job_id": existing.job_id},
                )
            return existing, False
        finally:
            session.close()

    def get_job(self, job_id: str) -> MusicJob:
        with self.session_factory() as session:
            job = session.get(MusicJob, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' was not found.", details={"job_id": job_id})
            return job

    def update_status(
        self,
        job_id: str,
        *,
        status: Optional[str] = None,
        processing_status: Optional[str] = None,
        validation_status: Optional[str] = None,
        validation_passed: Optional[bool] = None,
        technical_validation_passed: Optional[bool] = None,
        stem_separation_passed: Optional[bool] = None,
        source_presence_passed: Optional[bool] = None,
        prompt_fidelity_passed: Optional[bool] = None,
        vocal_compliance_passed: Optional[bool] = None,
        requested_instruments_json: Optional[List[str]] = None,
        detected_instruments_json: Optional[List[str]] = None,
        missing_required_instruments_json: Optional[List[str]] = None,
        instrument_presence_checks_json: Optional[List[Dict[str, Any]]] = None,
        validation_errors_json: Optional[List[str]] = None,
        validation_checks_json: Optional[Dict[str, bool]] = None,
        warnings_json: Optional[List[str]] = None,
        clear_validation: bool = False,
        progress: Optional[int] = None,
        music_plan_json: Optional[Dict[str, Any]] = None,
        output_objects_json: Optional[Dict[str, Any]] = None,
        error_json: Optional[Dict[str, Any]] = None,
        clear_error: bool = False,
        worker_attempts: Optional[int] = None,
        mark_completed: bool = False,
    ) -> MusicJob:
        with self.session_factory() as session:
            job = session.get(MusicJob, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' was not found.", details={"job_id": job_id})
            if status is not None:
                job.status = status
            if processing_status is not None:
                job.processing_status = processing_status
            if clear_validation:
                job.validation_status = validation_status or "pending"
                job.validation_passed = None
                job.technical_validation_passed = None
                job.stem_separation_passed = None
                job.source_presence_passed = None
                job.prompt_fidelity_passed = None
                job.vocal_compliance_passed = None
                job.requested_instruments_json = None
                job.detected_instruments_json = None
                job.missing_required_instruments_json = None
                job.instrument_presence_checks_json = None
                job.validation_errors_json = None
                job.validation_checks_json = None
                job.warnings_json = None
            else:
                if validation_status is not None:
                    job.validation_status = validation_status
                if validation_passed is not None:
                    job.validation_passed = validation_passed
                if technical_validation_passed is not None:
                    job.technical_validation_passed = technical_validation_passed
                if stem_separation_passed is not None:
                    job.stem_separation_passed = stem_separation_passed
                if source_presence_passed is not None:
                    job.source_presence_passed = source_presence_passed
                if prompt_fidelity_passed is not None:
                    job.prompt_fidelity_passed = prompt_fidelity_passed
                if vocal_compliance_passed is not None:
                    job.vocal_compliance_passed = vocal_compliance_passed
                if requested_instruments_json is not None:
                    job.requested_instruments_json = requested_instruments_json
                if detected_instruments_json is not None:
                    job.detected_instruments_json = detected_instruments_json
                if missing_required_instruments_json is not None:
                    job.missing_required_instruments_json = missing_required_instruments_json
                if instrument_presence_checks_json is not None:
                    job.instrument_presence_checks_json = instrument_presence_checks_json
                if validation_errors_json is not None:
                    job.validation_errors_json = validation_errors_json
                if validation_checks_json is not None:
                    job.validation_checks_json = validation_checks_json
                if warnings_json is not None:
                    job.warnings_json = warnings_json
            if progress is not None:
                job.progress = max(0, min(100, int(progress)))
            if music_plan_json is not None:
                job.music_plan_json = music_plan_json
            if output_objects_json is not None:
                job.output_objects_json = output_objects_json
            if clear_error:
                job.error_json = None
            elif error_json is not None:
                job.error_json = error_json
            if worker_attempts is not None:
                job.worker_attempts = worker_attempts
            now = utc_now()
            job.updated_at = now
            if mark_completed:
                job.completed_at = now
            session.commit()
            session.refresh(job)
            return job

    def update_callback_delivery(
        self,
        job_id: str,
        *,
        callback_status: str,
        callback_attempts: int,
        callback_last_error: Optional[str] = None,
    ) -> MusicJob:
        with self.session_factory() as session:
            job = session.get(MusicJob, job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' was not found.", details={"job_id": job_id})
            job.callback_status = callback_status
            job.callback_attempts = callback_attempts
            job.callback_last_error = callback_last_error
            job.updated_at = utc_now()
            session.commit()
            session.refresh(job)
            return job
