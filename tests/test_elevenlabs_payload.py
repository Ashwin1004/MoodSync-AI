"""Tests verifying ElevenLabs request payload construction against SDK schemas."""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pytest
import soundfile as sf
from elevenlabs.types import CompositionPlan, MusicPrompt

from app.config import AppConfig
from app.engine.audio_validator import AudioValidator
from app.planner import MusicPlanner
from app.providers.base import MusicGenerationRequest
from app.providers.elevenlabs_provider import ElevenLabsMusicProvider, ElevenLabsSeparationProvider
from app.storage.local_storage import LocalStorage


def test_composition_plan_v2_5_omits_force_instrumental_and_validates() -> None:
    cfg = AppConfig(
        music_provider="elevenlabs",
        elevenlabs_api_key="dummy-test-key",
        elevenlabs_music_model="music_v2_5",
    )
    provider = ElevenLabsMusicProvider(cfg)
    planner = MusicPlanner()
    # Long-form (>45s, chunks >= 10s) uses ElevenLabs CompositionPlan schema without force_instrumental
    plan = planner.create_plan("warm cinematic piano music", duration_s=60.0)
    req = planner.to_generation_request(plan)

    payload, _ = provider._build_payload(req)
    assert "composition_plan" in payload
    assert "prompt" not in payload
    assert "force_instrumental" not in payload
    assert "respect_sections_durations" not in payload

    validated = CompositionPlan.model_validate(payload["composition_plan"])
    assert len(validated.chunks) == len(plan.sections)
    assert sum(c.duration_ms for c in validated.chunks) == 60000


def test_composition_plan_v1_uses_music_prompt_schema_without_force_instrumental() -> None:
    cfg = AppConfig(
        music_provider="elevenlabs",
        elevenlabs_api_key="dummy-test-key",
        elevenlabs_music_model="music_v1",
    )
    provider = ElevenLabsMusicProvider(cfg)
    planner = MusicPlanner()
    plan = planner.create_plan("warm cinematic piano music", duration_s=60.0)
    req = planner.to_generation_request(plan)

    payload, _ = provider._build_payload(req)
    assert "composition_plan" in payload
    assert "force_instrumental" not in payload
    assert payload["respect_sections_durations"] is True

    validated = MusicPrompt.model_validate(payload["composition_plan"])
    assert len(validated.sections) == len(plan.sections)
    assert sum(s.duration_ms for s in validated.sections) == 60000


def test_prompt_mode_includes_force_instrumental_without_composition_plan() -> None:
    cfg = AppConfig(
        music_provider="elevenlabs",
        elevenlabs_api_key="dummy-test-key",
        elevenlabs_music_model="music_v2_5",
    )
    provider = ElevenLabsMusicProvider(cfg)
    req = MusicGenerationRequest(prompt="calm ambient piano", duration_s=30.0)

    payload, _ = provider._build_payload(req)
    assert "prompt" in payload
    assert "composition_plan" not in payload
    assert payload["force_instrumental"] is True
    assert payload["music_length_ms"] == 30000


def test_short_30s_multi_instrument_uses_unified_prompt_and_bass_role_guidance() -> None:
    cfg = AppConfig(
        music_provider="elevenlabs",
        elevenlabs_api_key="dummy-test-key",
        elevenlabs_music_model="music_v2_5",
    )
    planner = MusicPlanner()
    prompt = (
        "Create an original cheerful acoustic instrumental featuring clearly audible acoustic guitar, "
        "piano, a prominent warm upright bass playing a distinct rhythmic bassline, and soft percussion. No vocals."
    )
    plan = planner.create_plan(prompt, duration_s=30.0)
    assert "upright bass" in plan.sections[0].instruments
    assert "immediate musical entry at 0.0s" in plan.provider_prompt.lower()
    assert "40-120 hz" in plan.provider_prompt.lower()
    assert "continuous, clearly articulated rhythmic bassline" in plan.provider_prompt.lower()

    provider = ElevenLabsMusicProvider(cfg)
    req = planner.to_generation_request(plan)
    payload, warnings = provider._build_payload(req)
    assert "prompt" in payload
    assert "composition_plan" not in payload
    assert payload["force_instrumental"] is True
    assert payload["music_length_ms"] == 30000
    assert any("unified prompt mode" in w.lower() for w in warnings)


def test_spleeter_preserved_as_default_separation_provider(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("SEPARATION_PROVIDER", raising=False)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "dummy-test-key")
    fake_env = tmp_path / ".env"
    fake_env.write_text("ELEVENLABS_API_KEY=dummy-test-key\n", encoding="utf-8")
    cfg = AppConfig.from_env(fake_env)
    assert cfg.separation_provider == "spleeter"
    assert cfg.spleeter_model == "spleeter:4stems"
    assert cfg.elevenlabs_stem_variation == "six_stems_v1"


