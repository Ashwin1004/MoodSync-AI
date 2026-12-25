"""Regression tests for evidence-gated upright-bass post-processing and fallback behavior."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from app.config import AppConfig
from app.engine.audio_validator import AudioValidator
from app.engine.bass_postprocessor import apply_evidence_gated_bass_redistribution
from app.main import MoodSyncPipeline
from app.providers.mock_provider import MockMusicProvider, MockSeparationProvider


def _write_case(
    base_dir: Path,
    *,
    sr: int = 48000,
    dur: float = 4.0,
    bass_sig: np.ndarray,
    harm_sig: np.ndarray,
    drums_sig: np.ndarray,
    leak_fraction: float = 0.0,
) -> tuple[Path, dict[str, Path]]:
    base_dir.mkdir(parents=True, exist_ok=True)
    transferred = bass_sig * (1.0 - leak_fraction)
    leaked_harm = harm_sig + bass_sig * leak_fraction
    mix = transferred + leaked_harm + drums_sig

    mix_p = base_dir / "mix.wav"
    sf.write(str(mix_p), mix, sr, subtype="PCM_24")
    sf.write(str(base_dir / "mix.mp3"), mix, sr)
    stems = {
        "bass": base_dir / "bass.wav",
        "harmony": base_dir / "harmony.wav",
        "drums": base_dir / "drums.wav",
    }
    sf.write(str(stems["bass"]), transferred, sr, subtype="PCM_24")
    sf.write(str(stems["harmony"]), leaked_harm, sr, subtype="PCM_24")
    sf.write(str(stems["drums"]), drums_sig, sr, subtype="PCM_24")
    return mix_p, stems


def _stereo(mono: np.ndarray) -> np.ndarray:
    return np.column_stack([mono, mono]).astype(np.float32)


def _recon_snr(mix_p: Path, stems: dict[str, Path]) -> float:
    mix, _ = sf.read(str(mix_p), dtype="float64", always_2d=True)
    b, _ = sf.read(str(stems["bass"]), dtype="float64", always_2d=True)
    h, _ = sf.read(str(stems["harmony"]), dtype="float64", always_2d=True)
    d, _ = sf.read(str(stems["drums"]), dtype="float64", always_2d=True)
    diff = mix - (b + h + d)
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    return float(20.0 * np.log10((np.sqrt(np.mean(mix ** 2)) + 1e-12) / (rmse + 1e-12)))


def test_default_flag_is_disabled_and_fallback_leaves_stems_untouched(tmp_path: Path) -> None:
    cfg = AppConfig(music_provider="mock", separation_provider="mock", default_output_dir=tmp_path)
    assert cfg.enable_bass_redistribution is False

    sr = 48000
    t = np.linspace(0.0, 4.0, sr * 4, endpoint=False, dtype=np.float32)
    bass = _stereo(0.16 * np.sin(2 * np.pi * 82.0 * t))
    piano = _stereo(0.07 * np.sin(2 * np.pi * 330.0 * t))
    drums = _stereo(np.zeros_like(t))
    mix_p, stems = _write_case(tmp_path / "disabled", bass_sig=bass, harm_sig=piano, drums_sig=drums, leak_fraction=0.95)
    orig_bass_bytes = stems["bass"].read_bytes()

    res = apply_evidence_gated_bass_redistribution(mix_path=mix_p, stems=stems, bass_requested=True, enabled=False)
    assert res.applied is False
    assert res.reason == "disabled_by_config"
    assert stems["bass"].read_bytes() == orig_bass_bytes


def test_mid_bass_heavy_upright_bass_rescue_improves_extraction_and_preserves_reconstruction(tmp_path: Path) -> None:
    sr = 48000
    t = np.linspace(0.0, 4.0, sr * 4, endpoint=False, dtype=np.float32)
    # Mid-bass heavy upright bass (73 Hz + 98 Hz), 95% leaked into harmony
    upright = _stereo(0.18 * np.sin(2 * np.pi * 73.4 * t) + 0.08 * np.sin(2 * np.pi * 98.0 * t))
    piano = _stereo(0.08 * np.sin(2 * np.pi * 329.6 * t) + 0.06 * np.sin(2 * np.pi * 440.0 * t))
    drums = _stereo(0.08 * np.sin(2 * np.pi * 220.0 * t) * np.exp(-25.0 * np.mod(t, 0.5)))

    mix_p, stems = _write_case(tmp_path / "midbass", bass_sig=upright, harm_sig=piano, drums_sig=drums, leak_fraction=0.95)
    drums_before = stems["drums"].read_bytes()

    res = apply_evidence_gated_bass_redistribution(mix_path=mix_p, stems=stems, bass_requested=True, enabled=True)
    assert res.applied is True
    assert res.after_metrics["bass_extraction_ratio"] > res.before_metrics["bass_extraction_ratio"]
    assert res.after_metrics["bass_extraction_ratio"] >= 0.35
    assert res.after_metrics["bass_misassigned_to_harmony_ratio"] < 0.25
    assert _recon_snr(mix_p, stems) >= 100.0
    assert stems["drums"].read_bytes() == drums_before

    # Upper piano harmony (>= 180 Hz) stays intact
    harm_after, _ = sf.read(str(stems["harmony"]), dtype="float32", always_2d=True)
    spec_diff = abs(float(np.sqrt(np.mean(harm_after ** 2))) - float(np.sqrt(np.mean(piano ** 2))))
    assert spec_diff < 0.02

    # Honest validation: individual instrument identity must still stay INCONCLUSIVE (not frequency-claimed)
    rep = AudioValidator().validate(
        mix_wav_path=mix_p,
        mix_mp3_path=tmp_path / "midbass" / "mix.mp3",
        stems=stems,
        stem_gains={"bass": 1.0, "harmony": 1.0, "drums": 1.0},
        requested_duration_s=4.0,
        loudness_tolerance_lu=20.0,
        required_instruments=["upright bass", "piano", "drums"],
        optional_instruments=[],
    )
    bass_chk = next(c for c in rep.instrument_presence_checks if c["instrument"] == "upright bass")
    assert bass_chk["individual_instrument_verified"] is False


def test_strong_sub_bass_leaves_good_spleeter_stems_untouched(tmp_path: Path) -> None:
    sr = 48000
    t = np.linspace(0.0, 4.0, sr * 4, endpoint=False, dtype=np.float32)
    sub_bass = _stereo(0.20 * np.sin(2 * np.pi * 45.0 * t))
    piano = _stereo(0.10 * np.sin(2 * np.pi * 392.0 * t))
    drums = _stereo(0.10 * np.sin(2 * np.pi * 240.0 * t) * np.exp(-30.0 * np.mod(t, 0.5)))

    mix_p, stems = _write_case(tmp_path / "sub_ok", bass_sig=sub_bass, harm_sig=piano, drums_sig=drums, leak_fraction=0.05)
    orig_bass = stems["bass"].read_bytes()
    orig_harm = stems["harmony"].read_bytes()

    res = apply_evidence_gated_bass_redistribution(mix_path=mix_p, stems=stems, bass_requested=True, enabled=True)
    assert res.applied is False
    assert res.reason == "spleeter_extraction_already_adequate_or_no_harmony_leak"
    assert stems["bass"].read_bytes() == orig_bass
    assert stems["harmony"].read_bytes() == orig_harm


def test_bass_with_piano_and_bass_with_cello_and_brushed_drums_and_nobass_guards(tmp_path: Path) -> None:
    sr = 48000
    t = np.linspace(0.0, 4.0, sr * 4, endpoint=False, dtype=np.float32)

    # 1. No-bass / no-drums track with expressive cello (65 Hz) -> MUST NOT touch stems even when enabled=True
    cello = _stereo(0.14 * np.sin(2 * np.pi * 65.4 * t) + 0.08 * np.sin(2 * np.pi * 196.0 * t))
    piano = _stereo(0.10 * np.sin(2 * np.pi * 293.7 * t))
    silent = _stereo(np.zeros_like(t))
    mix_nb, stems_nb = _write_case(tmp_path / "nobass", bass_sig=silent, harm_sig=cello + piano, drums_sig=silent, leak_fraction=0.0)
    harm_orig = stems_nb["harmony"].read_bytes()
    res_nb = apply_evidence_gated_bass_redistribution(mix_path=mix_nb, stems=stems_nb, bass_requested=False, enabled=True)
    assert res_nb.applied is False
    assert res_nb.reason == "bass_not_requested"
    assert stems_nb["harmony"].read_bytes() == harm_orig

    # 2. Stereo-wide pad/piano without center-panned bass -> rejected safely even if bass_requested=True
    wide_l = 0.20 * np.sin(2 * np.pi * 85.0 * t)
    wide_r = -0.11 * np.sin(2 * np.pi * 85.0 * t)
    wide_harm = np.column_stack([wide_l, wide_r]).astype(np.float32) + piano
    mix_w, stems_w = _write_case(tmp_path / "wide", bass_sig=silent, harm_sig=wide_harm, drums_sig=silent)
    res_w = apply_evidence_gated_bass_redistribution(mix_path=mix_w, stems=stems_w, bass_requested=True, enabled=True)
    assert res_w.applied is False
    assert res_w.reason == "stereo_wide_low_end_not_center_bass"

    # 3. Bass + brushed drums + cello through MoodSyncPipeline with enable_bass_redistribution=True preserves raw fallback
    class LeakedUprightSeparator(MockSeparationProvider):
        def separate(self, input_wav_path: Path, stems_dir: Path, target_sample_rate: int = 48000):
            out = super().separate(input_wav_path, stems_dir, target_sample_rate)
            b, s_rate = sf.read(str(out.stems["bass"]), dtype="float32", always_2d=True)
            h, _ = sf.read(str(out.stems["harmony"]), dtype="float32", always_2d=True)
            sf.write(str(out.stems["harmony"]), h + b * 0.94, s_rate, subtype="PCM_24")
            sf.write(str(out.stems["bass"]), b * 0.06, s_rate, subtype="PCM_24")
            return out

    cfg = AppConfig(
        music_provider="mock",
        separation_provider="mock",
        enable_bass_redistribution=True,
        default_output_dir=tmp_path / "pipe_out",
    )
    res = MoodSyncPipeline(
        config=cfg,
        music_provider=MockMusicProvider(cfg),
        separation_provider=LeakedUprightSeparator(cfg),
    ).run(
        "Upright bass, cello, piano and brushed drums, no vocals",
        duration_s=6.0,
        output_dir=tmp_path / "pipe_out",
    )
    m = json.loads(res.manifest_path.read_text(encoding="utf-8"))
    assert "bass_redistribution_postprocessing" in m["processing_steps"]
    assert m["separation_diagnostics"]["stages"]["bass_postprocessing"]["applied"] is True
    assert m["validation_summary"]["reconstruction"] == "PASS"
    assert m["validation_summary"]["individual_instrument_identity"] == "INCONCLUSIVE"
    # Raw unmodified fallback stems remain preserved in _work/raw_stems
    assert (tmp_path / "pipe_out" / "_work" / "raw_stems" / "bass.wav").exists()
    raw_b, _ = sf.read(str(tmp_path / "pipe_out" / "_work" / "raw_stems" / "bass.wav"), dtype="float32", always_2d=True)
    enh_b, _ = sf.read(str(res.stems["bass"]), dtype="float32", always_2d=True)
    assert np.sqrt(np.mean(enh_b ** 2)) > np.sqrt(np.mean(raw_b ** 2))


def test_offline_postprocessor_on_real_9ac63d67_and_f3ce8008_if_present(tmp_path: Path) -> None:
    """Measure real mid-bass rescue on 9ac63d67 (copied to tmp) and verify f3ce8008 no-bass guard."""
    j_9ac = Path("outputs/jobs/9ac63d67-057f-4eb8-9501-35f1183718ce")
    j_f3c = Path("outputs/jobs/f3ce8008-d1c8-44a0-8739-36b7a0e2a3b3")
    if not (j_9ac / "mix.wav").exists() or not (j_f3c / "mix.wav").exists():
        pytest.skip("Real disk job fixtures not present")

    copy_dir = tmp_path / "9ac_copy"
    copy_dir.mkdir()
    shutil.copy2(j_9ac / "mix.wav", copy_dir / "mix.wav")
    stems_copy = {}
    for k in ("bass", "harmony", "drums"):
        dst = copy_dir / f"{k}.wav"
        shutil.copy2(j_9ac / "stems" / f"{k}.wav", dst)
        stems_copy[k] = dst

    res_9ac = apply_evidence_gated_bass_redistribution(
        mix_path=copy_dir / "mix.wav", stems=stems_copy, bass_requested=True, enabled=True
    )
    assert res_9ac.applied is True
    assert res_9ac.after_metrics["bass_extraction_ratio"] >= 0.40
    assert res_9ac.after_metrics["bass_misassigned_to_harmony_ratio"] <= 0.15
    assert _recon_snr(copy_dir / "mix.wav", stems_copy) >= 110.0

    # 0cf7c809 dry-run measurement (write_output=False) verifies mid-bass rescue without modifying disk job
    j_0cf = Path("outputs/jobs/0cf7c809-49bf-43a9-8d65-85fff8b05fa8")
    if (j_0cf / "mix.wav").exists():
        res_0cf = apply_evidence_gated_bass_redistribution(
            mix_path=j_0cf / "mix.wav",
            stems={k: j_0cf / "stems" / f"{k}.wav" for k in ("bass", "harmony", "drums")},
            bass_requested=True,
            enabled=True,
            write_output=False,
        )
        assert res_0cf.applied is True
        assert res_0cf.after_metrics["bass_extraction_ratio"] >= 0.35

    # Non-destructive check on f3ce8008 (write_output=False, bass_requested=False)
    res_f3c = apply_evidence_gated_bass_redistribution(
        mix_path=j_f3c / "mix.wav",
        stems={k: j_f3c / "stems" / f"{k}.wav" for k in ("bass", "harmony", "drums")},
        bass_requested=False,
        enabled=True,
        write_output=False,
    )
    assert res_f3c.applied is False
    assert res_f3c.reason == "bass_not_requested"


def test_ab_listening_evaluation_generates_side_by_side_files_without_mutating_originals(tmp_path: Path) -> None:
    from scripts.run_bass_ab_eval import run_ab_evaluation

    sr = 48000
    t = np.linspace(0.0, 4.0, sr * 4, endpoint=False, dtype=np.float32)
    bass = _stereo(0.18 * np.sin(2 * np.pi * 80.0 * t))
    harm = _stereo(0.07 * np.sin(2 * np.pi * 330.0 * t))
    drums = _stereo(0.08 * np.sin(2 * np.pi * 220.0 * t) * np.exp(-25.0 * np.mod(t, 0.5)))

    jobs_root = tmp_path / "jobs"
    eval_root = tmp_path / "eval_out"
    for jid in ("9ac63d67-demo", "0cf7c809-demo"):
        jdir = jobs_root / jid
        mix_p, stems = _write_case(jdir / "_tmp", bass_sig=bass, harm_sig=harm, drums_sig=drums, leak_fraction=0.95)
        (jdir / "stems").mkdir(parents=True, exist_ok=True)
        shutil.copy2(mix_p, jdir / "mix.wav")
        for k, p in stems.items():
            shutil.copy2(p, jdir / "stems" / f"{k}.wav")
        shutil.rmtree(jdir / "_tmp")

    report_path = run_ab_evaluation(["9ac63d67", "0cf7c809"], jobs_root=jobs_root, eval_dir=eval_root)
    assert report_path.exists()
    rep = json.loads(report_path.read_text(encoding="utf-8"))
    assert rep["enable_bass_redistribution_default"] is False
    assert rep["external_api_calls"] == 0
    assert rep["individual_instrument_identity"] == "INCONCLUSIVE"
    assert rep["human_listening_verification"] == "PENDING"

    for jid in ("9ac63d67-demo", "0cf7c809-demo"):
        jrep = rep["jobs"][jid]
        assert jrep["source_files_unchanged"] is True
        assert jrep["gate_decision"]["applied"] is True
        for fpath in jrep["files"].values():
            assert Path(fpath).exists()
        mc = jrep["mix_comparison"]
        assert mc["enhanced_reconstructed_mix"]["reconstruction_snr_db"] >= 100.0
        assert mc["enhanced_reconstructed_mix"]["clipped_samples"] == 0
        assert jrep["honesty_checks"]["individual_instrument_identity"] == "INCONCLUSIVE"
        assert jrep["honesty_checks"]["human_listening_verification"] == "PENDING"
        assert jrep["human_listening_record"]["status"] == "PENDING"
        assert jrep["human_listening_record"]["verified_by_human"] is False
        assert jrep["human_listening_record"]["heard_bass_timbre_identity"] == "INCONCLUSIVE"


def test_ab_dsp_safety_null_stereo_clicks_and_harmony_preservation(tmp_path: Path) -> None:
    """Verify null test (-130 dBFS), zero Side stereo delta, zero >=180Hz harmony loss, and no slew clicks."""
    from scripts.run_bass_ab_eval import run_ab_evaluation

    sr = 48000
    dur = 4.0
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    bass = _stereo(0.18 * np.sin(2.0 * np.pi * 82.4 * t))
    piano_l = 0.08 * np.sin(2.0 * np.pi * 261.6 * t) + 0.04 * np.sin(2.0 * np.pi * 523.2 * t)
    piano_r = 0.08 * np.sin(2.0 * np.pi * 261.6 * t + 0.4) + 0.04 * np.sin(2.0 * np.pi * 523.2 * t - 0.3)
    harm = np.column_stack([piano_l, piano_r]).astype(np.float32)
    drums = _stereo(0.07 * np.sin(2.0 * np.pi * 210.0 * t) * np.exp(-25.0 * np.mod(t, 0.5)))

    jobs_root = tmp_path / "jobs"
    eval_root = tmp_path / "eval_out"
    jdir = jobs_root / "9ac63d67-safety"
    mix_p, stems = _write_case(jdir / "_tmp", bass_sig=bass, harm_sig=harm, drums_sig=drums, leak_fraction=0.95)
    (jdir / "stems").mkdir(parents=True, exist_ok=True)
    shutil.copy2(mix_p, jdir / "mix.wav")
    for k, p in stems.items():
        shutil.copy2(p, jdir / "stems" / f"{k}.wav")
    shutil.rmtree(jdir / "_tmp")

    rep_path = run_ab_evaluation(["9ac63d67"], jobs_root=jobs_root, eval_dir=eval_root)
    rep = json.loads(rep_path.read_text(encoding="utf-8"))
    files = rep["jobs"]["9ac63d67-safety"]["files"]

    ob, _ = sf.read(files["original_bass"], dtype="float64", always_2d=True)
    eb, _ = sf.read(files["enhanced_bass"], dtype="float64", always_2d=True)
    oh, _ = sf.read(files["original_harmony"], dtype="float64", always_2d=True)
    eh, _ = sf.read(files["enhanced_harmony"], dtype="float64", always_2d=True)
    orm, _ = sf.read(files["original_reconstructed_mix"], dtype="float64", always_2d=True)
    erm, _ = sf.read(files["enhanced_reconstructed_mix"], dtype="float64", always_2d=True)

    # 1. Exact sample-aligned null test between original and enhanced reconstructed mixes
    null_rms_db = float(20.0 * np.log10(np.sqrt(np.mean((erm - orm) ** 2)) + 1e-12))
    assert null_rms_db <= -120.0

    # 2. Zero stereo Side alteration in harmony & mix
    side_diff = 0.5 * ((eh[:, 0] - eh[:, 1]) - (oh[:, 0] - oh[:, 1]))
    assert float(20.0 * np.log10(np.sqrt(np.mean(side_diff ** 2)) + 1e-12)) <= -120.0

    # 3. Transferred bass delta is >=99% confined below 160 Hz and leaves >=180 Hz harmony untouched
    delta_m = np.mean(eb - ob, axis=1)
    freqs = np.fft.rfftfreq(len(delta_m), 1.0 / sr)
    d_spec = np.abs(np.fft.rfft(delta_m)) ** 2
    assert float(np.sum(d_spec[freqs < 160.0]) / (np.sum(d_spec) + 1e-12)) >= 0.99

    oh_hi = np.abs(np.fft.rfft(np.mean(oh, axis=1)))[(freqs >= 180.0)]
    eh_hi = np.abs(np.fft.rfft(np.mean(eh, axis=1)))[(freqs >= 180.0)]
    hi_db_diff = float(20.0 * np.log10((np.linalg.norm(eh_hi) + 1e-12) / (np.linalg.norm(oh_hi) + 1e-12)))
    assert abs(hi_db_diff) < 0.01

    # 4. No click / slew-rate spikes introduced into harmony
    assert float(np.max(np.abs(np.diff(eh, axis=0)))) <= float(np.max(np.abs(np.diff(oh, axis=0)))) + 1e-3
