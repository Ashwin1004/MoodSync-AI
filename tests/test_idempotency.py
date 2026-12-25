"""Idempotency, conflict detection (HTTP 409), concurrency, and SQLite persistence tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List

from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import AppConfig
from app.database.repository import JobRepository
from app.database.session import create_session_factory, init_db
from app.storage.local_storage import LocalStorage


def test_duplicate_idempotency_key_returns_same_job_and_enqueues_once(tmp_path: Path) -> None:
    enqueued: List[str] = []
    cfg = AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'idem.db').as_posix()}",
        default_output_dir=tmp_path,
    )
    app = create_app(config=cfg, storage=LocalStorage(cfg), enqueue_fn=lambda jid, _: enqueued.append(jid))
    client = TestClient(app)

    payload = {"prompt": "Calm meditation piano", "duration_seconds": 30.0, "instrumental": True}
    r1 = client.post("/api/v1/music/jobs", headers={"Idempotency-Key": "key-001"}, json=payload)
    r2 = client.post("/api/v1/music/jobs", headers={"Idempotency-Key": "key-001"}, json=payload)

    assert r1.status_code == 202
    assert r2.status_code == 202
    assert r1.json()["job_id"] == r2.json()["job_id"]
    assert len(enqueued) == 1


def test_idempotency_key_with_different_payload_returns_409(tmp_path: Path) -> None:
    cfg = AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'conflict.db').as_posix()}",
        default_output_dir=tmp_path,
    )
    app = create_app(config=cfg, storage=LocalStorage(cfg), enqueue_fn=lambda *_: None)
    client = TestClient(app)

    r1 = client.post(
        "/api/v1/music/jobs",
        headers={"Idempotency-Key": "key-conflict"},
        json={"prompt": "Calm piano", "duration_seconds": 30.0},
    )
    assert r1.status_code == 202

    r2 = client.post(
        "/api/v1/music/jobs",
        headers={"Idempotency-Key": "key-conflict"},
        json={"prompt": "Energetic electronic track", "duration_seconds": 45.0},
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_concurrent_duplicate_requests_create_only_one_job(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'concurrent.db').as_posix()}"
    engine, factory = create_session_factory(db_url)
    init_db(engine)
    repo = JobRepository(factory)

    def submit(idx: int):
        return repo.create_or_get_idempotent(
            idempotency_key="concurrent-key-99",
            prompt="Warm acoustic guitar",
            duration_seconds=20.0,
            instrumental=True,
            requested_bpm=100.0,
            requested_key="G major",
            callback_url=None,
            correlation_id=f"corr-{idx}",
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(submit, range(6)))

    job_ids = {job.job_id for job, _ in results}
    created_flags = [created for _, created in results]
    assert len(job_ids) == 1
    assert created_flags.count(True) == 1
    assert created_flags.count(False) == 5
