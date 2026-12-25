"""In-process ThreadPoolExecutor runner for asynchronous local music generation jobs."""

from __future__ import annotations

import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Optional

from app.config import AppConfig, MoodSyncError, get_logger
from app.services.job_service import JobExecutionService

logger = get_logger(__name__)


class LocalJobExecutor:
    """Runs music-generation jobs asynchronously in a bounded worker thread pool with retries."""

    def __init__(
        self,
        *,
        config: AppConfig,
        execution_service_factory: Callable[[], JobExecutionService],
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.config = config
        self._execution_service_factory = execution_service_factory
        self._sleep = sleep_fn
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, int(config.worker_concurrency)),
            thread_name_prefix="moodsync-local-worker",
        )

    def submit(self, job_id: str, correlation_id: Optional[str] = None) -> Future:
        """Schedule a job onto the background worker pool."""
        return self._pool.submit(self.run_with_retries, job_id, correlation_id)

    def run_with_retries(self, job_id: str, correlation_id: Optional[str] = None) -> None:
        executor = self._execution_service_factory()
        max_retries = max(0, int(self.config.worker_max_retries))
        for attempt in range(1, max_retries + 2):
            try:
                executor.execute_job(
                    job_id=job_id,
                    correlation_id=correlation_id,
                    attempt=attempt,
                    max_retries=max_retries,
                )
                return
            except MoodSyncError as exc:
                if not exc.retryable or attempt > max_retries:
                    logger.error(
                        f"Job {job_id} stopped after {attempt} attempts: {exc}",
                        extra={"job_id": job_id, "correlation_id": correlation_id, "step": "worker_failed"},
                    )
                    return
                countdown = float(self.config.worker_retry_backoff_base_s) * (2 ** (attempt - 1))
                logger.warning(
                    f"Retrying job {job_id} in {countdown:.1f}s (attempt {attempt}/{max_retries + 1}): {exc}",
                    extra={"job_id": job_id, "correlation_id": correlation_id, "step": "worker_retry"},
                )
                self._sleep(countdown)
            except Exception as exc:
                logger.exception(
                    f"Unhandled error executing job {job_id}: {exc}",
                    extra={"job_id": job_id, "correlation_id": correlation_id, "step": "worker_crash"},
                )
                return

    def shutdown(self, wait: bool = False) -> None:
        self._pool.shutdown(wait=wait)
