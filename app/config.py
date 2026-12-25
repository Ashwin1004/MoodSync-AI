"""Environment-based configuration, custom exceptions, and structured JSON logging."""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
_PLACEHOLDER_KEYS = {"", "your_elevenlabs_api_key_here", "changeme", "replace_me"}


class MoodSyncError(Exception):
    """Base exception for all MoodSync AI engine errors."""

    code: str = "INTERNAL_ERROR"
    retryable: bool = False
    http_status: int = 500

    def __init__(
        self,
        message: str,
        *,
        code: Optional[str] = None,
        retryable: Optional[bool] = None,
        http_status: Optional[int] = None,
        details: Any = None,
    ):
        super().__init__(message)
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable
        if http_status is not None:
            self.http_status = http_status
        self.details = details


class ConfigurationError(MoodSyncError):
    code = "CONFIGURATION_ERROR"
    retryable = False
    http_status = 500


class ProviderError(MoodSyncError):
    code = "PROVIDER_ERROR"
    retryable = True
    http_status = 502


class ProviderTimeoutError(ProviderError):
    code = "PROVIDER_TIMEOUT"
    retryable = True
    http_status = 504


class ValidationError(MoodSyncError):
    code = "VALIDATION_ERROR"
    retryable = False
    http_status = 422


class AudioProcessingError(MoodSyncError):
    code = "AUDIO_PROCESSING_ERROR"
    retryable = False
    http_status = 500


class IdempotencyConflictError(MoodSyncError):
    code = "IDEMPOTENCY_CONFLICT"
    retryable = False
    http_status = 409


class JobNotFoundError(MoodSyncError):
    code = "JOB_NOT_FOUND"
    retryable = False
    http_status = 404


class StorageError(MoodSyncError):
    code = "STORAGE_ERROR"
    retryable = True
    http_status = 500