def test_elevenlabs_six_stems_v1_response_stores_separate_bass_guitar_piano(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    sr = 48000
    dur = 3.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)

    # Use real audio slice from outputs/lofi_live when present for bass/drums reference, or clean waves
    ref_mix = Path("outputs/lofi_live/mix.wav")
    if ref_mix.exists():
        real_arr, _ = sf.read(str(ref_mix), frames=n, dtype="float32", always_2d=True)
        mix_ref = real_arr if len(real_arr) == n else np.column_stack([0.2 * np.sin(2 * np.pi * 80.0 * t)] * 2).astype(np.float32)
    else:
        mix_ref = np.column_stack([0.2 * np.sin(2 * np.pi * 80.0 * t)] * 2).astype(np.float32)

    bass_wave = np.column_stack([0.22 * np.sin(2 * np.pi * 65.0 * t)] * 2).astype(np.float32)
    drum_wave = np.column_stack([0.16 * np.sin(2 * np.pi * 160.0 * t) * np.exp(-25.0 * np.mod(t, 0.5))] * 2).astype(np.float32)
    guitar_wave = np.column_stack([0.12 * np.sin(2 * np.pi * 330.0 * t)] * 2).astype(np.float32)
    piano_wave = np.column_stack([0.12 * np.sin(2 * np.pi * 523.25 * t)] * 2).astype(np.float32)
    other_wave = np.column_stack([0.04 * np.sin(2 * np.pi * 784.0 * t)] * 2).astype(np.float32)
    vocals_wave = np.zeros_like(bass_wave)

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        for stem_name, arr in (
            ("bass", bass_wave),
            ("drums", drum_wave),
            ("guitar", guitar_wave),
            ("piano", piano_wave),
            ("other", other_wave),
            ("vocals", vocals_wave),
        ):
            tmp_wav = tmp_path / f"{stem_name}_src.wav"
            sf.write(str(tmp_wav), arr, sr, subtype="PCM_16")
            zf.write(str(tmp_wav), arcname=f"{stem_name}.wav")

    captured: dict = {}

    class DummyClient:
        def __init__(self, timeout: float):
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, params=None, files=None, data=None):
            captured["url"] = url
            captured["params"] = params
            captured["data"] = data
            return httpx.Response(200, content=zip_buf.getvalue())

    monkeypatch.setattr(httpx, "Client", DummyClient)

    cfg = AppConfig(
        music_provider="elevenlabs",
        separation_provider="elevenlabs",
        elevenlabs_api_key="dummy-test-key",
        elevenlabs_stem_variation="six_stems_v1",
        elevenlabs_stem_output_format="mp3_44100_128",
        default_output_dir=tmp_path,
    )
    input_wav = tmp_path / "input.wav"
    total_mix = bass_wave + drum_wave + guitar_wave + piano_wave + other_wave
    sf.write(str(input_wav), total_mix, sr, subtype="PCM_24")

    sep_out = ElevenLabsSeparationProvider(cfg).separate(input_wav, tmp_path / "stems", target_sample_rate=sr)
    assert captured["url"].endswith("/v1/music/stem-separation")
    assert captured["params"] == {"output_format": "mp3_44100_128"}
    assert captured["data"] == {"stem_variation_id": "six_stems_v1"}
    assert set(["drums", "bass", "guitar", "piano", "harmony"]).issubset(set(sep_out.stems.keys()))

    # Verify sum reconstruction matches total_mix without double-counting guitar or piano in harmony
    mix_out = tmp_path / "mix.wav"
    mp3_out = tmp_path / "mix.mp3"
    sf.write(str(mix_out), total_mix, sr, subtype="PCM_24")
    sf.write(str(mp3_out), total_mix, sr)

    rep = AudioValidator().validate(
        mix_wav_path=mix_out,
        mix_mp3_path=mp3_out,
        stems=sep_out.stems,
        stem_gains={k: 1.0 for k in sep_out.stems},
        requested_duration_s=dur,
        loudness_tolerance_lu=20.0,
        required_instruments=["upright bass", "acoustic guitar", "piano", "drums"],
        optional_instruments=[],
    )
    assert rep.checks["stem_sum_matches_mix"] is True
    assert rep.stem_separation_passed is True
    assert rep.prompt_fidelity_passed is True
    assert set(["upright bass", "acoustic guitar", "piano", "drums"]).issubset(set(rep.detected_instruments))
    piano_chk = next(c for c in rep.instrument_presence_checks if c["instrument"] == "piano")
    assert piano_chk["verification_level"] == "dedicated_six_stem_source"
    assert piano_chk["individual_instrument_verified"] is True

    # Storage persists bass, guitar, and piano separately and exposes downloadable URLs
    stored = LocalStorage(cfg).upload_job_artifacts("six-stem-test", {"mix_wav": mix_out, **sep_out.stems})
    assert "guitar" in stored["objects"] and "piano" in stored["objects"] and "bass" in stored["objects"]
    urls = LocalStorage(cfg).generate_download_urls("six-stem-test", stored["objects"])
    assert "guitar" in urls and "piano" in urls and "bass" in urls
    assert mix_ref.shape[1] == 2
