"""FastAPI endpoint, local background execution, downloads, persistence, and OpenAPI tests."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List

import yaml
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import AppConfig
from app.providers.mock_provider import MockMusicProvider, MockSeparationProvider
from app.storage.local_storage import LocalStorage, StorageInterface


class UnhealthyStorage(StorageInterface):
    def health_check(self) -> bool:
        return False

    def upload_job_artifacts(self, job_id: str, artifacts: Dict[str, Path]):
        return {"storage_type": "local", "objects": {}}

    def generate_download_urls(self, job_id: str, object_keys: Dict[str, str], *, base_url: str = ""):
        return {}

    def resolve_download_file(self, job_id: str, artifact_name: str, object_keys: Dict[str, str]):
        raise FileNotFoundError()


def _make_cfg(tmp_path: Path, auth_token: str = "") -> AppConfig:
    return AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'api_test.db').as_posix()}",
        api_auth_token=auth_token,
        default_output_dir=tmp_path,
    )


def test_health_ready_docs_and_correlation_id(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    app = create_app(
        config=cfg,
        storage=LocalStorage(cfg),
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    client = TestClient(app)

    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"
    assert "X-Correlation-Id" in h.headers

    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json() == {"ready": True, "checks": {"database": True, "storage": True}}

    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "swagger" in docs.text.lower()

    missing = client.get("/api/v1/jobs/does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_background_job_lifecycle_persistence_and_file_downloads(tmp_path: Path) -> None:
    cfg = _make_cfg(tmp_path)
    with TestClient(
        create_app(
            config=cfg,
            music_provider=MockMusicProvider(cfg),
            separation_provider=MockSeparationProvider(cfg),
        )
    ) as client:
        resp = client.post(
            "/api/v1/music/jobs",
            headers={"X-Correlation-Id": "corr-e2e-1"},
            json={
                "prompt": "Warm lo-fi piano with soft drums",
                "duration_seconds": 6.0,
                "instrumental": True,
                "requested_bpm": 78.0,
                "requested_key": "C major",
            },
        )
        assert resp.status_code == 202
        assert resp.headers["X-Correlation-Id"] == "corr-e2e-1"
        body = resp.json()
        assert body["status"] == "queued"
        job_id = body["job_id"]

        # Poll until background LocalJobExecutor finishes (allow numba/librosa cold warmup)
        final_payload = None
        for _ in range(300):
            poll = client.get(body["status_url"])
            assert poll.status_code == 200
            final_payload = poll.json()
            if final_payload["status"] in ("completed", "failed"):
                break
            time.sleep(0.1)

        assert final_payload is not None
        assert final_payload["status"] == "completed", final_payload
        assert final_payload["processing_status"] == "completed"
        assert final_payload["validation_status"] == "passed"
        assert final_payload["validation_passed"] is True
        assert final_payload["validation_errors"] == []
        assert isinstance(final_payload["validation_checks"], dict)
        assert final_payload["validation_checks"]["no_stem_separation_failure"] is True
        assert final_payload["technical_validation_passed"] is True
        assert final_payload["prompt_fidelity_passed"] is True
        assert "piano" in final_payload["requested_instruments"]
        assert "harmonic_group" in final_payload["detected_instruments"]
        assert "piano" not in final_payload["detected_instruments"]
        assert final_payload["missing_required_instruments"] == []
        assert isinstance(final_payload["instrument_presence_checks"], list)
        assert isinstance(final_payload["warnings"], list)
        assert final_payload["retry_url"] is None
        assert final_payload["progress"] == 100
        urls = final_payload["result_urls"]
        assert urls is not None
        for artifact in ("mix_wav", "mix_mp3", "drums", "bass", "harmony", "manifest"):
            assert artifact in urls
            dl = client.get(f"/api/v1/jobs/{job_id}/files/{artifact}")
            assert dl.status_code == 200
            assert len(dl.content) > 100

        # Unsafe path traversal or unknown artifact blocked
        bad_art = client.get(f"/api/v1/jobs/{job_id}/files/unknown_file")
        assert bad_art.status_code == 404

    # Simulate application restart against the same SQLite database
    with TestClient(create_app(config=cfg)) as restarted_client:
        persisted = restarted_client.get(f"/api/v1/jobs/{job_id}")
        assert persisted.status_code == 200
        assert persisted.json()["status"] == "completed"
        assert persisted.json()["progress"] == 100


def test_request_validation_and_auth_errors(tmp_path: Path) -> None:
    enqueued: List[tuple[str, str]] = []
    app = create_app(
        config=_make_cfg(tmp_path, auth_token="secret-token"),
        storage=LocalStorage(_make_cfg(tmp_path)),
        enqueue_fn=lambda jid, cid: enqueued.append((jid, cid)),
    )
    client = TestClient(app)

    unauth = client.post("/api/v1/music/jobs", json={"prompt": "calm piano", "duration_seconds": 20})
    assert unauth.status_code == 401
    assert unauth.json()["error"]["code"] == "UNAUTHORIZED"

    bad = client.post(
        "/api/v1/music/jobs",
        headers={"Authorization": "Bearer secret-token"},
        json={"prompt": "x", "duration_seconds": 1.0},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "REQUEST_VALIDATION_ERROR"


def test_ready_returns_503_when_storage_unhealthy(tmp_path: Path) -> None:
    app = create_app(
        config=_make_cfg(tmp_path),
        storage=UnhealthyStorage(),
        enqueue_fn=lambda *_: None,
    )
    client = TestClient(app)
    resp = client.get("/ready")
    assert resp.status_code == 503
    assert resp.json() == {"ready": False, "checks": {"database": True, "storage": False}}


def test_openapi_yaml_matches_fastapi_routes(tmp_path: Path) -> None:
    spec_path = Path(__file__).resolve().parent.parent / "openapi.yaml"
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    assert spec["openapi"].startswith("3.1")

    app = create_app(config=_make_cfg(tmp_path), enqueue_fn=lambda *_: None)
    live_schema = app.openapi()

    for path in (
        "/health",
        "/ready",
        "/api/v1/music/jobs",
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/{job_id}/retry",
        "/api/v1/jobs/{job_id}/files/{artifact_name}",
    ):
        assert path in spec["paths"], f"Missing {path} in openapi.yaml"
        assert path in live_schema["paths"], f"Missing {path} in FastAPI OpenAPI schema"


def test_api_validation_failed_status_preserves_downloads_and_allows_retry(tmp_path: Path) -> None:
    import numpy as np
    import soundfile as sf

    class FailingBassSeparator(MockSeparationProvider):
        def separate(self, input_wav_path: Path, stems_dir: Path, target_sample_rate: int = 48000):
            out = super().separate(input_wav_path, stems_dir, target_sample_rate)
            drums_arr, sr = sf.read(str(out.stems["drums"]), dtype="float32", always_2d=True)
            sf.write(str(out.stems["bass"]), np.zeros_like(drums_arr), sr, subtype="PCM_24")
            return out

    cfg = _make_cfg(tmp_path)
    with TestClient(
        create_app(
            config=cfg,
            music_provider=MockMusicProvider(cfg),
            separation_provider=FailingBassSeparator(cfg),
        )
    ) as client:
        resp = client.post(
            "/api/v1/music/jobs",
            json={"prompt": "Happy upbeat guitar with bass", "duration_seconds": 6.0},
        )
        assert resp.status_code == 202
        status_url = resp.json()["status_url"]
        job_id = resp.json()["job_id"]

        final_payload = None
        for _ in range(300):
            poll = client.get(status_url)
            assert poll.status_code == 200
            final_payload = poll.json()
            if final_payload["status"] in ("completed", "validation_failed", "failed"):
                break
            time.sleep(0.1)

        assert final_payload is not None
        assert final_payload["status"] == "validation_failed"
        assert final_payload["processing_status"] == "completed"
        assert final_payload["validation_status"] == "failed"
        assert final_payload["validation_passed"] is False
        assert len(final_payload["validation_errors"]) >= 1
        assert final_payload["retry_url"] == f"/api/v1/jobs/{job_id}/retry"
        assert final_payload["result_urls"] is not None

        dl_manifest = client.get(f"/api/v1/jobs/{job_id}/files/manifest")
        assert dl_manifest.status_code == 200
        manifest_json = dl_manifest.json()
        assert manifest_json["validation_passed"] is False
        assert manifest_json["processing_status"] == "completed"
        assert manifest_json["music_plan"]["validation_passed"] is False

        retry_resp = client.post(final_payload["retry_url"])
        assert retry_resp.status_code == 202
        assert retry_resp.json()["job_id"] == job_id

        for _ in range(300):
            retry_poll = client.get(status_url)
            if retry_poll.json()["status"] in ("completed", "validation_failed", "failed"):
                break
            time.sleep(0.1)


def test_sqlite_init_db_upgrades_legacy_schema_without_losing_rows(tmp_path: Path) -> None:
    import sqlite3
    from app.database.session import create_session_factory, init_db
    from app.database.repository import JobRepository

    legacy_db = tmp_path / "legacy.db"
    con = sqlite3.connect(legacy_db)
    con.execute(
        """
        CREATE TABLE music_jobs (
            job_id VARCHAR(64) PRIMARY KEY,
            idempotency_key VARCHAR(128) UNIQUE,
            request_hash VARCHAR(64) NOT NULL,
            prompt TEXT NOT NULL,
            requested_duration_s FLOAT NOT NULL,
            instrumental BOOLEAN NOT NULL,
            requested_bpm FLOAT,
            requested_key VARCHAR(64),
            callback_url TEXT,
            correlation_id VARCHAR(64) NOT NULL,
            music_plan_json JSON,
            status VARCHAR(24) NOT NULL,
            progress INTEGER NOT NULL,
            output_objects_json JSON,
            error_json JSON,
            callback_status VARCHAR(32),
            callback_attempts INTEGER NOT NULL,
            callback_last_error TEXT,
            worker_attempts INTEGER NOT NULL,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            completed_at DATETIME
        )
        """
    )
    con.execute(
        """
        INSERT INTO music_jobs (
            job_id, request_hash, prompt, requested_duration_s, instrumental, correlation_id,
            status, progress, callback_attempts, worker_attempts, created_at, updated_at
        ) VALUES (
            'legacy-1', 'abc', 'Happy piano', 30.0, 1, 'corr-legacy',
            'completed', 100, 0, 1, '2026-12-22 18:00:00', '2026-12-22 18:01:00'
        )
        """
    )
    con.commit()
    con.close()

    engine, factory = create_session_factory(f"sqlite:///{legacy_db.as_posix()}")
    init_db(engine)
    repo = JobRepository(factory)
    row = repo.get_job("legacy-1")
    assert row.job_id == "legacy-1"
    assert row.status == "completed"
    assert row.processing_status == "queued"
    assert row.validation_status == "pending"


def test_get_job_response_exposes_all_nine_validation_and_fidelity_fields_and_matches_manifest(tmp_path: Path) -> None:
    expected_nine = (
        "technical_validation_passed",
        "stem_separation_passed",
        "source_presence_passed",
        "prompt_fidelity_passed",
        "vocal_compliance_passed",
        "requested_instruments",
        "detected_instruments",
        "missing_required_instruments",
        "instrument_presence_checks",
    )
    cfg = _make_cfg(tmp_path)
    with TestClient(
        create_app(
            config=cfg,
            music_provider=MockMusicProvider(cfg),
            separation_provider=MockSeparationProvider(cfg),
        )
    ) as client:
        post = client.post(
            "/api/v1/music/jobs",
            json={
                "prompt": "Warm acoustic track with upright bass, piano, and soft drums, no vocals",
                "duration_seconds": 6.0,
            },
        )
        assert post.status_code == 202
        job_id = post.json()["job_id"]
        status_url = post.json()["status_url"]

        payload = None
        for _ in range(300):
            r = client.get(status_url)
            assert r.status_code == 200
            payload = r.json()
            if payload["status"] in ("completed", "validation_failed", "failed"):
                break
            time.sleep(0.1)

        assert payload is not None
        assert payload["status"] == "completed"
        manifest = client.get(f"/api/v1/jobs/{job_id}/files/manifest").json()

        for field_name in expected_nine:
            assert field_name in payload, f"Missing '{field_name}' in GET response"
            assert payload[field_name] == manifest[field_name]

        assert payload["technical_validation_passed"] is True
        assert payload["stem_separation_passed"] is True
        assert payload["source_presence_passed"] is True
        assert payload["prompt_fidelity_passed"] is True
        assert payload["vocal_compliance_passed"] is True
        assert set(["upright bass", "piano", "drums"]).issubset(set(payload["requested_instruments"]))
        assert set(["upright bass", "drums", "harmonic_group"]).issubset(set(payload["detected_instruments"]))
        assert "piano" not in payload["detected_instruments"]
        piano_chk = next(c for c in payload["instrument_presence_checks"] if c["instrument"] == "piano")
        assert piano_chk["harmonic_group_detected"] is True
        assert piano_chk["individual_instrument_verified"] is False
        assert piano_chk["status"] == "harmonic_group_detected_individual_unverified"
        assert piano_chk["confidence"] <= 0.50
        assert payload["missing_required_instruments"] == []
        assert len(payload["instrument_presence_checks"]) >= 3
