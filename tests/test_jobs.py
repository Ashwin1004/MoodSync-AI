"""Local background worker execution, Phase 1+2 integration, retries, and failure tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from app.config import AppConfig, ProviderTimeoutError, StorageError
from app.database.repository import JobRepository
from app.database.session import create_session_factory, init_db
from app.providers.base import MusicGenerationRequest, MusicProvider
from app.providers.mock_provider import MockMusicProvider, MockSeparationProvider
from app.services.job_service import JobExecutionService
from app.storage.local_storage import LocalStorage, StorageInterface
from app.webhooks.dispatcher import WebhookDeliveryResult, WebhookDispatcher
from app.workers.local_executor import LocalJobExecutor


class FailingLocalStorage(StorageInterface):
    def health_check(self) -> bool:
        return False

    def upload_job_artifacts(self, job_id: str, artifacts: Dict[str, Path]) -> Dict[str, Any]:
        raise StorageError("Simulated local disk write error", retryable=True)

    def generate_download_urls(self, job_id: str, object_keys: Dict[str, str], *, base_url: str = "") -> Dict[str, str]:
        return {}

    def resolve_download_file(self, job_id: str, artifact_name: str, object_keys: Dict[str, str]):
        raise FileNotFoundError()


class FakeWebhookDispatcher(WebhookDispatcher):
    def __init__(self, config: AppConfig):
        super().__init__(config)
        self.sent: List[Dict[str, Any]] = []

    def dispatch(self, *, callback_url, payload, correlation_id) -> WebhookDeliveryResult:
        self.sent.append({"callback_url": callback_url, "payload": payload, "correlation_id": correlation_id})
        return WebhookDeliveryResult(status="delivered", attempts=1, http_status=200)


class TimeoutMusicProvider(MusicProvider):
    name = "mock_timeout"

    def generate(self, request: MusicGenerationRequest, output_path: Path):
        raise ProviderTimeoutError("Simulated upstream timeout")


def test_worker_executes_job_end_to_end_and_saves_locally(tmp_path: Path) -> None:
    cfg = AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'jobs.db').as_posix()}",
        default_output_dir=tmp_path,
    )
    engine, factory = create_session_factory(cfg.database_url)
    init_db(engine)
    repo = JobRepository(factory)
    storage = LocalStorage(cfg)
    webhooks = FakeWebhookDispatcher(cfg)

    job, created = repo.create_or_get_idempotent(
        idempotency_key="job-exec-1",
        prompt="Relaxing lo-fi piano with soft drums and bass",
        duration_seconds=6.0,
        instrumental=True,
        requested_bpm=80.0,
        requested_key="C major",
        callback_url="https://example.com/hook",
        correlation_id="corr-worker-1",
    )
    assert created is True

    executor = JobExecutionService(
        config=cfg,
        repository=repo,
        storage=storage,
        webhook_dispatcher=webhooks,
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    completed = executor.execute_job(job.job_id, correlation_id="corr-worker-1")

    assert completed.status == "completed"
    assert completed.progress == 100
    assert completed.music_plan_json is not None
    assert completed.output_objects_json is not None
    objs = completed.output_objects_json["objects"]
    assert set(["mix_wav", "mix_mp3", "drums", "bass", "harmony", "manifest"]).issubset(objs.keys())
    manifest_data = json.loads((tmp_path / "jobs" / job.job_id / "music_manifest.json").read_text(encoding="utf-8"))
    assert completed.processing_status == "completed"
    assert completed.validation_status == "passed"
    assert completed.validation_passed is True
    assert completed.music_plan_json["tempo_verified"] == manifest_data["tempo"]["verified"]
    assert completed.music_plan_json["key_verified"] == manifest_data["key"]["verified"]
    assert completed.music_plan_json["validation_passed"] == manifest_data["validation_passed"]
    for val in objs.values():
        assert ":" not in val and "\\" not in val

    assert completed.callback_status == "delivered"
    assert completed.callback_attempts == 1
    assert len(webhooks.sent) == 1
    assert webhooks.sent[0]["payload"]["event"] == "music.job.completed"


def test_local_executor_retries_retryable_errors_then_marks_failed(tmp_path: Path) -> None:
    cfg = AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'retry.db').as_posix()}",
        default_output_dir=tmp_path,
        worker_max_retries=1,
        worker_retry_backoff_base_s=1,
    )
    engine, factory = create_session_factory(cfg.database_url)
    init_db(engine)
    repo = JobRepository(factory)
    storage = LocalStorage(cfg)
    webhooks = FakeWebhookDispatcher(cfg)

    job, _ = repo.create_or_get_idempotent(
        idempotency_key=None,
        prompt="Ambient cinematic strings",
        duration_seconds=6.0,
        instrumental=True,
        requested_bpm=None,
        requested_key=None,
        callback_url="https://example.com/fail-hook",
        correlation_id="corr-retry-1",
    )

    local_exec = LocalJobExecutor(
        config=cfg,
        execution_service_factory=lambda: JobExecutionService(
            config=cfg,
            repository=repo,
            storage=storage,
            webhook_dispatcher=webhooks,
            music_provider=TimeoutMusicProvider(),
            separation_provider=MockSeparationProvider(cfg),
        ),
        sleep_fn=lambda _s: None,
    )
    try:
        local_exec.run_with_retries(job.job_id, correlation_id="corr-retry-1")
    finally:
        local_exec.shutdown(wait=False)

    failed = repo.get_job(job.job_id)
    assert failed.status == "failed"
    assert failed.worker_attempts == 2
    assert failed.error_json["code"] == "PROVIDER_TIMEOUT"
    assert failed.callback_status == "delivered"
    assert webhooks.sent[0]["payload"]["event"] == "music.job.failed"


def test_worker_never_silently_switches_to_mock_when_elevenlabs_key_missing(tmp_path: Path) -> None:
    cfg = AppConfig(
        music_provider="elevenlabs",
        separation_provider="mock",
        elevenlabs_api_key="",
        allow_mock_fallback=True,
        database_url=f"sqlite:///{(tmp_path / 'prod_guard.db').as_posix()}",
        default_output_dir=tmp_path,
    )
    engine, factory = create_session_factory(cfg.database_url)
    init_db(engine)
    repo = JobRepository(factory)
    executor = JobExecutionService(config=cfg, repository=repo, storage=LocalStorage(cfg))

    job, _ = repo.create_or_get_idempotent(
        idempotency_key=None,
        prompt="Upbeat electronic track",
        duration_seconds=6.0,
        instrumental=True,
        requested_bpm=None,
        requested_key=None,
        callback_url=None,
        correlation_id="corr-guard",
    )
    res = executor.execute_job(job.job_id, correlation_id="corr-guard")
    assert res.status == "failed"
    assert res.error_json["code"] == "CONFIGURATION_ERROR"


def test_worker_handles_local_storage_failure_as_retryable(tmp_path: Path) -> None:
    cfg = AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'storage_fail.db').as_posix()}",
        default_output_dir=tmp_path,
    )
    engine, factory = create_session_factory(cfg.database_url)
    init_db(engine)
    repo = JobRepository(factory)
    executor = JobExecutionService(
        config=cfg,
        repository=repo,
        storage=FailingLocalStorage(),
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )

    job, _ = repo.create_or_get_idempotent(
        idempotency_key=None,
        prompt="Calm piano",
        duration_seconds=6.0,
        instrumental=True,
        requested_bpm=None,
        requested_key=None,
        callback_url=None,
        correlation_id="corr-storage-fail",
    )
    with pytest.raises(StorageError):
        executor.execute_job(job.job_id, attempt=1, max_retries=2)


class SilentBassMockSeparationProvider(MockSeparationProvider):
    """Returns a silent bass stem even when mix contains active bass so validation fails."""

    def separate(self, input_wav_path: Path, stems_dir: Path, target_sample_rate: int = 48000):
        import numpy as np
        import soundfile as sf

        out = super().separate(input_wav_path, stems_dir, target_sample_rate)
        drums_arr, sr = sf.read(str(out.stems["drums"]), dtype="float32", always_2d=True)
        sf.write(str(out.stems["bass"]), np.zeros_like(drums_arr), sr, subtype="PCM_24")
        return out


def test_job_processing_completed_but_validation_failed_preserves_artifacts_and_syncs_db(tmp_path: Path) -> None:
    cfg = AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'val_fail.db').as_posix()}",
        default_output_dir=tmp_path,
    )
    engine, factory = create_session_factory(cfg.database_url)
    init_db(engine)
    repo = JobRepository(factory)
    storage = LocalStorage(cfg)
    webhooks = FakeWebhookDispatcher(cfg)

    job, _ = repo.create_or_get_idempotent(
        idempotency_key=None,
        prompt="Happy upbeat acoustic guitar with bass",
        duration_seconds=6.0,
        instrumental=True,
        requested_bpm=110.0,
        requested_key="G major",
        callback_url="https://example.com/val-hook",
        correlation_id="corr-val-fail",
    )

    executor = JobExecutionService(
        config=cfg,
        repository=repo,
        storage=storage,
        webhook_dispatcher=webhooks,
        music_provider=MockMusicProvider(cfg),
        separation_provider=SilentBassMockSeparationProvider(cfg),
    )
    row = executor.execute_job(job.job_id, correlation_id="corr-val-fail")
    assert row.status == "validation_failed"
    assert row.processing_status == "completed"
    assert row.validation_status == "failed"
    assert row.validation_passed is False
    assert row.progress == 100
    assert row.output_objects_json is not None
    assert row.validation_errors_json and any("bass" in e.lower() for e in row.validation_errors_json)

    manifest_data = json.loads((tmp_path / "jobs" / job.job_id / "music_manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["validation_passed"] is False
    assert manifest_data["processing_status"] == "completed"
    assert manifest_data["validation_status"] == "failed"
    assert row.music_plan_json["validation_passed"] == manifest_data["validation_passed"] is False
    assert row.music_plan_json["tempo_verified"] == manifest_data["tempo"]["verified"]
    assert row.music_plan_json["key_verified"] == manifest_data["key"]["verified"]
    assert webhooks.sent[0]["payload"]["event"] == "music.job.validation_failed"
    assert webhooks.sent[0]["payload"]["validation_passed"] is False


class NoBassGeneratedMusicProvider(MockMusicProvider):
    """Generates acoustic guitar + piano + light brushed percussion with NO <120 Hz bass (like 1f84fcc9)."""

    def generate(self, request: MusicGenerationRequest, output_path: Path):
        import numpy as np
        import soundfile as sf

        asset = super().generate(request, output_path)
        sidecar = output_path.parent / f".mock_stems_{output_path.stem}"
        harm_arr, sr = sf.read(str(sidecar / "harmony.wav"), dtype="float32", always_2d=True)
        n = len(harm_arr)
        t = np.linspace(0.0, n / sr, n, endpoint=False, dtype=np.float32)
        # Light brushed percussion (>250 Hz, no 40-100 Hz kick) so 20-120 Hz stays ~ -47 dBFS like 1f84fcc9
        rng = np.random.default_rng(99)
        shaker_env = np.exp(-35.0 * np.mod(t, 0.5))
        shaker = (0.04 * np.sin(2.0 * np.pi * 650.0 * t) + 0.03 * rng.standard_normal(n)) * shaker_env
        light_drums = np.column_stack([shaker, shaker]).astype(np.float32)
        silent_bass = np.zeros_like(harm_arr)
        sf.write(str(sidecar / "drums.wav"), light_drums, sr, subtype="PCM_24")
        sf.write(str(sidecar / "bass.wav"), silent_bass, sr, subtype="PCM_24")
        sf.write(str(output_path), light_drums + harm_arr, sr, subtype="PCM_24")
        return asset


def test_required_upright_bass_absent_in_source_fails_prompt_fidelity_not_separation(tmp_path: Path) -> None:
    cfg = AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'pf_fail.db').as_posix()}",
        default_output_dir=tmp_path,
    )
    engine, factory = create_session_factory(cfg.database_url)
    init_db(engine)
    repo = JobRepository(factory)
    storage = LocalStorage(cfg)
    webhooks = FakeWebhookDispatcher(cfg)

    job, _ = repo.create_or_get_idempotent(
        idempotency_key=None,
        prompt="Happy acoustic music featuring a prominent warm upright bass, guitar, and piano, no vocals.",
        duration_seconds=6.0,
        instrumental=True,
        requested_bpm=110.0,
        requested_key="G major",
        callback_url=None,
        correlation_id="corr-pf-fail",
    )
    executor = JobExecutionService(
        config=cfg,
        repository=repo,
        storage=storage,
        webhook_dispatcher=webhooks,
        music_provider=NoBassGeneratedMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    res = executor.execute_job(job.job_id, correlation_id="corr-pf-fail")

    assert res.status == "validation_failed"
    assert res.processing_status == "completed"
    assert res.validation_status == "failed"
    assert res.technical_validation_passed is True
    assert res.prompt_fidelity_passed is False
    assert res.validation_passed is False
    assert res.missing_required_instruments_json == ["upright bass"]
    assert res.error_json["code"] == "PROMPT_FIDELITY_FAILED"
