"""Versioned FastAPI routes for job submission, polling, local file downloads, health, and readiness."""

from __future__ import annotations

import hmac
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request, Response, status
from fastapi.responses import FileResponse

from app.api.schemas import (
    CreateMusicJobRequest,
    CreateMusicJobResponse,
    ErrorDetail,
    ErrorResponse,
    HealthResponse,
    JobResultUrls,
    JobStatusResponse,
    ReadyResponse,
)
from app.config import AppConfig, UnauthorizedError
from app.middleware.correlation import get_correlation_id
from app.services.job_service import JobService

router = APIRouter()


def get_job_service(request: Request) -> JobService:
    return request.app.state.job_service


def get_config(request: Request) -> AppConfig:
    return request.app.state.config


def verify_api_auth(
    request: Request,
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    cfg: AppConfig = request.app.state.config
    expected = cfg.api_auth_token
    if not expected:
        return
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif x_api_key:
        token = x_api_key.strip()
    if not token or not hmac.compare_digest(token, expected):
        raise UnauthorizedError("Missing or invalid API authentication credentials.")


@router.get(
    "/health",
    response_model=HealthResponse,
    tags=["System"],
    summary="Liveness check",
)
def health(cfg: AppConfig = Depends(get_config)) -> HealthResponse:
    return HealthResponse(status="ok", service="moodsync-ai", version=cfg.api_version)


@router.get(
    "/ready",
    response_model=ReadyResponse,
    responses={503: {"model": ReadyResponse}},
    tags=["System"],
    summary="Readiness check for SQLite database and local artifact storage",
)
def ready(response: Response, service: JobService = Depends(get_job_service)) -> ReadyResponse:
    result = service.check_readiness()
    if not result["ready"]:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(ready=result["ready"], checks=result["checks"])


@router.post(
    "/api/v1/music/jobs",
    response_model=CreateMusicJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        401: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
    dependencies=[Depends(verify_api_auth)],
    tags=["Music Jobs"],
    summary="Submit an asynchronous background music generation job",
)
def create_music_job(
    body: CreateMusicJobRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    service: JobService = Depends(get_job_service),
) -> CreateMusicJobResponse:
    correlation_id = getattr(request.state, "correlation_id", None) or get_correlation_id() or ""
    callback_str = str(body.callback_url) if body.callback_url is not None else None
    job, _ = service.create_job(
        prompt=body.prompt,
        duration_seconds=body.duration_seconds,
        instrumental=body.instrumental,
        requested_bpm=body.requested_bpm,
        requested_key=body.requested_key,
        callback_url=callback_str,
        idempotency_key=idempotency_key,
        correlation_id=correlation_id,
        background_tasks=background_tasks,
    )
    return CreateMusicJobResponse(
        job_id=job.job_id,
        status=job.status,  # type: ignore[arg-type]
        created_at=job.created_at,
        status_url=f"/api/v1/jobs/{job.job_id}",
    )


@router.get(
    "/api/v1/jobs/{job_id}",
    response_model=JobStatusResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
    },
    dependencies=[Depends(verify_api_auth)],
    tags=["Music Jobs"],
    summary="Retrieve job progress, status, errors, and local download URLs",
)
def get_music_job(
    job_id: str,
    request: Request,
    service: JobService = Depends(get_job_service),
) -> JobStatusResponse:
    base_url = str(request.base_url).rstrip("/")
    job, result_urls = service.get_job_with_urls(job_id, base_url=base_url)
    error_obj = ErrorDetail(**job.error_json) if job.error_json else None
    urls_obj = JobResultUrls(**result_urls) if result_urls else None
    proc_status = job.processing_status
    if job.status in ("completed", "validation_failed") and proc_status == "queued":
        proc_status = "completed"
    elif job.status == "failed" and proc_status == "queued":
        proc_status = "failed"

    val_status = job.validation_status
    if job.status == "completed" and val_status == "pending":
        val_status = "passed"
    elif job.status == "validation_failed" and val_status == "pending":
        val_status = "failed"
    elif job.status == "failed" and val_status == "pending":
        val_status = "not_run"

    val_passed = job.validation_passed
    if val_passed is None:
        if job.status == "completed":
            val_passed = True
        elif job.status == "validation_failed":
            val_passed = False

    checks_map = job.validation_checks_json or {}
    tech_passed = job.technical_validation_passed
    if tech_passed is None and val_passed is not None:
        tech_passed = val_passed if not checks_map else all(checks_map.values())
    stem_sep_passed = job.stem_separation_passed
    if stem_sep_passed is None and checks_map:
        stem_sep_passed = bool(checks_map.get("no_stem_separation_failure", True) and checks_map.get("at_least_three_stems", True))
    vocal_comp_passed = job.vocal_compliance_passed
    if vocal_comp_passed is None and checks_map:
        vocal_comp_passed = bool(checks_map.get("no_unintended_vocals_detected", True))
    pf_passed = job.prompt_fidelity_passed
    if pf_passed is None and job.status == "completed":
        pf_passed = True

    retry_url = f"/api/v1/jobs/{job.job_id}/retry" if job.status in ("failed", "validation_failed") else None
    return JobStatusResponse(
        job_id=job.job_id,
        status=job.status,  # type: ignore[arg-type]
        processing_status=proc_status,  # type: ignore[arg-type]
        validation_status=val_status,  # type: ignore[arg-type]
        validation_passed=val_passed,
        technical_validation_passed=tech_passed,
        stem_separation_passed=stem_sep_passed,
        source_presence_passed=job.source_presence_passed,
        prompt_fidelity_passed=pf_passed,
        vocal_compliance_passed=vocal_comp_passed,
        requested_instruments=list(job.requested_instruments_json or []),
        detected_instruments=list(job.detected_instruments_json or []),
        missing_required_instruments=list(job.missing_required_instruments_json or []),
        instrument_presence_checks=list(job.instrument_presence_checks_json or []),
        validation_errors=list(job.validation_errors_json or []),
        validation_checks=job.validation_checks_json,
        warnings=list(job.warnings_json or []),
        progress=job.progress,
        created_at=job.created_at,
        updated_at=job.updated_at,
        error=error_obj,
        result_urls=urls_obj,
        retry_url=retry_url,
    )


@router.post(
    "/api/v1/jobs/{job_id}/retry",
    response_model=CreateMusicJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
    dependencies=[Depends(verify_api_auth)],
    tags=["Music Jobs"],
    summary="Retry or regenerate a failed or validation-failed music job",
)
def retry_music_job(
    job_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    service: JobService = Depends(get_job_service),
) -> CreateMusicJobResponse:
    correlation_id = getattr(request.state, "correlation_id", None) or get_correlation_id() or ""
    job = service.retry_job(
        job_id,
        correlation_id=correlation_id,
        background_tasks=background_tasks,
    )
    return CreateMusicJobResponse(
        job_id=job.job_id,
        status=job.status,  # type: ignore[arg-type]
        created_at=job.created_at,
        status_url=f"/api/v1/jobs/{job.job_id}",
    )


@router.get(
    "/api/v1/jobs/{job_id}/files/{artifact_name}",
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
    dependencies=[Depends(verify_api_auth)],
    tags=["Music Jobs"],
    summary="Download a generated mix, stem WAV, or manifest JSON file",
)
def download_job_artifact(
    job_id: str,
    artifact_name: str,
    service: JobService = Depends(get_job_service),
) -> FileResponse:
    file_path, media_type, download_name = service.get_download_file(job_id, artifact_name)
    return FileResponse(path=str(file_path), media_type=media_type, filename=download_name)
