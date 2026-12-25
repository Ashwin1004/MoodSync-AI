"""Local filesystem artifact storage and safe HTTP download resolution."""

from __future__ import annotations

import shutil
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, Optional

from app.config import AppConfig, StorageError, ValidationError, get_logger

logger = get_logger(__name__)

ARTIFACT_PATHS: Dict[str, tuple[str, str]] = {
    "mix_wav": ("mix.wav", "audio/wav"),
    "mix_mp3": ("mix.mp3", "audio/mpeg"),
    "drums": ("stems/drums.wav", "audio/wav"),
    "bass": ("stems/bass.wav", "audio/wav"),
    "guitar": ("stems/guitar.wav", "audio/wav"),
    "piano": ("stems/piano.wav", "audio/wav"),
    "harmony": ("stems/harmony.wav", "audio/wav"),
    "vocals_residual": ("stems/vocals_residual.wav", "audio/wav"),
    "manifest": ("music_manifest.json", "application/json"),
}


class StorageInterface(ABC):
    """Abstract storage interface for uploading job artifacts and resolving download URLs."""

    @abstractmethod
    def health_check(self) -> bool:
        """Verify storage directory availability and writability."""

    @abstractmethod
    def upload_job_artifacts(self, job_id: str, artifacts: Dict[str, Path]) -> Dict[str, Any]:
        """Persist job artifacts and return relative storage keys (no absolute paths)."""

    @abstractmethod
    def generate_download_urls(
        self,
        job_id: str,
        object_keys: Dict[str, str],
        *,
        base_url: str = "",
    ) -> Dict[str, str]:
        """Generate HTTP download URLs for stored artifacts."""

    @abstractmethod
    def resolve_download_file(self, job_id: str, artifact_name: str, object_keys: Dict[str, str]) -> tuple[Path, str, str]:
        """Safely resolve a downloadable file path, media type, and download filename."""


class LocalStorage(StorageInterface):
    """Stores generated mixes, stems, and manifests under `OUTPUT_DIR/jobs/<job_id>/`."""

    def __init__(self, config: AppConfig, base_dir: Optional[Path] = None):
        self.config = config
        self.base_dir = Path(base_dir or config.default_output_dir).resolve()
        self.jobs_dir = self.base_dir / "jobs"

    def _safe_job_dir(self, job_id: str) -> Path:
        if not job_id or "/" in job_id or "\\" in job_id or ".." in job_id:
            raise ValidationError("Invalid job_id format.", code="INVALID_JOB_ID")
        job_dir = (self.jobs_dir / job_id).resolve()
        if not job_dir.is_relative_to(self.jobs_dir.resolve()):
            raise ValidationError("Unsafe job directory path.", code="PATH_TRAVERSAL_BLOCKED")
        return job_dir

    def health_check(self) -> bool:
        try:
            self.jobs_dir.mkdir(parents=True, exist_ok=True)
            probe = self.jobs_dir / ".healthcheck"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return True
        except Exception as exc:
            logger.warning(f"Local storage readiness check failed: {exc}", extra={"step": "storage_health"})
            return False

    def upload_job_artifacts(self, job_id: str, artifacts: Dict[str, Path]) -> Dict[str, Any]:
        t0 = time.perf_counter()
        job_dir = self._safe_job_dir(job_id)
        try:
            job_dir.mkdir(parents=True, exist_ok=True)
            stored_keys: Dict[str, str] = {}
            for artifact_name, src_path in artifacts.items():
                if src_path is None:
                    continue
                src = Path(src_path)
                if not src.exists():
                    raise StorageError(
                        f"Expected artifact '{artifact_name}' missing on disk prior to storage save.",
                        retryable=False,
                    )
                rel_path = ARTIFACT_PATHS.get(artifact_name, (src.name, "application/octet-stream"))[0]
                dest = (job_dir / rel_path).resolve()
                if not dest.is_relative_to(job_dir):
                    raise ValidationError("Unsafe artifact destination path.", code="PATH_TRAVERSAL_BLOCKED")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(src), str(dest))
                stored_keys[artifact_name] = rel_path
        except (OSError, shutil.Error) as exc:
            raise StorageError(
                f"Local storage save failed for job '{job_id}': {exc}",
                retryable=False,
            ) from exc

        elapsed = round(time.perf_counter() - t0, 3)
        logger.info(
            f"Saved {len(stored_keys)} artifacts to local storage",
            extra={"step": "storage_upload", "duration_s": elapsed},
        )
        return {"storage_type": "local", "objects": stored_keys, "upload_time_s": elapsed}

    def generate_download_urls(
        self,
        job_id: str,
        object_keys: Dict[str, str],
        *,
        base_url: str = "",
    ) -> Dict[str, str]:
        prefix = base_url.rstrip("/")
        return {
            name: f"{prefix}/api/v1/jobs/{job_id}/files/{name}"
            for name in object_keys
        }

    def resolve_download_file(self, job_id: str, artifact_name: str, object_keys: Dict[str, str]) -> tuple[Path, str, str]:
        if not artifact_name or "/" in artifact_name or "\\" in artifact_name or ".." in artifact_name:
            raise ValidationError("Invalid artifact name.", code="INVALID_ARTIFACT_NAME", http_status=400)
        if artifact_name not in object_keys:
            raise ValidationError(
                f"Artifact '{artifact_name}' is not available for job '{job_id}'.",
                code="ARTIFACT_NOT_FOUND",
                http_status=404,
            )

        rel_key = object_keys[artifact_name]
        if ".." in rel_key or rel_key.startswith(("/", "\\")) or ":" in rel_key:
            raise ValidationError("Blocked unsafe artifact path.", code="PATH_TRAVERSAL_BLOCKED", http_status=400)

        job_dir = self._safe_job_dir(job_id)
        candidate = (job_dir / rel_key).resolve()
        if not candidate.is_relative_to(job_dir):
            raise ValidationError("Blocked path traversal attempt.", code="PATH_TRAVERSAL_BLOCKED", http_status=400)
        if not candidate.is_file():
            raise ValidationError(
                f"Stored file for artifact '{artifact_name}' was not found on disk.",
                code="ARTIFACT_NOT_FOUND",
                http_status=404,
            )

        media_type = ARTIFACT_PATHS.get(artifact_name, (candidate.name, "application/octet-stream"))[1]
        return candidate, media_type, candidate.name
