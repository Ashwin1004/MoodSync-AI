"""Phase 1 unit and integration tests using zero-API-key mock providers."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf

from app.config import AppConfig, ConfigurationError
from app.engine.audio_processor import AudioProcessor
from app.engine.duration_manager import DurationManager
from app.engine.loudness_manager import LoudnessManager
from app.engine.mixer import StemMixer
from app.main import MoodSyncPipeline
from app.providers.base import MusicGenerationRequest, SectionSpec
from app.providers.mock_provider import MockMusicProvider, MockSeparationProvider


def _mock_config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        music_provider="mock",
        separation_provider="mock",
        default_sample_rate=48000,
        default_target_lufs=-16.0,
        max_true_peak_dbtp=-1.0,
        loudness_tolerance_lu=1.0,
        duration_tolerance_s=0.05,
        default_output_dir=tmp_path,
    )


def test_missing_api_key_raises_configuration_error(tmp_path: Path) -> None:
    cfg = AppConfig(music_provider="elevenlabs", elevenlabs_api_key="", default_output_dir=tmp_path)
    try:
        MoodSyncPipeline(config=cfg)
        assert False, "Expected ConfigurationError when ELEVENLABS_API_KEY is missing"
    except ConfigurationError:
        pass


def test_duration_manager_exact_length_and_smooth_ending(tmp_path: Path) -> None:
    sr = 48000
    t = np.linspace(0.0, 12.0, 12 * sr, endpoint=False)
    tone = 0.4 * np.sin(2 * np.pi * 220.0 * t)
    stereo = np.column_stack([tone, tone]).astype(np.float32)

    raw_stems = {}
    for name in ("drums", "bass", "harmony"):
        p = tmp_path / "raw" / f"{name}.wav"
        p.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(p), stereo, sr, subtype="PCM_24")
        raw_stems[name] = p

    dm = DurationManager()
    res = dm.process_stems_to_duration(
        stems=raw_stems,
        output_dir=tmp_path / "proc",
        requested_duration_s=10.0,
        tempo_bpm=120.0,
        sample_rate=sr,
    )
    assert abs(res.actual_duration_s - 10.0) <= 0.001
    for name, p in res.stems.items():
        arr, got_sr = sf.read(str(p), dtype="float64", always_2d=True)
        assert got_sr == sr
        assert len(arr) == 10 * sr
        # Musical fade-out: final 50ms RMS must be far quieter than mid-track RMS
        mid_rms = np.sqrt(np.mean(arr[4 * sr : 5 * sr] ** 2))
        end_rms = np.sqrt(np.mean(arr[-int(0.05 * sr) :] ** 2))
        assert end_rms < mid_rms * 0.05


def test_end_to_end_pipeline_with_mock_providers(tmp_path: Path) -> None:
    cfg = _mock_config(tmp_path)
    pipeline = MoodSyncPipeline(
        config=cfg,
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    res = pipeline.run(
        prompt="warm cinematic piano music",
        duration_s=12.0,
        output_dir=tmp_path / "pkg",
        stem_gains={"drums": 0.9, "bass": 1.0, "harmony": 1.1},
    )

    assert res.mix_wav_path.exists()
    assert res.mix_mp3_path.exists()
    assert res.manifest_path.exists()
    assert set(res.stems.keys()) == {"drums", "bass", "harmony"}
    for stem_path in res.stems.values():
        assert stem_path.exists()

    report = res.validation_report
    assert report.passed, f"Validation failed: {report.checks}, warnings={report.warnings}"
    assert report.max_duration_error_s <= 0.05
    assert report.sample_rate == 48000
    assert -17.0 <= report.integrated_lufs <= -15.0
    assert report.true_peak_dbtp <= -1.0
    assert report.clipped_samples == 0
    assert report.reconstruction_metrics["snr_db"] >= 40.0

    manifest = json.loads(res.manifest_path.read_text(encoding="utf-8"))
    assert manifest["stem_gains"] == {"drums": 0.9, "bass": 1.0, "harmony": 1.1}
    assert manifest["ai_generated"] is False
    assert manifest["validation_passed"] is True
    assert manifest["processing_status"] == "completed"
    assert manifest["validation_status"] == "passed"
    assert manifest["music_plan"]["validation_passed"] == manifest["validation_passed"]
    assert manifest["tempo"]["verified"] == manifest["music_plan"]["tempo_verified"]
    assert manifest["key"]["verified"] == manifest["music_plan"]["key_verified"]
    assert manifest["instrumental_validation"]["human_listening_verified"] is False
    assert manifest["instrumental_validation"]["verification_scope"] == "automated_acoustic_only"
    assert "cannot substitute" in manifest["instrumental_validation"]["limitation_note"]
    assert len(manifest["beat_times_s"]) > 5
    assert len(manifest["bar_times_s"]) >= 2


def test_loopable_and_voiceover_ducking(tmp_path: Path) -> None:
    cfg = _mock_config(tmp_path)
    sr = 48000
    narr_t = np.linspace(0.0, 10.0, 10 * sr, endpoint=False)
    narr = np.zeros_like(narr_t)
    narr[2 * sr : 5 * sr] = 0.25 * np.sin(2 * np.pi * 240.0 * narr_t[2 * sr : 5 * sr])
    narr_path = tmp_path / "narration.wav"
    sf.write(str(narr_path), np.column_stack([narr, narr]).astype(np.float32), sr)

    pipeline = MoodSyncPipeline(
        config=cfg,
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    res = pipeline.run(
        prompt="uplifting corporate acoustic music",
        duration_s=10.0,
        output_dir=tmp_path / "duck_pkg",
        loopable=True,
        narration_path=narr_path,
    )
    assert res.ducked_mix_path is not None and res.ducked_mix_path.exists()
    orig_mix, _ = sf.read(str(res.mix_wav_path), dtype="float64")
    ducked_mix, _ = sf.read(str(res.ducked_mix_path), dtype="float64")
    # During speech window (2.5s - 4.5s), ducked RMS should be ~8-15 dB lower than unducked mix
    s0, s1 = int(2.5 * sr), int(4.5 * sr)
    orig_rms = np.sqrt(np.mean(orig_mix[s0:s1] ** 2))
    duck_rms = np.sqrt(np.mean(ducked_mix[s0:s1] ** 2))
    drop_db = 20.0 * np.log10((orig_rms + 1e-12) / (duck_rms + 1e-12))
    assert 8.0 <= drop_db <= 15.0


def test_silent_stem_distinguishes_absent_instrument_from_separation_failure(tmp_path: Path) -> None:
    from app.engine.audio_validator import AudioValidator

    sr = 48000
    dur = 6.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False)
    validator = AudioValidator()

    # Case A: Smooth piano/pad + bass (no drums in mix), silent drums stem -> absent instrument warning, passes
    bass_arr = np.column_stack([0.08 * np.sin(2 * np.pi * 65.4 * t)] * 2).astype(np.float32)
    harm_arr = np.column_stack([0.12 * np.sin(2 * np.pi * 261.6 * t)] * 2).astype(np.float32)
    silent_drums = np.zeros((n, 2), dtype=np.float32)
    mix_a = bass_arr + harm_arr

    dir_a = tmp_path / "case_a"
    dir_a.mkdir()
    sf.write(str(dir_a / "mix.wav"), mix_a, sr, subtype="PCM_24")
    sf.write(str(dir_a / "mix.mp3"), mix_a, sr)
    sf.write(str(dir_a / "drums.wav"), silent_drums, sr, subtype="PCM_24")
    sf.write(str(dir_a / "bass.wav"), bass_arr, sr, subtype="PCM_24")
    sf.write(str(dir_a / "harmony.wav"), harm_arr, sr, subtype="PCM_24")

    rep_a = validator.validate(
        mix_wav_path=dir_a / "mix.wav",
        mix_mp3_path=dir_a / "mix.mp3",
        stems={"drums": dir_a / "drums.wav", "bass": dir_a / "bass.wav", "harmony": dir_a / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        target_lufs=-16.0,
        loudness_tolerance_lu=10.0,
    )
    assert rep_a.stem_metrics["drums"]["is_silent"] is True
    assert rep_a.stem_metrics["drums"]["status"] == "instrument_absent_in_source"
    assert rep_a.checks["no_stem_separation_failure"] is True
    assert any("below -60" in w.lower() or "< -60" in w.lower() for w in rep_a.warnings)

    # Case B: Strong percussive transients in mix, but drums stem is silent -> separation_failure
    rng = np.random.default_rng(7)
    perc_hits = 0.5 * rng.standard_normal(n) * np.exp(-30.0 * np.mod(t, 0.5))
    mix_b = mix_a + np.column_stack([perc_hits, perc_hits]).astype(np.float32)
    dir_b = tmp_path / "case_b"
    dir_b.mkdir()
    sf.write(str(dir_b / "mix.wav"), mix_b, sr, subtype="PCM_24")
    sf.write(str(dir_b / "mix.mp3"), mix_b, sr)
    sf.write(str(dir_b / "drums.wav"), silent_drums, sr, subtype="PCM_24")
    sf.write(str(dir_b / "bass.wav"), bass_arr, sr, subtype="PCM_24")
    sf.write(str(dir_b / "harmony.wav"), harm_arr, sr, subtype="PCM_24")

    rep_b = validator.validate(
        mix_wav_path=dir_b / "mix.wav",
        mix_mp3_path=dir_b / "mix.mp3",
        stems={"drums": dir_b / "drums.wav", "bass": dir_b / "bass.wav", "harmony": dir_b / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        target_lufs=-16.0,
        loudness_tolerance_lu=10.0,
    )
    assert rep_b.stem_metrics["drums"]["status"] == "separation_failure"
    assert rep_b.checks["no_stem_separation_failure"] is False
    assert rep_b.passed is False


def test_user_tempo_and_key_not_marked_verified_when_unmatched(tmp_path: Path) -> None:
    cfg = _mock_config(tmp_path)
    pipeline = MoodSyncPipeline(
        config=cfg,
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    # Generate at 110 BPM / C major, then verify manifest honesty via ManifestGenerator when requested differs
    res = pipeline.run(
        prompt="warm piano music at 120 bpm in C major",
        duration_s=10.0,
        output_dir=tmp_path / "verify_pkg",
    )
    manifest = json.loads(res.manifest_path.read_text(encoding="utf-8"))
    assert manifest["tempo"]["requested_bpm"] == 120.0
    assert manifest["key"]["requested"] == "C major"

    from app.engine.manifest_generator import ManifestGenerator
    from app.engine.audio_validator import AudioValidationReport
    from app.engine.duration_manager import DurationProcessResult
    from app.engine.loudness_manager import LoudnessResult
    from app.providers.base import GeneratedAudioAsset, SeparationOutput

    fake_val = AudioValidationReport(
        passed=True,
        checks={"ok": True},
        requested_duration_s=10.0,
        mix_duration_s=10.0,
        max_duration_error_s=0.0,
        sample_rate=48000,
        integrated_lufs=-16.0,
        true_peak_dbtp=-2.0,
        clipped_samples=0,
        reconstruction_metrics={"rmse": 0.0, "snr_db": 100.0, "max_abs_error": 0.0},
        stem_metrics={},
        measured_tempo_bpm=88.0,
        measured_key_estimate="F# minor",
    )
    m_path = tmp_path / "mismatched_manifest.json"
    initial_plan = {
        "tempo_bpm": 128.0,
        "tempo_source": "user",
        "tempo_verified": True,
        "key": "C major",
        "key_source": "user",
        "key_verified": True,
    }
    ManifestGenerator().generate_manifest(
        output_path=m_path,
        prompt="test",
        provider_prompt="test",
        requested_duration_s=10.0,
        generation_asset=GeneratedAudioAsset(tmp_path / "a.wav", "mock", "m", 48000, 10.0, 0.1, 0.0, {}),
        separation_output=SeparationOutput({}, "mock", "m", 48000, 10.0, 0.1, 0.0, {}),
        duration_result=DurationProcessResult({}, 10.0, 10.0, 48000, 480000, [], [], "fade", 8.0, []),
        loudness_result=LoudnessResult(tmp_path / "a.wav", tmp_path / "a.mp3", {"drums": 1.0}, -16.0, -2.0, -16.0, -1.0, 0.0, False, []),
        validation_report=fake_val,
        processing_steps=[],
        sections=[],
        planned_tempo_bpm=128.0,
        planned_key="C major",
        tempo_source="user",
        key_source="user",
        music_plan=initial_plan,
    )
    m_data = json.loads(m_path.read_text(encoding="utf-8"))
    assert m_data["tempo"]["requested_bpm"] == 128.0
    assert m_data["tempo"]["measured_bpm"] == 88.0
    assert m_data["tempo"]["verified"] is False
    assert m_data["music_plan"]["tempo_verified"] is False
    assert m_data["key"]["requested"] == "C major"
    assert m_data["key"]["measured_estimate"] == "F# minor"
    assert m_data["key"]["verified"] is False
    assert m_data["music_plan"]["key_verified"] is False

    # Matching measured values must update music_plan verification fields to True as well
    matched_val = AudioValidationReport(
        passed=True,
        checks={"ok": True},
        requested_duration_s=10.0,
        mix_duration_s=10.0,
        max_duration_error_s=0.0,
        sample_rate=48000,
        integrated_lufs=-16.0,
        true_peak_dbtp=-2.0,
        clipped_samples=0,
        reconstruction_metrics={"rmse": 0.0, "snr_db": 100.0, "max_abs_error": 0.0},
        stem_metrics={},
        measured_tempo_bpm=127.5,
        measured_key_estimate="C major",
    )
    m_matched_path = tmp_path / "matched_manifest.json"
    ManifestGenerator().generate_manifest(
        output_path=m_matched_path,
        prompt="test",
        provider_prompt="test",
        requested_duration_s=10.0,
        generation_asset=GeneratedAudioAsset(tmp_path / "a.wav", "mock", "m", 48000, 10.0, 0.1, 0.0, {}),
        separation_output=SeparationOutput({}, "mock", "m", 48000, 10.0, 0.1, 0.0, {}),
        duration_result=DurationProcessResult({}, 10.0, 10.0, 48000, 480000, [], [], "fade", 8.0, []),
        loudness_result=LoudnessResult(tmp_path / "a.wav", tmp_path / "a.mp3", {"drums": 1.0}, -16.0, -2.0, -16.0, -1.0, 0.0, False, []),
        validation_report=matched_val,
        processing_steps=[],
        sections=[],
        planned_tempo_bpm=128.0,
        planned_key="C major",
        tempo_source="planner_inferred",
        key_source="planner_inferred",
        music_plan={"tempo_verified": False, "key_verified": False},
    )
    m_matched = json.loads(m_matched_path.read_text(encoding="utf-8"))
    assert m_matched["tempo"]["verified"] is True
    assert m_matched["music_plan"]["tempo_verified"] is True
    assert m_matched["key"]["verified"] is True
    assert m_matched["music_plan"]["key_verified"] is True


def test_instrumental_validation_flags_vocal_band_energy(tmp_path: Path) -> None:
    from app.engine.audio_validator import AudioValidator

    sr = 48000
    n = sr * 4
    t = np.linspace(0.0, 4.0, n, endpoint=False)
    tone = np.column_stack([0.1 * np.sin(2 * np.pi * 440.0 * t)] * 2).astype(np.float32)
    sf.write(str(tmp_path / "mix.wav"), tone, sr, subtype="PCM_24")
    sf.write(str(tmp_path / "mix.mp3"), tone, sr)
    for s in ("drums", "bass", "harmony"):
        sf.write(str(tmp_path / f"{s}.wav"), tone / 3.0, sr, subtype="PCM_24")

    rep = AudioValidator().validate(
        mix_wav_path=tmp_path / "mix.wav",
        mix_mp3_path=tmp_path / "mix.mp3",
        stems={"drums": tmp_path / "drums.wav", "bass": tmp_path / "bass.wav", "harmony": tmp_path / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=4.0,
        loudness_tolerance_lu=15.0,
        separation_metadata={"vocal_mask_residual_dbfs": -16.0, "vocal_mask_speech_band_ratio": 0.82},
        generation_metadata={"force_instrumental_api_flag_used": False},
    )
    assert rep.checks["no_unintended_vocals_detected"] is False
    assert rep.instrumental_check["status"] == "possible_unintended_vocals_detected"
    assert rep.instrumental_check["acoustic_check_passed"] is False
    assert rep.instrumental_check["human_listening_verified"] is False
    assert rep.instrumental_check["verification_scope"] == "automated_acoustic_only"
    assert any("force_instrumental=true" in w for w in rep.warnings)

    # Clean vocal mask passes acoustic check while still never claiming human listening verification
    rep_clean = AudioValidator().validate(
        mix_wav_path=tmp_path / "mix.wav",
        mix_mp3_path=tmp_path / "mix.mp3",
        stems={"drums": tmp_path / "drums.wav", "bass": tmp_path / "bass.wav", "harmony": tmp_path / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=4.0,
        loudness_tolerance_lu=15.0,
        separation_metadata={"vocal_mask_residual_dbfs": -92.0, "vocal_mask_speech_band_ratio": 0.25},
        generation_metadata={"force_instrumental_api_flag_used": True},
    )
    assert rep_clean.checks["no_unintended_vocals_detected"] is True
    assert rep_clean.instrumental_check["status"] == "clean_low_vocal_mask_energy"
    assert rep_clean.instrumental_check["acoustic_check_passed"] is True
    assert rep_clean.instrumental_check["human_listening_verified"] is False
    assert "cannot substitute" in rep_clean.instrumental_check["limitation_note"]


def test_silent_vs_active_bass_stem_and_manifest_validation_sync(tmp_path: Path) -> None:
    from app.engine.audio_validator import AudioValidator
    from app.engine.duration_manager import DurationProcessResult
    from app.engine.loudness_manager import LoudnessResult
    from app.engine.manifest_generator import ManifestGenerator
    from app.providers.base import GeneratedAudioAsset, SeparationOutput

    sr = 48000
    dur = 6.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False)
    bass_arr = np.column_stack([0.16 * np.sin(2 * np.pi * 65.4 * t)] * 2).astype(np.float32)
    harm_arr = np.column_stack([0.12 * np.sin(2 * np.pi * 261.6 * t)] * 2).astype(np.float32)
    drums_arr = np.column_stack([0.05 * np.sin(2 * np.pi * 120.0 * t) * np.exp(-20.0 * np.mod(t, 0.5))] * 2).astype(
        np.float32
    )
    silent_bass = np.zeros((n, 2), dtype=np.float32)
    mix_arr = drums_arr + bass_arr + harm_arr

    validator = AudioValidator()

    # 1. Silent bass stem despite active low-bass energy in mix -> separation_failure + validation_errors
    fail_dir = tmp_path / "bass_fail"
    fail_dir.mkdir()
    sf.write(str(fail_dir / "mix.wav"), mix_arr, sr, subtype="PCM_24")
    sf.write(str(fail_dir / "mix.mp3"), mix_arr, sr)
    sf.write(str(fail_dir / "drums.wav"), drums_arr, sr, subtype="PCM_24")
    sf.write(str(fail_dir / "bass.wav"), silent_bass, sr, subtype="PCM_24")
    sf.write(str(fail_dir / "harmony.wav"), harm_arr, sr, subtype="PCM_24")

    rep_fail = validator.validate(
        mix_wav_path=fail_dir / "mix.wav",
        mix_mp3_path=fail_dir / "mix.mp3",
        stems={"drums": fail_dir / "drums.wav", "bass": fail_dir / "bass.wav", "harmony": fail_dir / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=15.0,
    )
    assert rep_fail.stem_metrics["bass"]["is_silent"] is True
    assert rep_fail.stem_metrics["bass"]["status"] == "separation_failure"
    assert rep_fail.checks["no_stem_separation_failure"] is False
    assert rep_fail.passed is False
    assert any("bass" in err.lower() and "separation failure" in err.lower() for err in rep_fail.validation_errors)

    # Manifest sync must propagate validation_passed=False into music_plan
    m_fail_path = fail_dir / "music_manifest.json"
    ManifestGenerator().generate_manifest(
        output_path=m_fail_path,
        prompt="test",
        provider_prompt="test",
        requested_duration_s=dur,
        generation_asset=GeneratedAudioAsset(fail_dir / "mix.wav", "mock", "m", sr, dur, 0.1, 0.0, {}),
        separation_output=SeparationOutput({}, "mock", "m", sr, dur, 0.1, 0.0, {}),
        duration_result=DurationProcessResult({}, dur, dur, sr, n, [], [], "fade", 4.5, []),
        loudness_result=LoudnessResult(
            fail_dir / "mix.wav", fail_dir / "mix.mp3", {"drums": 1.0, "bass": 1.0, "harmony": 1.0}, -16.0, -2.0, -16.0, -1.0, 0.0, False, []
        ),
        validation_report=rep_fail,
        processing_steps=["audio_validation"],
        sections=[],
        planned_tempo_bpm=None,
        planned_key=None,
        music_plan={"validation_passed": True, "validation_errors": [], "tempo_verified": False, "key_verified": False},
    )
    m_fail = json.loads(m_fail_path.read_text(encoding="utf-8"))
    assert m_fail["validation_passed"] is False
    assert m_fail["validation_status"] == "failed"
    assert m_fail["processing_status"] == "completed"
    assert m_fail["music_plan"]["validation_passed"] is False
    assert len(m_fail["validation_errors"]) >= 1
    assert m_fail["music_plan"]["validation_errors"] == m_fail["validation_errors"]

    # 2. Valid active bass stem -> status == "active", passes validation
    ok_dir = tmp_path / "bass_ok"
    ok_dir.mkdir()
    sf.write(str(ok_dir / "mix.wav"), mix_arr, sr, subtype="PCM_24")
    sf.write(str(ok_dir / "mix.mp3"), mix_arr, sr)
    sf.write(str(ok_dir / "drums.wav"), drums_arr, sr, subtype="PCM_24")
    sf.write(str(ok_dir / "bass.wav"), bass_arr, sr, subtype="PCM_24")
    sf.write(str(ok_dir / "harmony.wav"), harm_arr, sr, subtype="PCM_24")

    rep_ok = validator.validate(
        mix_wav_path=ok_dir / "mix.wav",
        mix_mp3_path=ok_dir / "mix.mp3",
        stems={"drums": ok_dir / "drums.wav", "bass": ok_dir / "bass.wav", "harmony": ok_dir / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=15.0,
    )
    assert rep_ok.stem_metrics["bass"]["is_silent"] is False
    assert rep_ok.stem_metrics["bass"]["status"] == "active"
    assert rep_ok.checks["no_stem_separation_failure"] is True
    assert rep_ok.passed is True


def test_spleeter_missing_bass_stem_mapping_raises_clear_provider_error(
    tmp_path: Path, monkeypatch
) -> None:
    import subprocess
    from app.config import ProviderError
    from app.providers.separation_provider import SpleeterSeparationProvider

    sr = 48000
    src = tmp_path / "input.wav"
    audio = np.zeros((sr * 2, 2), dtype=np.float32)
    sf.write(str(src), audio, sr, subtype="PCM_24")

    def fake_run(cmd, capture_output, text, env):
        out_dir = Path(cmd[cmd.index("--output-dir") + 1])
        # Simulate incorrect/incomplete Spleeter output where drums.wav exists but bass.wav is missing
        sf.write(str(out_dir / "drums.wav"), audio, 44100, subtype="PCM_24")
        sf.write(str(out_dir / "other.wav"), audio, 44100, subtype="PCM_24")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    cfg = _mock_config(tmp_path)
    cfg.separation_provider = "spleeter"
    provider = SpleeterSeparationProvider(cfg)

    try:
        provider.separate(src, tmp_path / "stems", target_sample_rate=sr)
        assert False, "Expected ProviderError when bass.wav is missing from Spleeter output"
    except ProviderError as exc:
        assert exc.code == "SEPARATION_FAILED"
        assert exc.retryable is True
        assert "bass.wav" in str(exc)


def test_e423cf3b_measured_characteristics_and_stage_diagnostics(tmp_path: Path) -> None:
    from app.engine.audio_validator import AudioValidator

    sr = 48000
    dur = 6.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False)
    validator = AudioValidator()

    # Case A: Active ~ -26 dBFS bass energy at 85 Hz with -90 dBFS separated bass -> separation_failure
    bass_85 = np.column_stack([0.071 * np.sin(2 * np.pi * 85.0 * t)] * 2).astype(np.float32)  # ~ -26 dBFS RMS
    guitar_240 = np.column_stack([0.10 * np.sin(2 * np.pi * 240.0 * t)] * 2).astype(np.float32)
    drums_arr = np.column_stack([0.04 * np.sin(2 * np.pi * 180.0 * t) * np.exp(-20.0 * np.mod(t, 0.5))] * 2).astype(
        np.float32
    )
    near_silent_bass = np.column_stack([0.000043 * np.sin(2 * np.pi * 85.0 * t)] * 2).astype(np.float32)  # ~ -90.3 dBFS
    mix_true_bass = drums_arr + bass_85 + guitar_240

    dir_true = tmp_path / "e423_true_bass_fail"
    dir_true.mkdir()
    sf.write(str(dir_true / "mix.wav"), mix_true_bass, sr, subtype="PCM_24")
    sf.write(str(dir_true / "mix.mp3"), mix_true_bass, sr)
    sf.write(str(dir_true / "drums.wav"), drums_arr, sr, subtype="PCM_24")
    sf.write(str(dir_true / "bass.wav"), near_silent_bass, sr, subtype="PCM_24")
    sf.write(str(dir_true / "harmony.wav"), guitar_240, sr, subtype="PCM_24")

    rep_true = validator.validate(
        mix_wav_path=dir_true / "mix.wav",
        mix_mp3_path=dir_true / "mix.mp3",
        stems={"drums": dir_true / "drums.wav", "bass": dir_true / "bass.wav", "harmony": dir_true / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=15.0,
    )
    assert rep_true.source_role_energies_dbfs["low_bass_rms_dbfs"] >= -28.0
    assert rep_true.stem_metrics["bass"]["rms_dbfs"] < -85.0
    assert rep_true.stem_metrics["bass"]["status"] == "separation_failure"
    assert rep_true.checks["no_stem_separation_failure"] is False
    assert rep_true.passed is False

    # Case B: Acoustic guitar/piano 150 Hz low-mids (~ -26 dBFS) with absent 20-120 Hz bass
    guitar_150 = np.column_stack([0.071 * np.sin(2 * np.pi * 150.0 * t)] * 2).astype(np.float32)
    mix_no_sub = drums_arr + guitar_150 + guitar_240
    dir_absent = tmp_path / "e423_absent_sub"
    dir_absent.mkdir()
    sf.write(str(dir_absent / "mix.wav"), mix_no_sub, sr, subtype="PCM_24")
    sf.write(str(dir_absent / "mix.mp3"), mix_no_sub, sr)
    sf.write(str(dir_absent / "drums.wav"), drums_arr, sr, subtype="PCM_24")
    sf.write(str(dir_absent / "bass.wav"), near_silent_bass, sr, subtype="PCM_24")
    sf.write(str(dir_absent / "harmony.wav"), guitar_150 + guitar_240, sr, subtype="PCM_24")

    rep_absent = validator.validate(
        mix_wav_path=dir_absent / "mix.wav",
        mix_mp3_path=dir_absent / "mix.mp3",
        stems={"drums": dir_absent / "drums.wav", "bass": dir_absent / "bass.wav", "harmony": dir_absent / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=15.0,
    )
    assert rep_absent.source_role_energies_dbfs["low_bass_rms_dbfs"] < -45.0
    assert rep_absent.source_role_energies_dbfs["low_mid_120_200hz_dbfs"] >= -28.0
    assert rep_absent.stem_metrics["bass"]["status"] == "instrument_absent_in_source"

    # Case C: Exact e423cf3b prompt end-to-end exposes per-stage diagnostics and preserves 'happy' cleanly
    cfg = _mock_config(tmp_path)
    pipeline = MoodSyncPipeline(
        config=cfg,
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    e423_prompt = (
        "Happy and uplifting acoustic instrumental music featuring a clearly audible warm upright bass "
        "playing a distinct rhythmic bassline, gentle acoustic guitar, cheerful piano and soft percussion. "
        "The bass must be a prominent independent instrument throughout the track. Original composition, no vocals."
    )
    res = pipeline.run(prompt=e423_prompt, duration_s=10.0, output_dir=tmp_path / "e423_pkg", tempo_bpm=110.0, key="G major")
    manifest = json.loads(res.manifest_path.read_text(encoding="utf-8"))
    assert manifest["music_plan"]["safety_flags"]["copyright_sanitized"] is False
    assert manifest["music_plan"]["safety_flags"]["vocals_stripped"] is False
    assert "soul-pop handclaps" not in manifest["music_plan"]["normalized_english_prompt"]
    assert "groovy bass" not in manifest["music_plan"]["normalized_english_prompt"]
    assert "no instrumental melody" not in manifest["music_plan"]["normalized_english_prompt"]
    assert "no vocals" in manifest["music_plan"]["normalized_english_prompt"].lower()
    assert manifest["tempo"]["verified"] == manifest["music_plan"]["tempo_verified"]
    assert manifest["key"]["verified"] == manifest["music_plan"]["key_verified"]
    assert manifest["validation_passed"] == manifest["music_plan"]["validation_passed"]
    assert manifest["instrumental_validation"]["verification_scope"] == "automated_acoustic_only"
    assert manifest["instrumental_validation"]["human_listening_verified"] is False
    stages = manifest["separation_diagnostics"]["stages"]
    for stage_key in (
        "raw_generated",
        "post_separation_aligned",
        "post_duration_processing",
        "post_audio_conditioning",
        "post_loudness_final",
    ):
        assert stage_key in stages
    assert "bass" in stages["post_separation_aligned"]
    assert "bass" in stages["post_loudness_final"]


def test_required_vs_optional_instrument_presence_and_low_mid_guard(tmp_path: Path) -> None:
    from app.engine.audio_validator import AudioValidator
    from app.engine.manifest_generator import ManifestGenerator
    from app.engine.duration_manager import DurationProcessResult
    from app.engine.loudness_manager import LoudnessResult
    from app.providers.base import GeneratedAudioAsset, SeparationOutput

    sr = 48000
    dur = 6.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False)
    validator = AudioValidator()

    guitar_150 = np.column_stack([0.05 * np.sin(2 * np.pi * 150.0 * t)] * 2).astype(np.float32)
    piano_262 = np.column_stack([0.12 * np.sin(2 * np.pi * 261.6 * t)] * 2).astype(np.float32)
    rng = np.random.default_rng(12)
    drums_arr = np.column_stack([0.12 * rng.standard_normal(n) * np.exp(-30.0 * np.mod(t, 0.5))] * 2).astype(np.float32)
    silent_bass = np.zeros((n, 2), dtype=np.float32)
    harm_arr = guitar_150 + piano_262
    mix_arr = harm_arr + drums_arr

    d = tmp_path / "absent_bass"
    d.mkdir()
    sf.write(str(d / "mix.wav"), mix_arr, sr, subtype="PCM_24")
    sf.write(str(d / "mix.mp3"), mix_arr, sr)
    sf.write(str(d / "drums.wav"), drums_arr, sr, subtype="PCM_24")
    sf.write(str(d / "bass.wav"), silent_bass, sr, subtype="PCM_24")
    sf.write(str(d / "harmony.wav"), harm_arr, sr, subtype="PCM_24")

    # 1. Explicit required upright bass absent from source -> technical passes, prompt_fidelity fails
    rep_req = validator.validate(
        mix_wav_path=d / "mix.wav",
        mix_mp3_path=d / "mix.mp3",
        stems={"drums": d / "drums.wav", "bass": d / "bass.wav", "harmony": d / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=15.0,
        required_instruments=["upright bass", "acoustic guitar", "piano"],
        optional_instruments=["drums"],
    )
    assert rep_req.stem_metrics["bass"]["status"] == "instrument_absent_in_source"
    assert rep_req.checks["no_stem_separation_failure"] is True
    assert rep_req.technical_validation_passed is True
    assert rep_req.prompt_fidelity_passed is False
    assert rep_req.passed is False
    assert rep_req.missing_required_instruments == ["upright bass"]
    assert "harmonic_group" in rep_req.detected_instruments
    assert "piano" not in rep_req.detected_instruments
    assert "acoustic guitar" not in rep_req.detected_instruments
    assert any(
        c["instrument"] == "piano"
        and c["verification_level"] == "harmonic_group_only"
        and c["harmonic_group_detected"] is True
        and c["individual_instrument_verified"] is False
        and c["status"] == "harmonic_group_detected_individual_unverified"
        and c["confidence"] <= 0.50
        for c in rep_req.instrument_presence_checks
    )

    m_path = d / "music_manifest.json"
    ManifestGenerator().generate_manifest(
        output_path=m_path,
        prompt="upright bass test",
        provider_prompt="upright bass test",
        requested_duration_s=dur,
        generation_asset=GeneratedAudioAsset(d / "mix.wav", "mock", "m", sr, dur, 0.1, 0.0, {}),
        separation_output=SeparationOutput({}, "mock", "m", sr, dur, 0.1, 0.0, {}),
        duration_result=DurationProcessResult({}, dur, dur, sr, n, [], [], "fade", 4.5, []),
        loudness_result=LoudnessResult(
            d / "mix.wav", d / "mix.mp3", {"drums": 1.0, "bass": 1.0, "harmony": 1.0}, -16.0, -2.0, -16.0, -1.0, 0.0, False, []
        ),
        validation_report=rep_req,
        processing_steps=["audio_validation"],
        sections=[],
        planned_tempo_bpm=None,
        planned_key=None,
    )
    m = json.loads(m_path.read_text(encoding="utf-8"))
    assert m["technical_validation_passed"] is True
    assert m["prompt_fidelity_passed"] is False
    assert m["validation_passed"] is False
    assert m["missing_required_instruments"] == ["upright bass"]

    # 2. Same audio when bass is ONLY optional -> overall validation passes with warning
    rep_opt = validator.validate(
        mix_wav_path=d / "mix.wav",
        mix_mp3_path=d / "mix.mp3",
        stems={"drums": d / "drums.wav", "bass": d / "bass.wav", "harmony": d / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=15.0,
        required_instruments=["piano"],
        optional_instruments=["warm bass"],
    )
    assert rep_opt.technical_validation_passed is True
    assert rep_opt.prompt_fidelity_passed is True
    assert rep_opt.passed is True
    assert rep_opt.missing_required_instruments == []

    # 3. Existing non-empty bass file with high-frequency hiss (1800 Hz) & no 20-120 Hz bass still fails fidelity
    fake_bass = np.column_stack([0.08 * np.sin(2 * np.pi * 1800.0 * t)] * 2).astype(np.float32)
    d2 = tmp_path / "fake_hf_bass"
    d2.mkdir()
    mix_hf = harm_arr + drums_arr + fake_bass
    sf.write(str(d2 / "mix.wav"), mix_hf, sr, subtype="PCM_24")
    sf.write(str(d2 / "mix.mp3"), mix_hf, sr)
    sf.write(str(d2 / "drums.wav"), drums_arr, sr, subtype="PCM_24")
    sf.write(str(d2 / "bass.wav"), fake_bass, sr, subtype="PCM_24")
    sf.write(str(d2 / "harmony.wav"), harm_arr, sr, subtype="PCM_24")

    rep_hf = validator.validate(
        mix_wav_path=d2 / "mix.wav",
        mix_mp3_path=d2 / "mix.mp3",
        stems={"drums": d2 / "drums.wav", "bass": d2 / "bass.wav", "harmony": d2 / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=15.0,
        required_instruments=["upright bass"],
        optional_instruments=[],
    )
    assert rep_hf.prompt_fidelity_passed is False
    assert rep_hf.missing_required_instruments == ["upright bass"]


def test_spleeter_native_0xc0000409_crash_env_guards_and_retry_recovery(
    tmp_path: Path, monkeypatch
) -> None:
    import subprocess
    from app.config import ProviderError
    from app.providers.separation_provider import SpleeterSeparationProvider

    sr = 48000
    src = tmp_path / "valid_input.wav"
    audio = 0.1 * np.sin(2.0 * np.pi * 110.0 * np.linspace(0.0, 2.0, sr * 2, endpoint=False)).astype(np.float32)
    stereo = np.column_stack([audio, audio])
    sf.write(str(src), stereo, sr, subtype="PCM_24")

    calls: list[dict] = []

    def flaky_run(cmd, capture_output, text, env=None):
        if cmd and cmd[0] == "ffmpeg":
            out_wav = Path(cmd[-1])
            sf.write(str(out_wav), stereo, sr, subtype="PCM_24")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        calls.append({"cmd": cmd, "env": dict(env or {})})
        if len(calls) == 1:
            return subprocess.CompletedProcess(
                cmd,
                3221226505,  # 0xC0000409
                stdout="",
                stderr="WARNING:tensorflow:RunConfig deprecated\nFatal Python error: Aborted\n",
            )
        out_dir = Path(cmd[cmd.index("--output-dir") + 1])
        sf.write(str(out_dir / "drums.wav"), stereo, 44100, subtype="PCM_24")
        sf.write(str(out_dir / "bass.wav"), stereo, 44100, subtype="PCM_24")
        sf.write(str(out_dir / "other.wav"), stereo, 44100, subtype="PCM_24")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", flaky_run)
    cfg = _mock_config(tmp_path)
    cfg.separation_provider = "spleeter"
    provider = SpleeterSeparationProvider(cfg)

    # First call fails with 0xC0000409, internal retry recovers cleanly
    out = provider.separate(src, tmp_path / "stems_ok", target_sample_rate=sr)
    assert len(calls) == 2
    assert set(["drums", "bass", "harmony"]).issubset(set(out.stems.keys()))
    first_env = calls[0]["env"]
    assert first_env["TF_ENABLE_ONEDNN_OPTS"] == "0"
    assert first_env["OMP_NUM_THREADS"] == "1"
    assert first_env["MKL_NUM_THREADS"] == "1"
    assert first_env["TF_NUM_INTRAOP_THREADS"] == "1"
    assert first_env["TF_NUM_INTEROP_THREADS"] == "1"
    assert "-X" in calls[0]["cmd"] and "faulthandler" in calls[0]["cmd"]
    out_dir_arg = Path(calls[0]["cmd"][calls[0]["cmd"].index("--output-dir") + 1])
    assert out_dir_arg.drive.lower() != "c:"
    assert Path(first_env["TMP"]).drive.lower() != "c:"
    assert Path(first_env["TEMP"]).drive.lower() != "c:"

    # Persistent native crash surfaces stderr tail (not truncated banner) & marks retryable=True
    def always_crash_run(cmd, capture_output, text, env):
        banner = "WARNING:tensorflow:Noise\n" * 40
        return subprocess.CompletedProcess(
            cmd,
            3221226505,
            stdout="",
            stderr=banner + "Fatal Python error: Aborted at _call_tf_sessionrun",
        )

    monkeypatch.setattr(subprocess, "run", always_crash_run)
    try:
        provider.separate(src, tmp_path / "stems_fail", target_sample_rate=sr)
        assert False, "Expected ProviderError on persistent native Spleeter crash"
    except ProviderError as exc:
        assert exc.code == "SEPARATION_FAILED"
        assert exc.retryable is True
        assert "0xC0000409" in str(exc)
        assert "_call_tf_sessionrun" in str(exc)

    # Exit 1 with preceding TensorFlow deprecation warnings surfaces real Python traceback/OSError
    def exit1_with_tf_warnings(cmd, capture_output, text, env):
        tf_noise = (
            "WARNING:tensorflow:From M:\\SonicFlow AI\\.venv_spleeter\\Lib\\site-packages\\spleeter\\separator.py:65: "
            "RunConfig.__init__ (from tensorflow_estimator.python.estimator.run_config) is deprecated\n"
            "Instructions for updating:\nUse tf.keras instead.\n"
        ) * 5
        real_tb = (
            "Traceback (most recent call last):\n"
            "  File \"scripts/run_spleeter_worker.py\", line 138, in main\n"
            "    wavfile.write(str(out_path), int(sr), restored)\n"
            "OSError: [Errno 28] No space left on device\n"
        )
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr=tf_noise + real_tb)

    monkeypatch.setattr(subprocess, "run", exit1_with_tf_warnings)
    try:
        provider.separate(src, tmp_path / "stems_exit1", target_sample_rate=sr)
        assert False, "Expected ProviderError on exit 1"
    except ProviderError as exc:
        assert exc.code == "SEPARATION_FAILED"
        assert "Errno 28" in str(exc)
        assert "RunConfig.__init__" not in str(exc)

    # Empty/corrupt WAV fails fast cleanly before spawning subprocess
    empty_wav = tmp_path / "empty.wav"
    empty_wav.write_bytes(b"RIFF" + b"\x00" * 16)
    try:
        provider.separate(empty_wav, tmp_path / "stems_empty", target_sample_rate=sr)
        assert False, "Expected INVALID_AUDIO_INPUT for empty WAV"
    except ProviderError as exc:
        assert exc.code == "INVALID_AUDIO_INPUT"
        assert exc.retryable is False


def test_planned_vs_measured_key_verification_never_verified_on_mismatch(tmp_path: Path) -> None:
    """When planner selects D minor and audio measures C major (or D major), key_verified stays False; exact match verifies True."""
    from app.engine.audio_validator import AudioValidationReport
    from app.engine.duration_manager import DurationProcessResult
    from app.engine.loudness_manager import LoudnessResult
    from app.engine.manifest_generator import ManifestGenerator
    from app.providers.base import GeneratedAudioAsset, SeparationOutput

    dummy_mix = tmp_path / "mix.wav"
    dummy_mp3 = tmp_path / "mix.mp3"
    dummy_mix.write_bytes(b"")
    dummy_mp3.write_bytes(b"")

    def _run_manifest(planned_key: str, measured_key: str) -> dict:
        rep = AudioValidationReport(
            passed=True,
            checks={"exact_duration_within_tolerance": True},
            requested_duration_s=10.0,
            mix_duration_s=10.0,
            max_duration_error_s=0.0,
            sample_rate=48000,
            integrated_lufs=-16.0,
            true_peak_dbtp=-1.5,
            clipped_samples=0,
            reconstruction_metrics={"rmse": 0.0, "snr_db": 100.0, "max_abs_error": 0.0},
            stem_metrics={},
            measured_tempo_bpm=100.0,
            measured_key_estimate=measured_key,
        )
        out = tmp_path / f"manifest_{measured_key.replace(' ', '_')}.json"
        ManifestGenerator().generate_manifest(
            output_path=out,
            prompt="test key",
            provider_prompt="test key",
            requested_duration_s=10.0,
            generation_asset=GeneratedAudioAsset(dummy_mix, "mock", "m", 48000, 10.0, 0.1, 0.0, {}),
            separation_output=SeparationOutput({}, "deezer_spleeter", "spleeter:4stems", 48000, 10.0, 0.1, 0.0, {}),
            duration_result=DurationProcessResult({}, 10.0, 10.0, 48000, 480000, [], [], "fade", 9.0, []),
            loudness_result=LoudnessResult(
                dummy_mix, dummy_mp3, {"drums": 1.0, "bass": 1.0, "harmony": 1.0}, -16.0, -1.5, -16.0, -1.0, 0.0, False, []
            ),
            validation_report=rep,
            processing_steps=["audio_validation"],
            sections=[],
            planned_tempo_bpm=100.0,
            planned_key=planned_key,
            music_plan={"tempo_verified": False, "key_verified": True, "validation_passed": True, "validation_errors": []},
        )
        return json.loads(out.read_text(encoding="utf-8"))

    mismatch = _run_manifest("D minor", "D major")
    assert mismatch["key"]["planned"] == "D minor"
    assert mismatch["key"]["measured_estimate"] == "D major"
    assert mismatch["key"]["verified"] is False
    assert mismatch["music_plan"]["key_verified"] is False

    matched = _run_manifest("D minor", "D minor")
    assert matched["key"]["verified"] is True
    assert matched["music_plan"]["key_verified"] is True