class UnauthorizedError(MoodSyncError):
    code = "UNAUTHORIZED"
    retryable = False
    http_status = 401


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter with timestamp, level, module, job_id, and correlation_id."""

    def format(self, record: logging.LogRecord) -> str:
        from app.middleware.correlation import get_correlation_id, get_job_id

        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        corr_id = getattr(record, "correlation_id", None) or get_correlation_id()
        job_id = getattr(record, "job_id", None) or get_job_id()
        if corr_id is not None:
            payload["correlation_id"] = corr_id
        if job_id is not None:
            payload["job_id"] = job_id
        for extra_key in ("provider", "step", "duration_s", "attempts", "status"):
            val = getattr(record, extra_key, None)
            if val is not None:
                payload[extra_key] = val
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def get_logger(name: str, level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False
    return logger


def _parse_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def is_valid_api_key(value: Optional[str]) -> bool:
    """Return True if value is a non-empty, non-placeholder API key."""
    if not value:
        return False
    return value.strip().lower() not in _PLACEHOLDER_KEYS


def load_project_env(env_file: Optional[Path] = None) -> Optional[Path]:
    """Reliably load `.env` from the project root regardless of current working directory."""
    if env_file is not None:
        resolved = Path(env_file).resolve()
        if not resolved.exists():
            raise ConfigurationError(f"Specified env file does not exist: {resolved}")
        load_dotenv(dotenv_path=resolved, override=False)
        return resolved

    if DEFAULT_ENV_FILE.exists():
        load_dotenv(dotenv_path=DEFAULT_ENV_FILE, override=False)
        return DEFAULT_ENV_FILE

    load_dotenv(override=False)
    return None


@dataclass
class AppConfig:
    music_provider: str = "elevenlabs"
    separation_provider: str = "spleeter"
    elevenlabs_api_key: str = field(default="", repr=False)
    elevenlabs_base_url: str = "https://api.elevenlabs.io"
    elevenlabs_music_model: str = "music_v2_5"
    elevenlabs_stem_variation: str = "six_stems_v1"
    elevenlabs_stem_output_format: str = "mp3_44100_128"
    elevenlabs_cost_per_min_usd: float = 0.25
    spleeter_model: str = "spleeter:4stems"
    spleeter_python: str = ""
    merge_vocal_bleed_into_harmony: bool = True
    enable_bass_redistribution: bool = False
    default_sample_rate: int = 48000
    default_target_lufs: float = -16.0
    max_true_peak_dbtp: float = -1.0
    loudness_tolerance_lu: float = 1.0
    duration_tolerance_s: float = 0.05
    request_timeout_s: float = 180.0
    default_output_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "outputs")
    log_level: str = "INFO"
    allow_mock_fallback: bool = False
    loaded_env_path: Optional[Path] = None

    # Local API, SQLite Persistence, Background Executor, and Webhooks
    api_title: str = "MoodSync AI Background Music Engine"
    api_version: str = "1.0.0"
    api_auth_token: str = field(default="", repr=False)
    api_base_url: str = ""
    database_url: str = field(default="", repr=False)
    worker_concurrency: int = 1
    worker_max_retries: int = 2
    worker_retry_backoff_base_s: int = 2
    webhook_secret: str = field(default="", repr=False)
    webhook_timeout_s: float = 10.0
    webhook_max_retries: int = 3
    webhook_replay_window_s: int = 300

    def __post_init__(self) -> None:
        if not self.database_url:
            default_db = (PROJECT_ROOT / "outputs" / "moodsync.db").resolve()
            self.database_url = f"sqlite:///{default_db.as_posix()}"

    def validate_startup(self) -> None:
        """Fail fast with a safe, clear error if required provider credentials are missing."""
        needs_elevenlabs = self.music_provider == "elevenlabs" or self.separation_provider == "elevenlabs"
        if needs_elevenlabs and not is_valid_api_key(self.elevenlabs_api_key):
            raise ConfigurationError(
                f"ELEVENLABS_API_KEY is missing or empty. Add your key to '{DEFAULT_ENV_FILE}' "
                "or set it in the environment (never falls back silently to MockMusicProvider)."
            )

    def safe_summary(self) -> dict[str, Any]:
        """Return non-sensitive configuration metadata safe for logs and verification checks."""
        return {
            "env_file": str(self.loaded_env_path) if self.loaded_env_path else None,
            "music_provider": self.music_provider,
            "separation_provider": self.separation_provider,
            "allow_mock_fallback": self.allow_mock_fallback,
            "elevenlabs_api_key_configured": is_valid_api_key(self.elevenlabs_api_key),
            "elevenlabs_base_url": self.elevenlabs_base_url,
            "elevenlabs_music_model": self.elevenlabs_music_model,
            "spleeter_model": self.spleeter_model,
            "enable_bass_redistribution": self.enable_bass_redistribution,
            "target_sample_rate": self.default_sample_rate,
            "target_lufs": self.default_target_lufs,
            "max_true_peak_dbtp": self.max_true_peak_dbtp,
            "duration_tolerance_s": self.duration_tolerance_s,
            "request_timeout_s": self.request_timeout_s,
            "output_dir": str(self.default_output_dir),
            "log_level": self.log_level,
            "database_scheme": self.database_url.split("://", 1)[0] if "://" in self.database_url else "unknown",
            "worker_concurrency": self.worker_concurrency,
            "webhook_secret_configured": bool(self.webhook_secret),
            "api_auth_enabled": bool(self.api_auth_token),
        }

    @classmethod
    def from_env(cls, env_file: Optional[Path] = None) -> "AppConfig":
        loaded_path = load_project_env(env_file)

        default_spleeter_py = ""
        for rel in (".venv_spleeter/Scripts/python.exe", ".venv_spleeter/bin/python"):
            candidate = PROJECT_ROOT / rel
            if candidate.exists():
                default_spleeter_py = str(candidate)
                break

        raw_out = (os.getenv("OUTPUT_DIR") or "outputs").strip()
        out_path = Path(raw_out)
        if not out_path.is_absolute():
            out_path = (PROJECT_ROOT / out_path).resolve()

        raw_db_url = (os.getenv("DATABASE_URL") or "").strip()
        if not raw_db_url:
            raw_db_url = f"sqlite:///{(out_path / 'moodsync.db').as_posix()}"

        return cls(
            music_provider=(os.getenv("MUSIC_PROVIDER") or "elevenlabs").strip().lower(),
            separation_provider=(os.getenv("SEPARATION_PROVIDER") or "spleeter").strip().lower(),
            elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", "").strip(),
            elevenlabs_base_url=(os.getenv("ELEVENLABS_BASE_URL") or "https://api.elevenlabs.io").strip().rstrip("/"),
            elevenlabs_music_model=(os.getenv("ELEVENLABS_MUSIC_MODEL") or "music_v2_5").strip(),
            elevenlabs_stem_variation=(os.getenv("ELEVENLABS_STEM_VARIATION") or "six_stems_v1").strip(),
            elevenlabs_stem_output_format=(os.getenv("ELEVENLABS_STEM_OUTPUT_FORMAT") or "mp3_44100_128").strip(),
            elevenlabs_cost_per_min_usd=float(os.getenv("ELEVENLABS_COST_PER_MIN_USD", "0.25")),
            spleeter_model=(os.getenv("SPLEETER_MODEL") or "spleeter:4stems").strip(),
            spleeter_python=(os.getenv("SPLEETER_PYTHON") or "").strip() or default_spleeter_py or sys.executable,
            merge_vocal_bleed_into_harmony=_parse_bool(os.getenv("MERGE_VOCAL_BLEED_INTO_HARMONY"), True),
            enable_bass_redistribution=_parse_bool(os.getenv("ENABLE_BASS_REDISTRIBUTION"), False),
            default_sample_rate=int(os.getenv("TARGET_SAMPLE_RATE", "48000")),
            default_target_lufs=float(os.getenv("TARGET_LUFS", "-16.0")),
            max_true_peak_dbtp=float(os.getenv("MAX_TRUE_PEAK_DBTP", "-1.0")),
            loudness_tolerance_lu=float(os.getenv("LOUDNESS_TOLERANCE_LU", "1.0")),
            duration_tolerance_s=float(os.getenv("DURATION_TOLERANCE_S", "0.05")),
            request_timeout_s=float(os.getenv("REQUEST_TIMEOUT_S", "180.0")),
            default_output_dir=out_path,
            log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
            allow_mock_fallback=_parse_bool(os.getenv("ALLOW_MOCK_FALLBACK"), False),
            loaded_env_path=loaded_path,
            api_auth_token=(os.getenv("API_AUTH_TOKEN") or "").strip(),
            api_base_url=(os.getenv("API_BASE_URL") or "").strip().rstrip("/"),
            database_url=raw_db_url,
            worker_concurrency=max(1, int(os.getenv("WORKER_CONCURRENCY", "1"))),
            worker_max_retries=int(os.getenv("WORKER_MAX_RETRIES", "2")),
            worker_retry_backoff_base_s=int(os.getenv("WORKER_RETRY_BACKOFF_BASE_S", "2")),
            webhook_secret=(os.getenv("WEBHOOK_SECRET") or "").strip(),
            webhook_timeout_s=float(os.getenv("WEBHOOK_TIMEOUT_S", "10.0")),
            webhook_max_retries=int(os.getenv("WEBHOOK_MAX_RETRIES", "3")),
            webhook_replay_window_s=int(os.getenv("WEBHOOK_REPLAY_WINDOW_S", "300")),
        )
