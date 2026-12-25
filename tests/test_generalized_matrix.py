"""Generalized multi-genre, multi-instrument, audio-condition, and Task-C regression tests."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.config import AppConfig
from app.engine.audio_validator import AudioValidator
from app.main import MoodSyncPipeline
from app.planner import MusicPlanner
from app.providers.base import SeparationOutput
from app.providers.mock_provider import MockMusicProvider, MockSeparationProvider


def _cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(
        music_provider="mock",
        separation_provider="mock",
        database_url=f"sqlite:///{(tmp_path / 'matrix.db').as_posix()}",
        default_output_dir=tmp_path,
    )


@pytest.mark.parametrize(
    "prompt,expected_genre,expected_req_sub",
    [
        ("Warm acoustic folk track with steel guitar and upright double bass, no vocals", "acoustic", "upright bass"),
        ("Driving electronic synthwave pulse with arpeggiator and drum machine", "electronic", "synth"),
        ("Grand orchestral symphony featuring violin, cello, french horn and timpani", "orchestral", "violin"),
        ("Heroic cinematic film score with string section and french horn", "cinematic", "strings"),
        ("Swinging cool jazz trio with contrabass, fender rhodes and brushed drums", "jazz", "rhodes"),
        ("Energetic classic rock track with electric guitar, bass guitar and drum kit", "rock", "electric guitar"),
        ("Deep ambient soundscape with warm synth pad without drums", "ambient", "synth pad"),
        ("Syncopated funk groove with electric bass, sax and tight drums", "funk", "saxophone"),
    ],
)
def test_multi_genre_synonyms_and_instrument_requirements(
    prompt: str, expected_genre: str, expected_req_sub: str
) -> None:
    planner = MusicPlanner()
    plan = planner.create_plan(prompt, duration_s=20.0)
    assert plan.genre == expected_genre
    assert expected_req_sub in plan.required_instruments
    assert plan.vocals is False
    if "without drums" in prompt:
        assert "drums" in plan.excluded_instruments
        assert all("drum" not in i for i in plan.instruments)
        gen_req = planner.to_generation_request(plan)
        assert "drums" in gen_req.negative_styles


def test_task_c_source_bass_misassigned_to_harmony_stem_not_marked_successful(tmp_path: Path) -> None:
    """Reproduce 0cf7c809 failure mode: -31.4 dBFS source bass routed to harmony while bass.wav is -69 dBFS."""

    class MisassignedBassSeparator(MockSeparationProvider):
        def separate(self, input_wav_path: Path, stems_dir: Path, target_sample_rate: int = 48000):
            out = super().separate(input_wav_path, stems_dir, target_sample_rate)
            bass_arr, sr = sf.read(str(out.stems["bass"]), dtype="float32", always_2d=True)
            harm_arr, _ = sf.read(str(out.stems["harmony"]), dtype="float32", always_2d=True)
            # Route 99.5% of bass into harmony and leave -70 dBFS weak trace in bass.wav
            sf.write(str(out.stems["harmony"]), harm_arr + bass_arr * 0.995, sr, subtype="PCM_24")
            sf.write(str(out.stems["bass"]), bass_arr * 0.004, sr, subtype="PCM_24")
            return out

    cfg = _cfg(tmp_path)
    prompt = (
        "Create a cheerful acoustic instrumental track featuring a warm upright double bass, "
        "gentle acoustic guitar, piano and soft percussion, no vocals."
    )
    with TestClient(
        create_app(
            config=cfg,
            music_provider=MockMusicProvider(cfg),
            separation_provider=MisassignedBassSeparator(cfg),
        )
    ) as client:
        resp = client.post("/api/v1/music/jobs", json={"prompt": prompt, "duration_seconds": 6.0})
        assert resp.status_code == 202
        job_id = resp.json()["job_id"]
        status_url = resp.json()["status_url"]

        payload = None
        for _ in range(300):
            r = client.get(status_url)
            assert r.status_code == 200
            payload = r.json()
            if payload["status"] in ("completed", "validation_failed", "failed"):
                break
            time.sleep(0.1)

        assert payload is not None
        # Processing finished, but both separation & prompt fidelity failed -> status must NOT be completed
        assert payload["status"] == "validation_failed"
        assert payload["processing_status"] == "completed"
        assert payload["validation_passed"] is False
        assert payload["technical_validation_passed"] is False
        assert payload["stem_separation_passed"] is False
        assert payload["source_presence_passed"] is True
        assert payload["prompt_fidelity_passed"] is False
        assert payload["vocal_compliance_passed"] is True
        assert "upright bass" in payload["requested_instruments"]
        assert "upright bass" not in payload["detected_instruments"]
        assert "upright bass" in payload["missing_required_instruments"]

        bass_chk = next(c for c in payload["instrument_presence_checks"] if c["instrument"] == "upright bass")
        assert bass_chk["source_present"] is True
        assert bass_chk["stem_present"] is False
        assert bass_chk["present"] is False
        assert bass_chk["status"] == "separation_failure_misassigned"
        assert bass_chk["confidence"] <= 0.35
        assert bass_chk["evidence"]["bass_misassigned_to_harmony_ratio"] >= 0.70

        manifest = client.get(f"/api/v1/jobs/{job_id}/files/manifest").json()
        for key in (
            "technical_validation_passed",
            "stem_separation_passed",
            "source_presence_passed",
            "prompt_fidelity_passed",
            "vocal_compliance_passed",
            "requested_instruments",
            "detected_instruments",
            "missing_required_instruments",
            "instrument_presence_checks",
        ):
            assert manifest[key] == payload[key]
        assert manifest["stem_details"]["bass"]["status"] in ("separation_failure", "separation_failure_misassigned")
        assert manifest["stem_details"]["bass"]["misassigned_to_harmony_ratio"] >= 0.70


def test_active_but_misassigned_bass_stem_9ac63d67_mode_fails_extraction(tmp_path: Path) -> None:
    """Active bass.wav (-40.5 dBFS) with low extraction ratio (0.014) and high misassignment (0.90) must fail."""
    sr = 48000
    dur = 4.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)

    true_bass = 0.14 * np.sin(2.0 * np.pi * 65.0 * t)
    piano_guitar = 0.12 * np.sin(2.0 * np.pi * 440.0 * t)
    drums = 0.12 * np.sin(2.0 * np.pi * 180.0 * t) * np.exp(-25.0 * np.mod(t, 0.5))

    # Reproduce 9ac63d67 failure: bass stem is non-silent (-40 dBFS bleed), ~95% of bass stays in harmony.wav
    bass_stem = np.column_stack([0.095 * true_bass, 0.095 * true_bass]).astype(np.float32)
    harm_stem = np.column_stack([piano_guitar + 0.905 * true_bass, piano_guitar + 0.905 * true_bass]).astype(np.float32)
    drum_stem = np.column_stack([drums, drums]).astype(np.float32)
    mix_arr = bass_stem + harm_stem + drum_stem

    d = tmp_path / "active_misassigned_bass"
    d.mkdir()
    sf.write(str(d / "mix.wav"), mix_arr, sr, subtype="PCM_24")
    sf.write(str(d / "mix.mp3"), mix_arr, sr)
    sf.write(str(d / "drums.wav"), drum_stem, sr, subtype="PCM_24")
    sf.write(str(d / "bass.wav"), bass_stem, sr, subtype="PCM_24")
    sf.write(str(d / "harmony.wav"), harm_stem, sr, subtype="PCM_24")

    rep = AudioValidator().validate(
        mix_wav_path=d / "mix.wav",
        mix_mp3_path=d / "mix.mp3",
        stems={"drums": d / "drums.wav", "bass": d / "bass.wav", "harmony": d / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=20.0,
        required_instruments=["upright bass", "piano", "acoustic guitar", "drums"],
        optional_instruments=[],
    )
    assert rep.stem_metrics["bass"]["is_silent"] is False
    assert rep.stem_metrics["bass"]["status"] == "separation_failure_misassigned"
    assert rep.source_role_energies_dbfs["bass_extraction_ratio"] < 0.05
    assert rep.source_role_energies_dbfs["bass_misassigned_to_harmony_ratio"] >= 0.75
    assert rep.source_presence_passed is True
    assert rep.stem_separation_passed is False
    assert rep.prompt_fidelity_passed is False
    assert rep.passed is False
    assert "upright bass" in rep.missing_required_instruments
    assert "upright bass" not in rep.detected_instruments

    bass_chk = next(c for c in rep.instrument_presence_checks if c["instrument"] == "upright bass")
    assert bass_chk["source_present"] is True
    assert bass_chk["stem_active"] is True
    assert bass_chk["extracted"] is False
    assert bass_chk["misassigned_to_other_stem"] is True
    assert bass_chk["present"] is False
    assert bass_chk["status"] == "separation_failure_misassigned"
    assert bass_chk["confidence"] <= 0.30

    # Honest individual-instrument limitation check for piano & acoustic guitar
    assert "harmonic_group" in rep.detected_instruments
    assert "piano" not in rep.detected_instruments
    assert "acoustic guitar" not in rep.detected_instruments
    for harm_inst in ("piano", "acoustic guitar"):
        hc = next(c for c in rep.instrument_presence_checks if c["instrument"] == harm_inst)
        assert hc["harmonic_group_detected"] is True
        assert hc["individual_instrument_verified"] is False
        assert hc["status"] == "harmonic_group_detected_individual_unverified"
        assert hc["confidence"] <= 0.50


def test_unrelated_low_frequency_energy_in_bass_stem_not_detected(tmp_path: Path) -> None:
    """Uncorrelated low-frequency energy in bass.wav must return extraction_inconclusive, not detected."""
    sr = 48000
    dur = 4.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)

    # Mix/drums carries 95 Hz kick/low-end; bass.wav holds unrelated 52 Hz rumble not matched by source pattern
    harm = 0.14 * np.sin(2.0 * np.pi * 440.0 * t)
    drums_kick = 0.16 * np.sin(2.0 * np.pi * 95.0 * t)
    unrelated_hum = 0.04 * np.sin(2.0 * np.pi * 52.0 * t + 1.1)

    d = tmp_path / "unrelated_lf"
    d.mkdir()
    bass_stem = np.column_stack([unrelated_hum, unrelated_hum]).astype(np.float32)
    harm_stem = np.column_stack([harm, harm]).astype(np.float32)
    drum_stem = np.column_stack([drums_kick, drums_kick]).astype(np.float32)
    mix_arr = bass_stem + harm_stem + drum_stem

    sf.write(str(d / "mix.wav"), mix_arr, sr, subtype="PCM_24")
    sf.write(str(d / "mix.mp3"), mix_arr, sr)
    sf.write(str(d / "drums.wav"), drum_stem, sr, subtype="PCM_24")
    sf.write(str(d / "bass.wav"), bass_stem, sr, subtype="PCM_24")
    sf.write(str(d / "harmony.wav"), harm_stem, sr, subtype="PCM_24")

    rep = AudioValidator().validate(
        mix_wav_path=d / "mix.wav",
        mix_mp3_path=d / "mix.mp3",
        stems={"drums": d / "drums.wav", "bass": d / "bass.wav", "harmony": d / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=20.0,
        required_instruments=["upright bass", "piano"],
        optional_instruments=[],
    )
    bass_chk = next(c for c in rep.instrument_presence_checks if c["instrument"] == "upright bass")
    assert bass_chk["stem_active"] is True
    assert bass_chk["extracted"] is False
    assert bass_chk["present"] is False
    assert bass_chk["status"] == "extraction_inconclusive"
    assert rep.stem_separation_passed is False
    assert rep.prompt_fidelity_passed is False
    assert "upright bass" in rep.missing_required_instruments
    assert "upright bass" not in rep.detected_instruments


def test_real_9ac63d67_artifacts_reject_false_positive_bass_if_present() -> None:
    """Verify against the actual 9ac63d67 live track on disk when available."""
    job_dir = Path("outputs/jobs/9ac63d67-057f-4eb8-9501-35f1183718ce")
    if not (job_dir / "mix.wav").exists():
        pytest.skip("9ac63d67 live artifact not present on disk")

    rep = AudioValidator().validate(
        mix_wav_path=job_dir / "mix.wav",
        mix_mp3_path=job_dir / "mix.mp3",
        stems={
            "drums": job_dir / "stems" / "drums.wav",
            "bass": job_dir / "stems" / "bass.wav",
            "harmony": job_dir / "stems" / "harmony.wav",
        },
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=30.0,
        required_instruments=["acoustic guitar", "piano", "upright bass"],
        optional_instruments=["light drums"],
    )
    bass_chk = next(c for c in rep.instrument_presence_checks if c["instrument"] == "upright bass")
    assert bass_chk["status"] == "separation_failure_misassigned"
    assert bass_chk["present"] is False
    assert rep.stem_separation_passed is False
    assert rep.prompt_fidelity_passed is False
    assert "upright bass" in rep.missing_required_instruments
    assert "upright bass" not in rep.detected_instruments
    assert "harmonic_group" in rep.detected_instruments
    assert "piano" not in rep.detected_instruments
    assert "acoustic guitar" not in rep.detected_instruments


def test_quiet_hot_mono_and_alternate_sr_input_handling(tmp_path: Path) -> None:
    """Verify pipeline handles 44.1kHz mono, quiet (-34 dBFS), and hot (0.98 peak) raw inputs."""
    from scripts.run_spleeter_worker import _compute_reversible_pre_gain, _ensure_stereo_float32

    sr_44 = 44100
    t = np.linspace(0.0, 4.0, sr_44 * 4, endpoint=False, dtype=np.float32)
    mono = 0.03 * np.sin(2 * np.pi * 80.0 * t)
    stereo = _ensure_stereo_float32(mono)
    assert stereo.shape == (sr_44 * 4, 2)

    quiet_gain, quiet_db, _ = _compute_reversible_pre_gain(stereo)
    assert quiet_db < -30.0
    assert quiet_gain > 3.0

    hot = 0.99 * np.sin(2 * np.pi * 80.0 * np.column_stack([t, t]).astype(np.float32))
    hot_gain, _, hot_peak = _compute_reversible_pre_gain(hot)
    assert hot_peak > 0.95
    assert hot_gain < 1.0  # safely attenuated before inference

    cfg = _cfg(tmp_path)
    pipeline = MoodSyncPipeline(
        config=cfg,
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    res = pipeline.run("Jazz upright double bass and brushed drums, no vocals", duration_s=6.0, output_dir=tmp_path / "pkg")
    m = json.loads(res.manifest_path.read_text(encoding="utf-8"))
    assert m["technical_validation_passed"] is True
    assert m["prompt_fidelity_passed"] is True
    assert "upright bass" in m["detected_instruments"]


def test_real_0cf7c809_artifacts_trigger_misassignment_diagnostics_if_present() -> None:
    """Validate against the actual recorded ElevenLabs + Spleeter output on disk when present."""
    job_dir = Path("outputs/jobs/0cf7c809-49bf-43a9-8d65-85fff8b05fa8")
    if not (job_dir / "mix.wav").exists():
        pytest.skip("0cf7c809 live artifact not present on disk")

    rep = AudioValidator().validate(
        mix_wav_path=job_dir / "mix.wav",
        mix_mp3_path=job_dir / "mix.mp3",
        stems={
            "drums": job_dir / "stems" / "drums.wav",
            "bass": job_dir / "stems" / "bass.wav",
            "harmony": job_dir / "stems" / "harmony.wav",
        },
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=30.0,
        required_instruments=["acoustic guitar", "upright bass", "percussion", "piano"],
        optional_instruments=[],
    )
    assert rep.source_role_energies_dbfs["bass_misassigned_to_harmony_ratio"] >= 0.90
    assert rep.stem_separation_passed is False
    assert rep.source_presence_passed is True
    assert rep.prompt_fidelity_passed is False
    assert rep.passed is False
    assert "upright bass" in rep.missing_required_instruments
    assert "upright bass" not in rep.detected_instruments


def test_piano_cello_strings_guitar_without_bass_or_drums_passes_and_marks_not_requested(
    tmp_path: Path,
) -> None:
    """Reproduce ccc36076 pattern: piano/cello/strings/guitar with no bass or drums must pass cleanly."""
    sr = 48000
    dur = 6.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)

    # Cello plays low-register 85 Hz + 170 Hz notes routed into harmony.wav; piano & acoustic guitar in mids
    cello_low = 0.08 * np.sin(2.0 * np.pi * 85.0 * t) + 0.05 * np.sin(2.0 * np.pi * 170.0 * t)
    piano_guitar = 0.10 * np.sin(2.0 * np.pi * 261.6 * t) + 0.07 * np.sin(2.0 * np.pi * 392.0 * t)
    harm_wave = cello_low + piano_guitar
    bass_bleed = 0.014 * np.sin(2.0 * np.pi * 85.0 * t)  # quiet ~ -39 dBFS bleed
    drums_silent = np.zeros(n, dtype=np.float32)

    harm_stem = np.column_stack([harm_wave, harm_wave]).astype(np.float32)
    bass_stem = np.column_stack([bass_bleed, bass_bleed]).astype(np.float32)
    drum_stem = np.column_stack([drums_silent, drums_silent]).astype(np.float32)
    mix_arr = harm_stem + bass_stem + drum_stem

    d = tmp_path / "emotional_cello_piano"
    d.mkdir()
    sf.write(str(d / "mix.wav"), mix_arr, sr, subtype="PCM_24")
    sf.write(str(d / "mix.mp3"), mix_arr, sr)
    sf.write(str(d / "drums.wav"), drum_stem, sr, subtype="PCM_24")
    sf.write(str(d / "bass.wav"), bass_stem, sr, subtype="PCM_24")
    sf.write(str(d / "harmony.wav"), harm_stem, sr, subtype="PCM_24")

    rep = AudioValidator().validate(
        mix_wav_path=d / "mix.wav",
        mix_mp3_path=d / "mix.mp3",
        stems={"drums": d / "drums.wav", "bass": d / "bass.wav", "harmony": d / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=20.0,
        required_instruments=["acoustic guitar", "strings", "piano", "cello"],
        optional_instruments=["orchestral strings"],
        excluded_instruments=["bass", "drums", "percussion"],
    )
    assert rep.technical_validation_passed is True
    assert rep.stem_separation_passed is True
    assert rep.prompt_fidelity_passed is True
    assert rep.vocal_compliance_passed is True
    assert rep.passed is True
    assert rep.checks["no_stem_separation_failure"] is True
    assert rep.validation_errors == []

    # Silent drums and unrequested bass must be marked not_requested cleanly, never failing
    assert rep.stem_metrics["bass"]["status"] == "not_requested"
    assert rep.stem_metrics["bass"]["requested"] is False
    assert rep.stem_metrics["drums"]["status"] == "not_requested"
    assert rep.stem_metrics["drums"]["requested"] is False
    assert rep.stem_metrics["drums"]["is_silent"] is True

    # Pitched instruments must be grouped into harmony rather than claiming individual timbre verification
    assert rep.detected_instruments == ["harmonic_group"]
    for pitched in ("acoustic guitar", "strings", "piano", "cello"):
        assert pitched not in rep.detected_instruments
        chk = next(c for c in rep.instrument_presence_checks if c["instrument"] == pitched)
        assert chk["requested"] is True
        assert chk["mapped_stem"] == "harmony"
        assert chk["extracted_stem"] == "harmony"
        assert chk["source_present"] is True
        assert chk["extracted"] is True
        assert chk["group_only_verification"] is True
        assert chk["individual_instrument_verified"] is False
        assert chk["harmonic_group_detected"] is True
        assert chk["status"] == "harmonic_group_detected_individual_unverified"

    for role_name in ("bass", "drums"):
        ex_chk = next(c for c in rep.instrument_presence_checks if c["instrument"] == role_name)
        assert ex_chk["requested"] is False
        assert ex_chk["status"] == "not_requested"


def test_explicitly_requested_drums_must_fail_when_drum_stem_is_silent(tmp_path: Path) -> None:
    """Explicitly requesting drums must fail when drums.wav is silent (both active-source and absent-source)."""
    sr = 48000
    dur = 4.0
    n = int(sr * dur)
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
    rng = np.random.default_rng(21)

    piano = 0.14 * np.sin(2.0 * np.pi * 261.6 * t)
    bass = 0.14 * np.sin(2.0 * np.pi * 73.4 * t)
    perc_mix_only = 0.45 * rng.standard_normal(n) * np.exp(-30.0 * np.mod(t, 0.5))

    harm_stem = np.column_stack([piano, piano]).astype(np.float32)
    bass_stem = np.column_stack([bass, bass]).astype(np.float32)
    silent_drums = np.zeros((n, 2), dtype=np.float32)
    mix_with_perc = harm_stem + bass_stem + np.column_stack([perc_mix_only, perc_mix_only]).astype(np.float32)

    d = tmp_path / "req_drums_silent"
    d.mkdir()
    sf.write(str(d / "mix.wav"), mix_with_perc, sr, subtype="PCM_24")
    sf.write(str(d / "mix.mp3"), mix_with_perc, sr)
    sf.write(str(d / "drums.wav"), silent_drums, sr, subtype="PCM_24")
    sf.write(str(d / "bass.wav"), bass_stem, sr, subtype="PCM_24")
    sf.write(str(d / "harmony.wav"), harm_stem, sr, subtype="PCM_24")

    rep = AudioValidator().validate(
        mix_wav_path=d / "mix.wav",
        mix_mp3_path=d / "mix.mp3",
        stems={"drums": d / "drums.wav", "bass": d / "bass.wav", "harmony": d / "harmony.wav"},
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=dur,
        loudness_tolerance_lu=20.0,
        required_instruments=["drums", "piano", "upright bass"],
        optional_instruments=[],
        excluded_instruments=[],
    )
    assert rep.stem_metrics["drums"]["status"] == "separation_failure"
    assert rep.checks["no_stem_separation_failure"] is False
    assert rep.technical_validation_passed is False
    assert rep.stem_separation_passed is False
    assert rep.prompt_fidelity_passed is False
    assert rep.passed is False
    assert "drums" in rep.missing_required_instruments


def test_real_ccc36076_piano_cello_strings_guitar_passes_without_false_bass_failure_if_present() -> None:
    """Validate against the real ccc36076 emotional soundtrack artifacts on disk when present."""
    job_dir = Path("outputs/jobs/ccc36076-364e-450e-8918-918fa090e15e")
    if not (job_dir / "mix.wav").exists():
        pytest.skip("ccc36076 live artifact not present on disk")

    rep = AudioValidator().validate(
        mix_wav_path=job_dir / "mix.wav",
        mix_mp3_path=job_dir / "mix.mp3",
        stems={
            "drums": job_dir / "stems" / "drums.wav",
            "bass": job_dir / "stems" / "bass.wav",
            "harmony": job_dir / "stems" / "harmony.wav",
        },
        stem_gains={"drums": 1.0, "bass": 1.0, "harmony": 1.0},
        requested_duration_s=30.0,
        required_instruments=["acoustic guitar", "strings", "piano", "cello"],
        optional_instruments=["orchestral strings"],
        excluded_instruments=["percussion", "drums"],
    )
    assert rep.technical_validation_passed is True
    assert rep.stem_separation_passed is True
    assert rep.prompt_fidelity_passed is True
    assert rep.vocal_compliance_passed is True
    assert rep.passed is True
    assert rep.stem_metrics["bass"]["status"] == "not_requested"
    assert rep.stem_metrics["drums"]["status"] == "not_requested"
    assert rep.stem_metrics["drums"]["is_nearly_silent"] is True
    assert rep.detected_instruments == ["harmonic_group"]


def test_validation_summary_and_reconstruction_separation_orthogonality(tmp_path: Path) -> None:
    """Verify Objective 1, 3, and 4: validation_summary distinguishes reconstruction vs separation,
    no-bass/no-drums passes, bass-inclusive misassignment fails despite high SNR, and bass-and-drums passes end-to-end."""
    # 1. No-bass / no-drums pipeline run (f3ce8008 archetype)
    cfg = _cfg(tmp_path / "nobass")
    pipe = MoodSyncPipeline(
        config=cfg,
        music_provider=MockMusicProvider(cfg),
        separation_provider=MockSeparationProvider(cfg),
    )
    res_nb = pipe.run(
        "Heartbreaking piano, cello, strings and acoustic guitar soundtrack, no drums, no percussion, no vocals",
        duration_s=6.0,
        output_dir=tmp_path / "nb_out",
    )
    m_nb = json.loads(res_nb.manifest_path.read_text(encoding="utf-8"))
    vs_nb = m_nb["validation_summary"]
    assert vs_nb["technical_pipeline"] == "PASS"
    assert vs_nb["reconstruction"] == "PASS"
    assert vs_nb["requested_stem_extraction"] == "PASS"
    assert vs_nb["excluded_instruments"] == "NOT_REQUESTED"
    assert vs_nb["individual_instrument_identity"] == "INCONCLUSIVE"
    assert vs_nb["requested_instrument_missing"] == "PASS"
    assert vs_nb["human_listening_verification"] == "PENDING"
    assert m_nb["missing_required_instruments"] == []

    # 2. Bass-inclusive with 99% bass leaked into harmony -> reconstruction PASSES (~120 dB SNR) while extraction FAILS
    class BassLeakSeparator(MockSeparationProvider):
        def separate(self, input_wav_path: Path, stems_dir: Path, target_sample_rate: int = 48000):
            out = super().separate(input_wav_path, stems_dir, target_sample_rate)
            bass_arr, sr = sf.read(str(out.stems["bass"]), dtype="float32", always_2d=True)
            harm_arr, _ = sf.read(str(out.stems["harmony"]), dtype="float32", always_2d=True)
            sf.write(str(out.stems["harmony"]), harm_arr + bass_arr * 0.995, sr, subtype="PCM_24")
            sf.write(str(out.stems["bass"]), bass_arr * 0.005, sr, subtype="PCM_24")
            return out

    cfg_bi = _cfg(tmp_path / "bass_in_leak")
    res_leak = MoodSyncPipeline(
        config=cfg_bi,
        music_provider=MockMusicProvider(cfg_bi),
        separation_provider=BassLeakSeparator(cfg_bi),
    ).run(
        "Acoustic upright double bass, piano, brushed drums, no vocals",
        duration_s=6.0,
        output_dir=tmp_path / "leak_out",
    )
    m_leak = json.loads(res_leak.manifest_path.read_text(encoding="utf-8"))
    assert m_leak["reconstruction_error"]["snr_db"] >= 40.0
    assert m_leak["validation_summary"]["reconstruction"] == "PASS"
    assert m_leak["validation_summary"]["requested_stem_extraction"] == "FAIL"
    assert m_leak["validation_summary"]["technical_pipeline"] == "FAIL"
    assert m_leak["validation_summary"]["requested_instrument_missing"] == "WARNING"
    assert m_leak["separation_diagnostics"]["source_role_energies_dbfs"]["bass_in_harmony_60_120hz_dbfs"] > -40.0
    assert m_leak["separation_diagnostics"]["source_role_energies_dbfs"]["bass_in_bass_stem_60_120hz_dbfs"] < -60.0

    # 3. Bass-and-drums controlled end-to-end run -> all requested gates PASS, individual identity stays INCONCLUSIVE
    cfg_ok = _cfg(tmp_path / "bass_drums_ok")
    res_ok = MoodSyncPipeline(
        config=cfg_ok,
        music_provider=MockMusicProvider(cfg_ok),
        separation_provider=MockSeparationProvider(cfg_ok),
    ).run(
        "Acoustic upright double bass, piano, brushed drums, no vocals",
        duration_s=6.0,
        output_dir=tmp_path / "ok_out",
    )
    m_ok = json.loads(res_ok.manifest_path.read_text(encoding="utf-8"))
    assert m_ok["validation_summary"]["technical_pipeline"] == "PASS"
    assert m_ok["validation_summary"]["reconstruction"] == "PASS"
    assert m_ok["validation_summary"]["requested_stem_extraction"] == "PASS"
    assert m_ok["validation_summary"]["individual_instrument_identity"] == "INCONCLUSIVE"
    assert m_ok["validation_summary"]["human_listening_verification"] == "PENDING"
    assert "upright bass" in m_ok["detected_instruments"]
    assert "drums" in m_ok["detected_instruments"]
    assert "piano" not in m_ok["detected_instruments"]
