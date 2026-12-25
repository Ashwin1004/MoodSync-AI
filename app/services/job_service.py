"""Job orchestration services for standalone local API execution and background processing."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from fastapi import BackgroundTasks

from app.config import AppConfig, MoodSyncError, ValidationError, get_logger
from app.database.models import MusicJob
from app.database.repository import JobRepository
from app.database.session import check_db_health
from app.main import MoodSyncPipeline
from app.middleware.correlation import reset_correlation_context, set_correlation_id, set_job_id
from app.planner import MusicPlanner
from app.providers.base import MusicProvider, SeparationProvider
from app.storage.local_storage import StorageInterface
from app.webhooks.dispatcher import WebhookDispatcher

logger = get_logger(__name__)


class JobService:
    """Handles synchronous API operations: idempotent job creation, status, downloads, and readiness."""

    def __init__(
        self,
        *,
        config: AppConfig,
        repository: JobRepository,
        storage: StorageInterface,
        enqueue_fn: Optional[Callable[[str, str], Any]] = None,
    ):
        self.config = config
        self.repository = repository
        self.storage = storage
        self._enqueue_fn = enqueue_fn

    def create_job(
        self,
        *,
        prompt: str,
        duration_seconds: float,
        instrumental: bool = True,
        requested_bpm: Optional[float] = None,
        requested_key: Optional[str] = None,
        callback_url: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        correlation_id: str,
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> Tuple[MusicJob, bool]:
        job, created = self.repository.create_or_get_idempotent(
            idempotency_key=idempotency_key,
            prompt=prompt,
            duration_seconds=duration_seconds,
            instrumental=instrumental,
            requested_bpm=requested_bpm,
            requested_key=requested_key,
            callback_url=callback_url,
            correlation_id=correlation_id,
        )

        if created:
            if self._enqueue_fn is None:
                raise MoodSyncError(
                    "Background job executor is not configured.",
                    code="EXECUTOR_UNAVAILABLE",
                    retryable=True,
                    http_status=503,
                )
            try:
                if background_tasks is not None:
                    background_tasks.add_task(self._enqueue_fn, job.job_id, correlation_id)
                else:
                    self._enqueue_fn(job.job_id, correlation_id)
                logger.info(
                    "Job scheduled for local background execution",
                    extra={"job_id": job.job_id, "correlation_id": correlation_id, "step": "enqueue"},
                )
            except Exception as exc:
                self.repository.update_status(
                    job.job_id,
                    status="failed",
                    error_json={
                        "code": "QUEUE_ENQUEUE_FAILED",
                        "message": f"Failed to schedule background job: {exc}",
                        "retryable": True,
                        "details": None,
                    },
                )
                raise MoodSyncError(
                    f"Failed to schedule background job: {exc}",
                    code="EXECUTOR_UNAVAILABLE",
                    retryable=True,
                    http_status=503,
                ) from exc
        else:
            logger.info(
                "Idempotent replay returned existing job",
                extra={"job_id": job.job_id, "correlation_id": correlation_id, "step": "idempotent_replay"},
            )

        return job, created

    def get_job_with_urls(self, job_id: str, *, base_url: str = "") -> tuple[MusicJob, Optional[Dict[str, str]]]:
        job = self.repository.get_job(job_id)
        result_urls: Optional[Dict[str, str]] = None
        if job.status in ("completed", "validation_failed") and job.output_objects_json:
            object_keys = job.output_objects_json.get("objects") or {}
            if object_keys:
                resolved_base = base_url or self.config.api_base_url
                result_urls = self.storage.generate_download_urls(
                    job.job_id,
                    object_keys,
                    base_url=resolved_base,
                )
        return job, result_urls

    def get_download_file(self, job_id: str, artifact_name: str) -> tuple[Path, str, str]:
        job = self.repository.get_job(job_id)
        if job.status not in ("completed", "validation_failed") or not job.output_objects_json:
            raise ValidationError(
                f"Artifacts for job '{job_id}' are not ready (status={job.status}).",
                code="ARTIFACTS_NOT_READY",
                http_status=409,
            )
        object_keys = job.output_objects_json.get("objects") or {}
        return self.storage.resolve_download_file(job_id, artifact_name, object_keys)

    def retry_job(
        self,
        job_id: str,
        *,
        correlation_id: str,
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> MusicJob:
        job = self.repository.get_job(job_id)
        if job.status in ("queued", "processing"):
            raise ValidationError(
                f"Job '{job_id}' cannot be retried while status={job.status}.",
                code="JOB_ALREADY_ACTIVE",
                http_status=409,
            )
        if self._enqueue_fn is None:
            raise MoodSyncError(
                "Background job executor is not configured.",
                code="EXECUTOR_UNAVAILABLE",
                retryable=True,
                http_status=503,
            )
        updated = self.repository.update_status(
            job_id,
            status="queued",
            processing_status="queued",
            clear_validation=True,
            clear_error=True,
            progress=0,
        )
        if background_tasks is not None:
            background_tasks.add_task(self._enqueue_fn, job_id, correlation_id)
        else:
            self._enqueue_fn(job_id, correlation_id)
        logger.info(
            "Job queued for regeneration/retry",
            extra={"job_id": job_id, "correlation_id": correlation_id, "step": "retry"},
        )
        return updated

    def check_readiness(self) -> Dict[str, Any]:
        checks = {"database": False, "storage": False}
        try:
            engine = self.repository.session_factory.kw.get("bind")
            if engine is not None:
                checks["database"] = check_db_health(engine)
        except Exception as exc:
            logger.warning(f"Database readiness check failed: {exc}", extra={"step": "ready_check"})

        checks["storage"] = self.storage.health_check()
        return {"ready": all(checks.values()), "checks": checks}


class JobExecutionService:
    """Executes queued jobs via the existing Phase 1 + Phase 2 engine, saves locally, and dispatches webhooks."""

    def __init__(
        self,
        *,
        config: AppConfig,
        repository: JobRepository,
        storage: StorageInterface,
        webhook_dispatcher: Optional[WebhookDispatcher] = None,
        music_provider: Optional[MusicProvider] = None,
        separation_provider: Optional[SeparationProvider] = None,
    ):
        self.config = config
        self.repository = repository
        self.storage = storage
        self.webhook_dispatcher = webhook_dispatcher or WebhookDispatcher(config)
        self.music_provider = music_provider
        self.separation_provider = separation_provider
        self.planner = MusicPlanner()

    def execute_job(
        self,
        job_id: str,
        correlation_id: Optional[str] = None,
        *,
        attempt: int = 1,
        max_retries: int = 0,
    ) -> MusicJob:
        job = self.repository.get_job(job_id)
        corr_id = correlation_id or job.correlation_id
        corr_tok = set_correlation_id(corr_id)
        job_tok = set_job_id(job_id)

        jobs_scratch_dir = Path(self.config.default_output_dir).resolve() / "_jobs"
        jobs_scratch_dir.mkdir(parents=True, exist_ok=True)
        work_root = jobs_scratch_dir / job_id
        work_root.mkdir(parents=True, exist_ok=True)

        try:
            self.repository.update_status(
                job_id,
                status="processing",
                processing_status="processing",
                validation_status="pending",
                clear_validation=True,
                progress=10,
                clear_error=True,
                worker_attempts=attempt,
            )

            plan = self.planner.create_plan(
                prompt=job.prompt,
                duration_s=job.requested_duration_s,
                tempo_bpm=job.requested_bpm,
                key=job.requested_key,
            )
            self.repository.update_status(
                job_id,
                progress=18,
                music_plan_json=plan.model_dump(),
            )

            # Strictly enforces AppConfig (never silently switches to MockMusicProvider)
            pipeline = MoodSyncPipeline(
                config=self.config,
                music_provider=self.music_provider,
                separation_provider=self.separation_provider,
            )

            def on_progress(pct: int, step_name: str) -> None:
                self.repository.update_status(job_id, progress=pct)
                logger.info(
                    f"Job progress {pct}% ({step_name})",
                    extra={"job_id": job_id, "correlation_id": corr_id, "step": step_name},
                )

            t_exec = time.perf_counter()
            result = pipeline.run(
                prompt=job.prompt,
                duration_s=job.requested_duration_s,
                output_dir=work_root,
                tempo_bpm=job.requested_bpm,
                key=job.requested_key,
                use_planner=True,
                progress_callback=on_progress,
            )
            exec_time_s = round(time.perf_counter() - t_exec, 3)
            logger.info(
                "Engine pipeline completed",
                extra={"job_id": job_id, "correlation_id": corr_id, "step": "engine_complete", "duration_s": exec_time_s},
            )

            self.repository.update_status(job_id, progress=92)
            artifacts: Dict[str, Path] = {
                "mix_wav": result.mix_wav_path,
                "mix_mp3": result.mix_mp3_path,
                "manifest": result.manifest_path,
            }
            for stem_name, stem_path in result.stems.items():
                artifacts[stem_name] = stem_path

            residual_path = work_root / "_work" / "raw_stems" / "vocals_residual.wav"
            if residual_path.exists():
                artifacts["vocals_residual"] = residual_path

            upload_meta = self.storage.upload_job_artifacts(job_id, artifacts)
            synced_plan = None
            manifest_val_passed = bool(result.validation_report.passed)
            manifest_tech_passed = bool(result.validation_report.technical_validation_passed)
            manifest_sep_passed = bool(result.validation_report.stem_separation_passed)
            manifest_src_passed = bool(result.validation_report.source_presence_passed)
            manifest_pf_passed = bool(result.validation_report.prompt_fidelity_passed)
            manifest_vocal_passed = bool(result.validation_report.vocal_compliance_passed)
            manifest_req_inst = list(result.validation_report.requested_instruments)
            manifest_det_inst = list(result.validation_report.detected_instruments)
            manifest_missing_inst = list(result.validation_report.missing_required_instruments)
            manifest_inst_checks = list(result.validation_report.instrument_presence_checks)
            manifest_val_errors = list(result.validation_report.validation_errors)
            manifest_val_checks = dict(result.validation_report.checks)
            manifest_warnings = list(result.validation_report.warnings)
            if result.manifest_path.exists():
                manifest_data = json.loads(result.manifest_path.read_text(encoding="utf-8"))
                synced_plan = manifest_data.get("music_plan")
                manifest_val_passed = bool(manifest_data.get("validation_passed", manifest_val_passed))
                manifest_tech_passed = bool(manifest_data.get("technical_validation_passed", manifest_tech_passed))
                manifest_sep_passed = bool(manifest_data.get("stem_separation_passed", manifest_sep_passed))
                manifest_src_passed = bool(manifest_data.get("source_presence_passed", manifest_src_passed))
                manifest_pf_passed = bool(manifest_data.get("prompt_fidelity_passed", manifest_pf_passed))
                manifest_vocal_passed = bool(manifest_data.get("vocal_compliance_passed", manifest_vocal_passed))
                manifest_req_inst = list(manifest_data.get("requested_instruments") or manifest_req_inst)
                manifest_det_inst = list(manifest_data.get("detected_instruments") or manifest_det_inst)
                manifest_missing_inst = list(manifest_data.get("missing_required_instruments") or manifest_missing_inst)
                manifest_inst_checks = list(manifest_data.get("instrument_presence_checks") or manifest_inst_checks)
                manifest_val_errors = list(manifest_data.get("validation_errors") or manifest_val_errors)
                manifest_val_checks = dict(manifest_data.get("validation_checks") or manifest_val_checks)
                manifest_warnings = list(manifest_data.get("warnings") or manifest_warnings)

            final_status = "completed" if manifest_val_passed else "validation_failed"
            final_validation_status = "passed" if manifest_val_passed else "failed"
            validation_error_payload = None
            if not manifest_val_passed:
                err_code = "AUDIO_VALIDATION_FAILED"
                if manifest_tech_passed and not manifest_pf_passed:
                    err_code = "PROMPT_FIDELITY_FAILED"
                validation_error_payload = {
                    "code": err_code,
                    "message": "; ".join(manifest_val_errors)
                    or "Audio processing completed, but quality validation checks failed.",
                    "retryable": True,
                    "details": {
                        "technical_validation_passed": manifest_tech_passed,
                        "stem_separation_passed": manifest_sep_passed,
                        "source_presence_passed": manifest_src_passed,
                        "prompt_fidelity_passed": manifest_pf_passed,
                        "vocal_compliance_passed": manifest_vocal_passed,
                        "missing_required_instruments": manifest_missing_inst,
                        "validation_checks": manifest_val_checks,
                    },
                }

            completed_job = self.repository.update_status(
                job_id,
                status=final_status,
                processing_status="completed",
                validation_status=final_validation_status,
                validation_passed=manifest_val_passed,
                technical_validation_passed=manifest_tech_passed,
                stem_separation_passed=manifest_sep_passed,
                source_presence_passed=manifest_src_passed,
                prompt_fidelity_passed=manifest_pf_passed,
                vocal_compliance_passed=manifest_vocal_passed,
                requested_instruments_json=manifest_req_inst,
                detected_instruments_json=manifest_det_inst,
                missing_required_instruments_json=manifest_missing_inst,
                instrument_presence_checks_json=manifest_inst_checks,
                validation_errors_json=manifest_val_errors,
                validation_checks_json=manifest_val_checks,
                warnings_json=manifest_warnings,
                progress=100,
                music_plan_json=synced_plan,
                output_objects_json={"storage_type": upload_meta["storage_type"], "objects": upload_meta["objects"]},
                error_json=validation_error_payload,
                clear_error=manifest_val_passed,
                mark_completed=True,
            )

            if completed_job.callback_url:
                download_urls = self.storage.generate_download_urls(
                    job_id,
                    upload_meta["objects"],
                    base_url=self.config.api_base_url,
                )
                cb_payload = {
                    "event": "music.job.completed" if manifest_val_passed else "music.job.validation_failed",
                    "job_id": job_id,
                    "status": final_status,
                    "processing_status": "completed",
                    "validation_status": final_validation_status,
                    "validation_passed": manifest_val_passed,
                    "technical_validation_passed": manifest_tech_passed,
                    "prompt_fidelity_passed": manifest_pf_passed,
                    "missing_required_instruments": manifest_missing_inst,
                    "validation_errors": manifest_val_errors,
                    "correlation_id": corr_id,
                    "duration_seconds": completed_job.requested_duration_s,
                    "result_urls": download_urls,
                }
                cb_res = self.webhook_dispatcher.dispatch(
                    callback_url=completed_job.callback_url,
                    payload=cb_payload,
                    correlation_id=corr_id,
                )
                completed_job = self.repository.update_callback_delivery(
                    job_id,
                    callback_status=cb_res.status,
                    callback_attempts=cb_res.attempts,
                    callback_last_error=cb_res.last_error,
                )

            return completed_job

        except MoodSyncError as exc:
            error_payload = {
                "code": exc.code,
                "message": str(exc),
                "retryable": exc.retryable,
                "details": exc.details,
            }
            will_retry = exc.retryable and attempt <= max_retries
            if will_retry:
                self.repository.update_status(
                    job_id,
                    status="queued",
                    processing_status="queued",
                    validation_status="pending",
                    error_json=error_payload,
                    worker_attempts=attempt,
                )
                raise

            failed_job = self.repository.update_status(
                job_id,
                status="failed",
                processing_status="failed",
                validation_status="not_run",
                error_json=error_payload,
                worker_attempts=attempt,
            )
            return self._dispatch_failure_webhook(failed_job, corr_id, error_payload)

        except Exception as exc:
            error_payload = {
                "code": "WORKER_EXECUTION_ERROR",
                "message": f"{type(exc).__name__}: {exc}",
                "retryable": False,
                "details": None,
            }
            failed_job = self.repository.update_status(
                job_id,
                status="failed",
                processing_status="failed",
                validation_status="not_run",
                error_json=error_payload,
                worker_attempts=attempt,
            )
            return self._dispatch_failure_webhook(failed_job, corr_id, error_payload)

        finally:
            shutil.rmtree(work_root, ignore_errors=True)
            reset_correlation_context(corr_tok, job_tok)

    def _dispatch_failure_webhook(self, job: MusicJob, correlation_id: str, error_payload: Dict[str, Any]) -> MusicJob:
        if not job.callback_url:
            return job
        cb_res = self.webhook_dispatcher.dispatch(
            callback_url=job.callback_url,
            payload={
                "event": "music.job.failed",
                "job_id": job.job_id,
                "status": "failed",
                "correlation_id": correlation_id,
                "error": error_payload,
            },
            correlation_id=correlation_id,
        )
        return self.repository.update_callback_delivery(
            job.job_id,
            callback_status=cb_res.status,
            callback_attempts=cb_res.attempts,
            callback_last_error=cb_res.last_error,
        )
