"""Tests for project-root .env loading, startup validation, and credential safety."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.config import PROJECT_ROOT, AppConfig, ConfigurationError
from app.engine.music_generator import create_music_provider
from phase0.generate_music import load_phase0_env, validate_phase0_credentials
from phase0.main import validate_phase0_startup


def test_env_loaded_from_project_root_regardless_of_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_MUSIC_MODEL", raising=False)

    cfg = AppConfig.from_env()
    assert cfg.loaded_env_path == PROJECT_ROOT / ".env"
    assert cfg.music_provider == "elevenlabs"
    assert cfg.separation_provider == "spleeter"
    assert cfg.elevenlabs_music_model == "music_v2_5"
    assert cfg.allow_mock_fallback is False
    assert cfg.default_sample_rate == 48000
    assert cfg.default_target_lufs == -16.0
    assert cfg.max_true_peak_dbtp == -1.0
    assert Path(cfg.spleeter_python).exists()
    assert ".venv_spleeter" in cfg.spleeter_python


def test_missing_key_fails_safely_without_mock_fallback_or_secret_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ELEVENLABS_API_KEY", "")
    monkeypatch.setenv("ALLOW_MOCK_FALLBACK", "true")

    cfg = AppConfig.from_env()
    with pytest.raises(ConfigurationError) as exc_info:
        cfg.validate_startup()
    assert "ELEVENLABS_API_KEY" in str(exc_info.value)

    # Even if ALLOW_MOCK_FALLBACK=true is forced, never silently switch to MockMusicProvider
    with pytest.raises(ConfigurationError):
        create_music_provider(cfg)

    with pytest.raises(EnvironmentError) as p0_exc:
        validate_phase0_startup(use_mock=False)
    assert "ELEVENLABS_API_KEY" in str(p0_exc.value)


def test_phase0_and_phase1_share_same_api_key_and_never_expose_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_token = "test-secret-do-not-print-987654"
    temp_env = tmp_path / ".env"
    temp_env.write_text(f"ELEVENLABS_API_KEY={secret_token}\nMUSIC_PROVIDER=elevenlabs\n", encoding="utf-8")

    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    load_phase0_env(temp_env)
    p0_key = validate_phase0_credentials()
    cfg = AppConfig.from_env(temp_env)
    cfg.validate_startup()

    assert p0_key == cfg.elevenlabs_api_key == secret_token
    summary = cfg.safe_summary()
    assert summary["elevenlabs_api_key_configured"] is True
    assert secret_token not in repr(cfg)
    assert secret_token not in str(summary)
