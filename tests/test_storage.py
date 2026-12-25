"""Local filesystem storage and path-traversal safety tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import AppConfig, StorageError, ValidationError
from app.storage.local_storage import LocalStorage


def test_local_storage_saves_artifacts_and_generates_urls(tmp_path: Path) -> None:
    cfg = AppConfig(default_output_dir=tmp_path)
    storage = LocalStorage(cfg)
    assert storage.health_check() is True

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    artifacts = {}
    for name, fname in (
        ("mix_wav", "mix.wav"),
        ("mix_mp3", "mix.mp3"),
        ("drums", "drums.wav"),
        ("bass", "bass.wav"),
        ("harmony", "harmony.wav"),
        ("vocals_residual", "vocals_residual.wav"),
        ("manifest", "music_manifest.json"),
    ):
        p = src_dir / fname
        p.write_bytes(f"data-{name}".encode("utf-8"))
        artifacts[name] = p

    saved = storage.upload_job_artifacts("job-123", artifacts)
    assert saved["storage_type"] == "local"
    assert saved["objects"]["mix_wav"] == "mix.wav"
    assert saved["objects"]["drums"] == "stems/drums.wav"
    assert saved["objects"]["vocals_residual"] == "stems/vocals_residual.wav"
    assert saved["objects"]["manifest"] == "music_manifest.json"

    urls = storage.generate_download_urls("job-123", saved["objects"], base_url="http://127.0.0.1:8000")
    assert urls["mix_wav"] == "http://127.0.0.1:8000/api/v1/jobs/job-123/files/mix_wav"
    assert urls["drums"] == "http://127.0.0.1:8000/api/v1/jobs/job-123/files/drums"

    resolved_path, media_type, dl_name = storage.resolve_download_file("job-123", "drums", saved["objects"])
    assert resolved_path.read_bytes() == b"data-drums"
    assert media_type == "audio/wav"
    assert dl_name == "drums.wav"


def test_local_storage_blocks_path_traversal_and_missing_files(tmp_path: Path) -> None:
    cfg = AppConfig(default_output_dir=tmp_path)
    storage = LocalStorage(cfg)

    with pytest.raises(ValidationError) as exc_info:
        storage.resolve_download_file("job-1", "../secret", {"mix_wav": "mix.wav"})
    assert exc_info.value.http_status == 400

    with pytest.raises(ValidationError) as unsafe_key:
        storage.resolve_download_file("job-1", "mix_wav", {"mix_wav": "../../etc/passwd"})
    assert unsafe_key.value.code == "PATH_TRAVERSAL_BLOCKED"

    with pytest.raises(StorageError):
        storage.upload_job_artifacts("job-2", {"mix_wav": tmp_path / "does_not_exist.wav"})
