"""Audio validation: duration, sample rate, LUFS, true peak, reconstruction error, and stem quality."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import librosa
import numpy as np
import soundfile as sf

from app.engine.loudness_manager import measure_integrated_lufs, measure_true_peak_dbtp

_PITCH_CLASSES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

SILENT_STEM_RMS_DBFS = -60.0
SOURCE_ENERGY_PRESENT_DBFS = -35.0


@dataclass
class AudioValidationReport:
    passed: bool
    checks: Dict[str, bool]
    requested_duration_s: float
    mix_duration_s: float
    max_duration_error_s: float
    sample_rate: int
    integrated_lufs: float
    true_peak_dbtp: float
    clipped_samples: int
    reconstruction_metrics: Dict[str, float]
    stem_metrics: Dict[str, Any]
    measured_tempo_bpm: float
    measured_key_estimate: str
    instrumental_check: Dict[str, Any] = field(default_factory=dict)
    source_role_energies_dbfs: Dict[str, float] = field(default_factory=dict)
    technical_validation_passed: bool = True
    stem_separation_passed: bool = True
    source_presence_passed: bool = True
    prompt_fidelity_passed: bool = True
    vocal_compliance_passed: bool = True
    requested_instruments: List[str] = field(default_factory=list)
    detected_instruments: List[str] = field(default_factory=list)
    missing_required_instruments: List[str] = field(default_factory=list)
    instrument_presence_checks: List[Dict[str, Any]] = field(default_factory=list)
    validation_errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def _estimate_tempo_and_key(audio: np.ndarray, sr: int) -> tuple[float, str]:
    mono = np.mean(audio, axis=1).astype(np.float32)
    if np.max(np.abs(mono)) < 1e-6:
        return 0.0, "unknown"
    tempo, _ = librosa.beat.beat_track(y=mono, sr=sr)
    tempo_val = float(np.atleast_1d(tempo)[0])

    chroma = librosa.feature.chroma_cqt(y=mono, sr=sr)
    chroma_mean = np.mean(chroma, axis=1)
    best_score = -np.inf
    best_key = "C major"
    for idx, pitch in enumerate(_PITCH_CLASSES):
        rolled_maj = np.roll(_MAJOR_PROFILE, idx)
        rolled_min = np.roll(_MINOR_PROFILE, idx)
        maj_corr = float(np.corrcoef(chroma_mean, rolled_maj)[0, 1])
        min_corr = float(np.corrcoef(chroma_mean, rolled_min)[0, 1])
        if maj_corr > best_score:
            best_score = maj_corr
            best_key = f"{pitch} major"
        if min_corr > best_score:
            best_score = min_corr
            best_key = f"{pitch} minor"
    return round(tempo_val, 1), best_key


def _analyze_mix_role_energies(mix_audio: np.ndarray, sr: int) -> Dict[str, float]:
    """Measure percussive, true bass (20-120 Hz), low-mid (120-200 Hz), and harmonic energy."""
    mono = np.mean(mix_audio, axis=1).astype(np.float32)
    if mono.size == 0 or np.max(np.abs(mono)) < 1e-7:
        return {
            "percussive_rms_dbfs": -120.0,
            "sub_bass_20_60hz_dbfs": -120.0,
            "bass_60_120hz_dbfs": -120.0,
            "low_bass_rms_dbfs": -120.0,
            "low_mid_120_200hz_dbfs": -120.0,
            "harmonic_mid_rms_dbfs": -120.0,
        }

    harm_mono, perc_mono = librosa.effects.hpss(mono)
    perc_rms_db = float(20.0 * np.log10(np.sqrt(np.mean(perc_mono ** 2)) + 1e-12))

    freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
    spec = np.fft.rfft(mono)
    sub_mask = (freqs >= 20.0) & (freqs < 60.0)
    bass60_mask = (freqs >= 60.0) & (freqs < 120.0)
    low_bass_mask = (freqs >= 20.0) & (freqs < 120.0)
    low_mid_mask = (freqs >= 120.0) & (freqs < 200.0)
    mid_mask = (freqs >= 200.0) & (freqs < 5000.0)

    def _band_db(fft_arr: np.ndarray, mask: np.ndarray) -> float:
        band_time = np.fft.irfft(fft_arr * mask, n=len(mono))
        return round(float(20.0 * np.log10(np.sqrt(np.mean(band_time ** 2)) + 1e-12)), 2)

    harm_spec = np.fft.rfft(harm_mono)
    return {
        "percussive_rms_dbfs": round(perc_rms_db, 2),
        "sub_bass_20_60hz_dbfs": _band_db(spec, sub_mask),
        "bass_60_120hz_dbfs": _band_db(spec, bass60_mask),
        "low_bass_rms_dbfs": _band_db(spec, low_bass_mask),
        "low_mid_120_200hz_dbfs": _band_db(spec, low_mid_mask),
        "harmonic_mid_rms_dbfs": _band_db(harm_spec, mid_mask),
    }


def _evaluate_instrumental_purity(
    mix_audio: np.ndarray,
    sr: int,
    separation_metadata: Optional[Dict[str, Any]],
    generation_metadata: Optional[Dict[str, Any]],
) -> tuple[Dict[str, Any], List[str], bool]:
    """Assess instrumental compliance honestly from API flags and vocal-mask acoustic measurements."""
    warnings: List[str] = []
    sep_meta = separation_metadata or {}
    gen_meta = generation_metadata or {}

    vocal_rms_db = sep_meta.get("vocal_mask_residual_dbfs")
    vocal_band_ratio = sep_meta.get("vocal_mask_speech_band_ratio")
    force_inst_flag = gen_meta.get("force_instrumental_api_flag_used")

    status = "inconclusive_requires_listening"
    passed = True

    if vocal_rms_db is not None:
        if vocal_rms_db < -40.0:
            status = "clean_low_vocal_mask_energy"
        elif vocal_rms_db < -22.0:
            status = "elevated_vocal_mask_energy_review_recommended"
            warnings.append(
                f"Neural vocal separation mask recorded {vocal_rms_db:.1f} dBFS (likely melodic lead bleed or "
                "soft vocalization); human listening review recommended."
            )
        else:
            # High energy in vocal mask + concentrated speech/singing formant band (300-3400 Hz)
            if vocal_band_ratio is not None and vocal_band_ratio >= 0.65:
                status = "possible_unintended_vocals_detected"
                passed = False
                warnings.append(
                    f"Neural vocal separation mask recorded high energy ({vocal_rms_db:.1f} dBFS) concentrated "
                    f"in the 300-3400 Hz vocal band ({vocal_band_ratio:.2f}); unintended vocals or speech may be present."
                )
            else:
                status = "elevated_vocal_mask_energy_review_recommended"
                warnings.append(
                    f"Neural vocal separation mask recorded {vocal_rms_db:.1f} dBFS; verify by listening that no vocals are present."
                )

    if force_inst_flag is False:
        warnings.append(
            "ElevenLabs composition_plan mode does not accept force_instrumental=true; instrumental-only "
            "output was steered via negative_styles and inline cues and checked post-separation."
        )

    report = {
        "status": status,
        "verification_scope": "automated_acoustic_only",
        "acoustic_check_method": (
            "neural_vocal_separation_mask_energy_and_band_ratio"
            if vocal_rms_db is not None
            else "unavailable_no_vocal_separation_mask"
        ),
        "acoustic_check_passed": bool(passed and vocal_rms_db is not None),
        "force_instrumental_api_flag_used": force_inst_flag,
        "vocal_mask_residual_dbfs": vocal_rms_db,
        "vocal_mask_speech_band_ratio": vocal_band_ratio,
        "human_listening_verified": False,
        "limitation_note": (
            "Acoustic vocal-mask metrics cannot substitute for full ASR or human listening on edge cases."
        ),
    }
    return report, warnings, passed


_BASS_INST_TERMS = ("bass", "sub bass", "upright bass", "double bass", "acoustic bass", "electric bass", "synth bass", "cello bass", "contrabass")
_DRUMS_INST_TERMS = ("drum", "drums", "percussion", "kick", "snare", "hi-hat", "hihat", "cymbal", "shaker", "tambourine", "timpani", "tabla", "conga", "bongo")


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _linear_norm(value: float, low: float, high: float) -> float:
    if high <= low:
        return 0.0
    return _clamp01((value - low) / (high - low))


def _map_instrument_to_stem_role(instrument: str) -> str:
    lower = instrument.strip().lower()
    if any(term in lower for term in _BASS_INST_TERMS):
        return "bass"
    if any(term in lower for term in _DRUMS_INST_TERMS):
        return "drums"
    return "harmony"


def _evaluate_instrument_presence(
    *,
    required_instruments: Optional[List[str]],
    optional_instruments: Optional[List[str]],
    excluded_instruments: Optional[List[str]],
    stem_metrics: Dict[str, Any],
    stem_acoustics: Dict[str, Dict[str, float]],
    role_energies: Dict[str, float],
) -> tuple[bool, bool, List[str], List[str], List[str], List[Dict[str, Any]], List[str], List[str]]:
    """Evaluate source presence, stem presence, and confidence for requested/optional/excluded instruments.

    Returns:
        `(source_presence_passed, prompt_fidelity_passed, requested, detected, missing_required, checks, errors, warnings)`
    """
    req_list = [i.strip().lower() for i in (required_instruments or []) if i and i.strip()]
    opt_list = [
        i.strip().lower()
        for i in (optional_instruments or [])
        if i and i.strip() and i.strip().lower() not in req_list
    ]
    excl_list = [i.strip().lower() for i in (excluded_instruments or []) if i and i.strip()]

    all_evaluated: List[tuple[str, bool]] = [(i, True) for i in req_list] + [(i, False) for i in opt_list]
    checks: List[Dict[str, Any]] = []
    detected: List[str] = []
    missing_required: List[str] = []
    source_missing_required: List[str] = []
    errors: List[str] = []
    warnings: List[str] = []

    bass_info = stem_metrics.get("bass", {})
    drums_info = stem_metrics.get("drums", {})
    harm_info = stem_metrics.get("harmony", {})

    bass_ac = stem_acoustics.get("bass", {})
    drums_ac = stem_acoustics.get("drums", {})
    harm_ac = stem_acoustics.get("harmony", {})

    low_bass_db = float(role_energies.get("low_bass_rms_dbfs", -120.0))
    bass_misassigned_ratio = float(role_energies.get("bass_misassigned_to_harmony_ratio", 0.0))
    bass_extraction_ratio = float(role_energies.get("bass_extraction_ratio", 0.0))
    corr_mb = float(role_energies.get("bass_corr_with_mix_20_120hz", 0.0))
    corr_mh = float(role_energies.get("harmony_corr_with_mix_20_120hz", 0.0))
    spec_cos_mb = float(role_energies.get("bass_spectral_cosine_20_120hz", 0.0))

    bass_source_present = low_bass_db >= -38.0
    bass_stem_active = bool(
        bass_info
        and not bass_info.get("is_silent", True)
        and float(bass_info.get("peak_dbfs", -120.0)) >= -45.0
        and float(bass_ac.get("low_band_ratio", 0.0)) >= 0.40
    )
    bass_misassigned = bool(
        bass_source_present
        and (bass_misassigned_ratio >= 0.50 or (corr_mh >= 0.70 and bass_misassigned_ratio >= 0.35))
        and bass_extraction_ratio < 0.25
    )
    bass_extracted = bool(
        bass_source_present
        and bass_stem_active
        and bass_extraction_ratio >= 0.15
        and corr_mb >= 0.45
        and spec_cos_mb >= 0.55
        and not (bass_misassigned_ratio >= 0.50 and bass_extraction_ratio < 0.25)
    )
    bass_stem_present = bass_extracted
    bass_present = bass_extracted
    bass_confidence = round(
        0.25 * _linear_norm(low_bass_db, -45.0, -22.0)
        + 0.25 * _linear_norm(bass_extraction_ratio, 0.05, 0.70)
        + 0.20 * _linear_norm(corr_mb, 0.25, 0.90)
        + 0.15 * _linear_norm(spec_cos_mb, 0.35, 0.92)
        + 0.15 * _linear_norm(float(bass_info.get("rms_dbfs", -120.0)), -65.0, -24.0),
        3,
    )
    if bass_present:
        bass_confidence = max(bass_confidence, 0.60)
    else:
        cap = 0.30 if bass_source_present else 0.15
        bass_confidence = min(bass_confidence, cap)

    perc_db = float(role_energies.get("percussive_rms_dbfs", -120.0))
    drums_source_present = perc_db >= -48.0
    drums_stem_present = bool(
        drums_info
        and not drums_info.get("is_silent", True)
        and float(drums_info.get("peak_dbfs", -120.0)) >= -45.0
        and float(drums_ac.get("crest_db", 0.0)) >= 4.0
    )
    drums_present = bool(drums_source_present and drums_stem_present)
    drums_confidence = round(
        0.35 * _linear_norm(perc_db, -55.0, -22.0)
        + 0.35 * _linear_norm(float(drums_info.get("rms_dbfs", -120.0)), -65.0, -24.0)
        + 0.15 * _linear_norm(float(drums_ac.get("crest_db", 0.0)), 3.0, 18.0)
        + 0.15 * _linear_norm(float(drums_ac.get("onset_std", 0.0)), 0.02, 0.40),
        3,
    )
    if drums_present:
        drums_confidence = max(drums_confidence, 0.60)
    elif not drums_stem_present:
        drums_confidence = min(drums_confidence, 0.30 if drums_source_present else 0.15)

    harm_db = float(role_energies.get("harmonic_mid_rms_dbfs", -120.0))
    harm_flatness = float(harm_ac.get("spectral_flatness", 1.0))
    harm_source_present = harm_db >= -48.0
    harm_stem_present = bool(harm_info and not harm_info.get("is_silent", True) and harm_flatness < 0.60)
    harmony_present = bool(harm_source_present and harm_stem_present)
    harmony_confidence = round(
        min(
            0.50,  # Honest cap: 4-stem separation merges pitched instruments into harmony.wav without timbre isolation
            0.40 * _linear_norm(harm_db, -55.0, -20.0)
            + 0.35 * _linear_norm(float(harm_info.get("rms_dbfs", -120.0)), -65.0, -20.0)
            + 0.25 * _linear_norm(1.0 - harm_flatness, 0.40, 0.98),
        ),
        3,
    )
    if not harmony_present:
        harmony_confidence = min(harmony_confidence, 0.25)

    for inst, is_required in all_evaluated:
        role = _map_instrument_to_stem_role(inst)
        harmonic_group_detected: Optional[bool] = None
        individual_instrument_verified = False
        dedicated_sub_key: Optional[str] = None
        stem_active = False
        extracted = False
        misassigned_flag = False
        if role == "bass":
            src_ok, stem_ok, present, conf = bass_source_present, bass_stem_present, bass_present, bass_confidence
            stem_active = bass_stem_active
            extracted = bass_extracted
            misassigned_flag = bass_misassigned
            verification_level = "dedicated_stem_and_source_acoustics"
            basis = (
                "mix_20_120hz + bass_extraction_ratio + source_stem_correlation + "
                "spectral_similarity + misassignment_ratio + bass_low_band_ratio"
            )
            evidence = {
                "stem_rms_dbfs": bass_info.get("rms_dbfs"),
                "stem_peak_dbfs": bass_info.get("peak_dbfs"),
                "stem_status": bass_info.get("status"),
                "stem_low_band_ratio": bass_ac.get("low_band_ratio"),
                "stem_onset_std": bass_ac.get("onset_std"),
                "source_true_bass_20_120hz_dbfs": low_bass_db,
                "source_low_mid_120_200hz_dbfs": role_energies.get("low_mid_120_200hz_dbfs"),
                "bass_extraction_ratio": bass_extraction_ratio,
                "bass_misassigned_to_harmony_ratio": bass_misassigned_ratio,
                "corr_mix_bass_20_120hz": corr_mb,
                "corr_mix_harmony_20_120hz": corr_mh,
                "spectral_cosine_20_120hz": spec_cos_mb,
            }
            limitation = (
                "Assesses bass presence and extraction from source 20-120 Hz energy, extraction ratio, "
                "source-to-stem waveform correlation, spectral similarity, and harmony-stem misassignment; "
                "cannot isolate upright vs electric bass timbre."
            )
        elif role == "drums":
            src_ok, stem_ok, present, conf = drums_source_present, drums_stem_present, drums_present, drums_confidence
            stem_active = drums_stem_present
            extracted = drums_present
            verification_level = "dedicated_stem_and_source_acoustics"
            basis = "hpss_percussive_rms + drums_stem_rms + crest_factor_db + onset_variation"
            evidence = {
                "stem_rms_dbfs": drums_info.get("rms_dbfs"),
                "stem_peak_dbfs": drums_info.get("peak_dbfs"),
                "stem_status": drums_info.get("status"),
                "stem_crest_db": drums_ac.get("crest_db"),
                "stem_onset_std": drums_ac.get("onset_std"),
                "source_percussive_rms_dbfs": perc_db,
            }
            limitation = (
                "Assesses drums/percussion from separated drums stem activity, crest factor, onset dynamics, and HPSS "
                "percussive energy; cannot distinguish specific kit or hand percussion instruments."
            )
        else:
            dedicated_sub_key = (
                "piano"
                if "piano" in inst and "piano" in stem_metrics
                else ("guitar" if "guitar" in inst and "guitar" in stem_metrics else None)
            )
            if dedicated_sub_key is not None:
                sub_info = stem_metrics[dedicated_sub_key]
                sub_ac = stem_acoustics.get(dedicated_sub_key, {})
                sub_flat = float(sub_ac.get("spectral_flatness", 1.0))
                sub_active = bool(not sub_info.get("is_silent", True) and sub_flat < 0.65)
                src_ok = bool(harm_source_present or sub_active)
                stem_ok = sub_active
                present = bool(src_ok and stem_ok)
                stem_active = sub_active
                extracted = present
                harmonic_group_detected = present
                individual_instrument_verified = present
                verification_level = "dedicated_six_stem_source"
                conf = round(
                    min(
                        0.92,
                        0.45 * _linear_norm(float(sub_info.get("rms_dbfs", -120.0)), -60.0, -20.0)
                        + 0.30 * _linear_norm(1.0 - sub_flat, 0.35, 0.98)
                        + 0.25 * _linear_norm(float(sub_ac.get("onset_std", 0.0)), 0.02, 0.45),
                    ),
                    3,
                )
                if present:
                    conf = max(conf, 0.60)
                else:
                    conf = min(conf, 0.25)
                basis = f"dedicated_{dedicated_sub_key}_stem_rms + spectral_tonality + onset_variation"
                evidence = {
                    "stem_rms_dbfs": sub_info.get("rms_dbfs"),
                    "stem_peak_dbfs": sub_info.get("peak_dbfs"),
                    "stem_status": sub_info.get("status"),
                    "stem_spectral_flatness": sub_flat,
                    "source_harmonic_mid_rms_dbfs": harm_db,
                }
                limitation = (
                    f"Measured from dedicated '{dedicated_sub_key}' stem returned by multi-stem separation; "
                    "still subject to cross-stem bleed on dense ensembles."
                )
            else:
                src_ok, stem_ok, present, conf = harm_source_present, harm_stem_present, harmony_present, harmony_confidence
                stem_active = harm_stem_present
                extracted = harmony_present
                harmonic_group_detected = harmony_present
                individual_instrument_verified = False
                verification_level = "harmonic_group_only"
                basis = "hpss_harmonic_mid_rms + harmony_stem_rms + spectral_tonality"
                evidence = {
                    "stem_rms_dbfs": harm_info.get("rms_dbfs"),
                    "stem_peak_dbfs": harm_info.get("peak_dbfs"),
                    "stem_status": harm_info.get("status"),
                    "stem_spectral_flatness": harm_ac.get("spectral_flatness"),
                    "source_harmonic_mid_rms_dbfs": harm_db,
                }
                limitation = (
                    "4-stem neural separation groups pitched instruments (e.g., piano, acoustic guitar, strings, synth) "
                    "into harmony.wav; harmonic group detected, but individual instrument timbre is unverified."
                )

        if present:
            if verification_level == "harmonic_group_only":
                status_str = "harmonic_group_detected_individual_unverified"
                if "harmonic_group" not in detected:
                    detected.append("harmonic_group")
            else:
                status_str = "detected"
                if inst not in detected:
                    detected.append(inst)
        elif role == "bass":
            if bass_misassigned:
                status_str = "separation_failure_misassigned"
            elif src_ok and not bass_stem_active:
                status_str = "separation_failure"
            elif bass_stem_active:
                status_str = "extraction_inconclusive"
            else:
                status_str = "absent_in_source"
        elif src_ok and not stem_ok:
            status_str = "separation_failure"
        elif stem_active and not src_ok:
            status_str = "extraction_inconclusive"
        else:
            status_str = "absent_in_source"

        if not present:
            if is_required:
                missing_required.append(inst)
                if not src_ok and status_str == "absent_in_source":
                    source_missing_required.append(inst)
                    errors.append(
                        f"Prompt fidelity failure: required instrument '{inst}' ({role} role) was not detected "
                        f"in generated source audio or separated '{role}' stem (confidence={conf}, evidence={evidence})."
                    )
                else:
                    errors.append(
                        f"Prompt fidelity failure: required instrument '{inst}' ({role} role) failed stem extraction "
                        f"(status={status_str}, RMS={evidence.get('stem_rms_dbfs')} dBFS, "
                        f"extraction_ratio={evidence.get('bass_extraction_ratio')}, confidence={conf})."
                    )
            else:
                warnings.append(
                    f"Optional/inferred instrument '{inst}' ({role} role) was not detected (status={status_str}, "
                    f"confidence={conf}); prompt_fidelity_passed unaffected."
                )

        check_entry: Dict[str, Any] = {
            "instrument": inst,
            "requested": is_required,
            "required": is_required,
            "mapped_stem": role,
            "extracted_stem": dedicated_sub_key if (role == "harmony" and dedicated_sub_key is not None) else role,
            "source_present": src_ok,
            "stem_active": stem_active,
            "stem_present": stem_ok,
            "extracted": extracted,
            "misassigned_to_other_stem": misassigned_flag,
            "present": present,
            "status": status_str,
            "confidence": conf,
            "confidence_basis": basis,
            "verification_level": verification_level,
            "individual_instrument_verified": individual_instrument_verified,
            "group_only_verification": verification_level == "harmonic_group_only",
            "evidence": evidence,
            "limitation_note": limitation,
        }
        if harmonic_group_detected is not None:
            check_entry["harmonic_group_detected"] = harmonic_group_detected
        checks.append(check_entry)

    # Explicitly record unrequested/excluded core separation roles (e.g. bass/drums omitted by prompt)
    if required_instruments is not None or optional_instruments is not None or excluded_instruments is not None:
        covered_roles = {_map_instrument_to_stem_role(i) for i, _ in all_evaluated}
        for core_role in ("bass", "drums"):
            is_excluded_role = any(_map_instrument_to_stem_role(e) == core_role for e in excl_list)
            if core_role not in covered_roles or is_excluded_role:
                role_info = stem_metrics.get(core_role, {})
                role_src_present = bass_source_present if core_role == "bass" else drums_source_present
                already_listed_as_excluded = any(
                    chk.get("mapped_stem") == core_role and chk.get("status") == "not_requested"
                    for chk in checks
                )
                if not already_listed_as_excluded and role_info:
                    checks.append(
                        {
                            "instrument": core_role,
                            "requested": False,
                            "required": False,
                            "excluded": is_excluded_role,
                            "mapped_stem": core_role,
                            "extracted_stem": core_role,
                            "source_present": bool(role_src_present),
                            "stem_active": not bool(role_info.get("is_silent", True))
                            and not bool(role_info.get("is_nearly_silent", False)),
                            "stem_present": False,
                            "extracted": False,
                            "misassigned_to_other_stem": False,
                            "present": False,
                            "status": "not_requested",
                            "confidence": 0.0,
                            "confidence_basis": "instrument_plan_exclusion_and_request_scope",
                            "verification_level": "not_requested",
                            "individual_instrument_verified": False,
                            "group_only_verification": False,
                            "harmonic_group_detected": None,
                            "evidence": {
                                "stem_rms_dbfs": role_info.get("rms_dbfs"),
                                "stem_peak_dbfs": role_info.get("peak_dbfs"),
                                "stem_status": role_info.get("status"),
                                "source_role_rms_dbfs": role_info.get("source_role_rms_dbfs"),
                            },
                            "limitation_note": (
                                f"'{core_role}' was {'explicitly excluded' if is_excluded_role else 'not requested'} "
                                "by the user prompt; separation validation is skipped."
                            ),
                        }
                    )

    for ex in excl_list:
        role = _map_instrument_to_stem_role(ex)
        if role == "drums" and drums_present and drums_confidence >= 0.70 and float(drums_info.get("rms_dbfs", -120.0)) >= -35.0:
            warnings.append(
                f"Prompt excluded '{ex}', but significant drums activity remained in drums.wav "
                f"(RMS={drums_info.get('rms_dbfs')} dBFS, confidence={drums_confidence})."
            )
        elif role == "bass" and bass_present and bass_confidence >= 0.70 and float(bass_info.get("rms_dbfs", -120.0)) >= -35.0:
            warnings.append(
                f"Prompt excluded '{ex}', but significant bass activity remained in bass.wav "
                f"(RMS={bass_info.get('rms_dbfs')} dBFS, confidence={bass_confidence})."
            )

    source_presence_passed = len(source_missing_required) == 0
    prompt_fidelity_passed = len(missing_required) == 0
    return (
        source_presence_passed,
        prompt_fidelity_passed,
        req_list,
        detected,
        missing_required,
        checks,
        errors,
        warnings,
    )


class AudioValidator:
    """Measures and verifies technical audio gates and prompt instrument fidelity."""

    def validate(
        self,
        mix_wav_path: Path,
        mix_mp3_path: Path,
        stems: Dict[str, Path],
        stem_gains: Dict[str, float],
        requested_duration_s: float,
        target_sample_rate: int = 48000,
        target_lufs: float = -16.0,
        loudness_tolerance_lu: float = 1.0,
        max_true_peak_dbtp: float = -1.0,
        duration_tolerance_s: float = 0.05,
        separation_metadata: Optional[Dict[str, Any]] = None,
        generation_metadata: Optional[Dict[str, Any]] = None,
        required_instruments: Optional[List[str]] = None,
        optional_instruments: Optional[List[str]] = None,
        excluded_instruments: Optional[List[str]] = None,
    ) -> AudioValidationReport:
        warnings: List[str] = []
        mix_audio, mix_sr = sf.read(str(mix_wav_path), dtype="float64", always_2d=True)
        mix_dur = len(mix_audio) / mix_sr

        lufs = measure_integrated_lufs(mix_audio, mix_sr)
        tp_dbtp = measure_true_peak_dbtp(mix_audio)
        clipped = int(np.sum(np.abs(mix_audio) > 1.0))

        mp3_info = sf.info(str(mix_mp3_path))
        mp3_dur_err = abs(float(mp3_info.duration) - requested_duration_s)

        role_energies = _analyze_mix_role_energies(mix_audio, mix_sr)
        reconstructed = np.zeros_like(mix_audio)
        stem_metrics: Dict[str, Any] = {}
        stem_acoustics: Dict[str, Dict[str, float]] = {}
        duration_errors = [abs(mix_dur - requested_duration_s), mp3_dur_err]
        sr_ok = int(mix_sr) == int(target_sample_rate)

        mix_mono = np.mean(mix_audio, axis=1).astype(np.float32)
        mix_freqs = np.fft.rfftfreq(len(mix_mono), d=1.0 / mix_sr) if mix_mono.size > 0 else np.array([])
        mix_spec_low = (
            np.fft.rfft(mix_mono) * ((mix_freqs >= 20.0) & (mix_freqs < 120.0))
            if mix_mono.size > 0
            else np.array([])
        )
        mix_low_20_120 = np.fft.irfft(mix_spec_low, n=len(mix_mono)) if mix_mono.size > 0 else np.array([])

        stem_low_signals: Dict[str, tuple[np.ndarray, np.ndarray]] = {}
        silent_stems: List[str] = []
        separation_failures: List[str] = []

        has_instrument_plan = any(
            x is not None for x in (required_instruments, optional_instruments, excluded_instruments)
        )
        req_lower = [r.strip().lower() for r in (required_instruments or []) if r and r.strip()]
        opt_lower = [o.strip().lower() for o in (optional_instruments or []) if o and o.strip()]
        excl_lower = [e.strip().lower() for e in (excluded_instruments or []) if e and e.strip()]

        if has_instrument_plan:
            bass_excluded = any(_map_instrument_to_stem_role(e) == "bass" for e in excl_lower)
            drums_excluded = any(_map_instrument_to_stem_role(e) == "drums" for e in excl_lower)
            bass_requested = (not bass_excluded) and any(_map_instrument_to_stem_role(r) == "bass" for r in req_lower)
            drums_requested = (not drums_excluded) and any(_map_instrument_to_stem_role(r) == "drums" for r in req_lower)
            harmony_requested = any(_map_instrument_to_stem_role(i) == "harmony" for i in (req_lower + opt_lower))
        else:
            bass_excluded = False
            drums_excluded = False
            bass_requested = True
            drums_requested = True
            harmony_requested = True

        for name, path in stems.items():
            s_arr, s_sr = sf.read(str(path), dtype="float64", always_2d=True)
            s_dur = len(s_arr) / s_sr
            dur_err = abs(s_dur - requested_duration_s)
            duration_errors.append(dur_err)
            if int(s_sr) != target_sample_rate:
                sr_ok = False
            gain = float(stem_gains.get(name, 1.0))
            n = min(len(reconstructed), len(s_arr))
            reconstructed[:n] += s_arr[:n] * gain

            rms_db = float(20.0 * np.log10(np.sqrt(np.mean(s_arr ** 2)) + 1e-12))
            peak_db = float(20.0 * np.log10(np.max(np.abs(s_arr)) + 1e-12))
            is_silent = rms_db < SILENT_STEM_RMS_DBFS
            is_nearly_silent = rms_db < -48.0

            s_mono = np.mean(s_arr, axis=1).astype(np.float32)
            ac_info: Dict[str, float] = {"crest_db": round(peak_db - rms_db, 2)}
            if s_mono.size > 0 and not is_silent:
                onset_env = librosa.onset.onset_strength(y=s_mono, sr=s_sr)
                ac_info["onset_std"] = round(float(np.std(onset_env)), 4)
            else:
                ac_info["onset_std"] = 0.0

            if s_mono.size > 0:
                s_freqs = np.fft.rfftfreq(len(s_mono), d=1.0 / s_sr)
                s_spec = np.fft.rfft(s_mono)
                s_sub_20_60 = np.fft.irfft(s_spec * ((s_freqs >= 20.0) & (s_freqs < 60.0)), n=len(s_mono))
                s_b60_120 = np.fft.irfft(s_spec * ((s_freqs >= 60.0) & (s_freqs < 120.0)), n=len(s_mono))
                s_low_spec = s_spec * ((s_freqs >= 20.0) & (s_freqs < 120.0))
                s_low_20_120 = np.fft.irfft(s_low_spec, n=len(s_mono))
                ac_info["band_20_60hz_dbfs"] = round(
                    float(20.0 * np.log10(np.sqrt(np.mean(s_sub_20_60 ** 2)) + 1e-12)), 2
                )
                ac_info["band_60_120hz_dbfs"] = round(
                    float(20.0 * np.log10(np.sqrt(np.mean(s_b60_120 ** 2)) + 1e-12)), 2
                )
                ac_info["band_20_120hz_dbfs"] = round(
                    float(20.0 * np.log10(np.sqrt(np.mean(s_low_20_120 ** 2)) + 1e-12)), 2
                )
                stem_low_signals[name] = (s_low_20_120, np.abs(s_low_spec))
            else:
                ac_info["band_20_60hz_dbfs"] = -120.0
                ac_info["band_60_120hz_dbfs"] = -120.0
                ac_info["band_20_120hz_dbfs"] = -120.0

            if name == "bass" and s_mono.size > 0 and not is_silent:
                s_power = np.abs(s_spec) ** 2
                low_ratio = float(np.sum(s_power[s_freqs < 250.0]) / (np.sum(s_power) + 1e-12))
                ac_info["low_band_ratio"] = round(low_ratio, 4)
            elif name in ("harmony", "guitar", "piano") and s_mono.size > 0 and not is_silent:
                flatness = float(np.mean(librosa.feature.spectral_flatness(y=s_mono)))
                ac_info["spectral_flatness"] = round(flatness, 4)
            stem_acoustics[name] = ac_info

            if name == "drums":
                src_energy = role_energies["percussive_rms_dbfs"]
                stem_requested = drums_requested
                stem_excluded = drums_excluded
            elif name == "bass":
                src_energy = role_energies["low_bass_rms_dbfs"]
                stem_requested = bass_requested
                stem_excluded = bass_excluded
            elif name in ("guitar", "piano"):
                src_energy = role_energies["harmonic_mid_rms_dbfs"]
                stem_requested = any(name in r for r in req_lower) if has_instrument_plan else True
                stem_excluded = any(name in e for e in excl_lower)
            else:
                src_energy = role_energies["harmonic_mid_rms_dbfs"]
                stem_requested = harmony_requested
                stem_excluded = False

            silence_status = "active" if stem_requested else "not_requested"
            if is_silent:
                silent_stems.append(name)
                if not stem_requested:
                    silence_status = "not_requested"
                    warnings.append(
                        f"Stem '{name}' is silent ({rms_db:.2f} dBFS) and was "
                        f"{'explicitly excluded' if stem_excluded else 'not requested'}; no separation failure raised."
                    )
                elif name == "harmony" or src_energy >= SOURCE_ENERGY_PRESENT_DBFS:
                    silence_status = "separation_failure"
                    separation_failures.append(name)
                    warnings.append(
                        f"Stem '{name}' is effectively silent ({rms_db:.2f} dBFS < {SILENT_STEM_RMS_DBFS:.0f} dBFS) "
                        f"despite active source energy ({src_energy:.1f} dBFS); indicates stem separation failure."
                    )
                else:
                    silence_status = "instrument_absent_in_source"
                    if name == "bass":
                        warnings.append(
                            f"Stem 'bass' RMS is {rms_db:.2f} dBFS (< {SILENT_STEM_RMS_DBFS:.0f} dBFS). "
                            f"True bass (20-120 Hz) energy in mix is {src_energy:.1f} dBFS "
                            f"(120-200 Hz guitar/piano low-mid energy: {role_energies['low_mid_120_200hz_dbfs']:.1f} dBFS), "
                            "indicating no distinct bass instrument was present below 120 Hz in the source audio."
                        )
                    else:
                        warnings.append(
                            f"Stem '{name}' RMS is {rms_db:.2f} dBFS (< {SILENT_STEM_RMS_DBFS:.0f} dBFS). "
                            f"Mix source energy for this role is also low ({src_energy:.1f} dBFS), indicating the "
                            "instrument was intentionally absent or minimal in the generated audio."
                        )
            elif not stem_requested:
                silence_status = "not_requested"
                if name == "drums" and is_nearly_silent:
                    warnings.append(
                        f"Stem 'drums' residual RMS is {rms_db:.2f} dBFS (< -48 dBFS) while drums/percussion "
                        f"were {'explicitly excluded' if stem_excluded else 'not requested'}; treated as low-level residual bleed."
                    )

            stem_metrics[name] = {
                "sample_rate": int(s_sr),
                "duration_s": round(s_dur, 4),
                "duration_error_s": round(dur_err, 5),
                "rms_dbfs": round(rms_db, 2),
                "peak_dbfs": round(peak_db, 2),
                "source_role_rms_dbfs": src_energy,
                "is_silent": is_silent,
                "is_nearly_silent": is_nearly_silent,
                "requested": stem_requested,
                "excluded": stem_excluded,
                "status": silence_status,
            }

        def _safe_pearson_and_spec_cos(stem_name: str) -> tuple[float, float]:
            if mix_low_20_120.size == 0 or stem_name not in stem_low_signals:
                return 0.0, 0.0
            s_wave, s_mag = stem_low_signals[stem_name]
            n_cmp = min(len(mix_low_20_120), len(s_wave))
            if n_cmp == 0:
                return 0.0, 0.0
            mw = mix_low_20_120[:n_cmp]
            sw = s_wave[:n_cmp]
            std_m = float(np.std(mw))
            std_s = float(np.std(sw))
            corr = float(np.mean((mw - np.mean(mw)) * (sw - np.mean(sw))) / (std_m * std_s)) if (std_m > 1e-9 and std_s > 1e-9) else 0.0
            mm = np.abs(mix_spec_low)
            n_sp = min(len(mm), len(s_mag))
            mm_sub = mm[:n_sp]
            sm_sub = s_mag[:n_sp]
            denom = float(np.linalg.norm(mm_sub) * np.linalg.norm(sm_sub))
            spec_cos = float(np.dot(mm_sub, sm_sub) / denom) if denom > 1e-12 else 0.0
            return round(corr, 4), round(spec_cos, 4)

        corr_mb, spec_cos_mb = _safe_pearson_and_spec_cos("bass")
        corr_mh, _ = _safe_pearson_and_spec_cos("harmony")

        src_bass_pow = 10.0 ** (role_energies["low_bass_rms_dbfs"] / 10.0)
        bass_stem_low_db = float(stem_acoustics.get("bass", {}).get("band_20_120hz_dbfs", -120.0))
        harm_stem_low_db = float(stem_acoustics.get("harmony", {}).get("band_20_120hz_dbfs", -120.0))
        bass_extraction_ratio = round(min(1.0, (10.0 ** (bass_stem_low_db / 10.0)) / (src_bass_pow + 1e-12)), 4)
        bass_misassigned_ratio = round(min(1.0, (10.0 ** (harm_stem_low_db / 10.0)) / (src_bass_pow + 1e-12)), 4)
        role_energies["bass_in_bass_stem_20_60hz_dbfs"] = float(stem_acoustics.get("bass", {}).get("band_20_60hz_dbfs", -120.0))
        role_energies["bass_in_bass_stem_60_120hz_dbfs"] = float(stem_acoustics.get("bass", {}).get("band_60_120hz_dbfs", -120.0))
        role_energies["bass_in_bass_stem_20_120hz_dbfs"] = bass_stem_low_db
        role_energies["bass_in_harmony_20_60hz_dbfs"] = float(stem_acoustics.get("harmony", {}).get("band_20_60hz_dbfs", -120.0))
        role_energies["bass_in_harmony_60_120hz_dbfs"] = float(stem_acoustics.get("harmony", {}).get("band_60_120hz_dbfs", -120.0))
        role_energies["bass_in_harmony_20_120hz_dbfs"] = harm_stem_low_db
        role_energies["bass_extraction_ratio"] = bass_extraction_ratio
        role_energies["bass_misassigned_to_harmony_ratio"] = bass_misassigned_ratio
        role_energies["bass_corr_with_mix_20_120hz"] = corr_mb
        role_energies["harmony_corr_with_mix_20_120hz"] = corr_mh
        role_energies["bass_spectral_cosine_20_120hz"] = spec_cos_mb
        if "bass" in stem_metrics:
            stem_metrics["bass"]["extraction_ratio"] = bass_extraction_ratio
            stem_metrics["bass"]["misassigned_to_harmony_ratio"] = bass_misassigned_ratio
            stem_metrics["bass"]["corr_with_mix_20_120hz"] = corr_mb
            stem_metrics["bass"]["spectral_cosine_20_120hz"] = spec_cos_mb
            src_bass_active = role_energies["low_bass_rms_dbfs"] >= -38.0
            bass_misassigned_gate = (
                src_bass_active
                and (bass_misassigned_ratio >= 0.50 or (corr_mh >= 0.70 and bass_misassigned_ratio >= 0.35))
                and bass_extraction_ratio < 0.25
            )
            if not bass_requested:
                stem_metrics["bass"]["status"] = "not_requested"
                if bass_misassigned_gate:
                    warnings.append(
                        f"No bass instrument was requested; 60-120 Hz energy ({role_energies['low_bass_rms_dbfs']:.1f} dBFS) "
                        f"in 'harmony.wav' ({harm_stem_low_db:.1f} dBFS, corr={corr_mh:.3f}) is treated as "
                        "low-register harmonic content (e.g., cello/strings/piano) rather than a bass separation failure."
                    )
            elif bass_misassigned_gate:
                stem_metrics["bass"]["status"] = "separation_failure_misassigned"
                if "bass" not in separation_failures:
                    separation_failures.append("bass")
                warnings.append(
                    f"Source 20-120 Hz bass energy ({role_energies['low_bass_rms_dbfs']:.1f} dBFS) was routed mostly "
                    f"into 'harmony' ('other.wav', {harm_stem_low_db:.1f} dBFS, ratio={bass_misassigned_ratio:.2%}, "
                    f"corr={corr_mh:.3f}) rather than 'bass.wav' (extraction_ratio={bass_extraction_ratio:.4f}, "
                    f"corr={corr_mb:.3f})."
                )
            elif not stem_metrics["bass"]["is_silent"] and (
                (src_bass_active and (bass_extraction_ratio < 0.15 or corr_mb < 0.45 or spec_cos_mb < 0.55))
                or (not src_bass_active and float(stem_acoustics.get("bass", {}).get("low_band_ratio", 0.0)) >= 0.40)
            ):
                if stem_metrics["bass"]["is_silent"] is False and (corr_mb < 0.45 or spec_cos_mb < 0.55 or bass_extraction_ratio < 0.15):
                    stem_metrics["bass"]["status"] = "extraction_inconclusive"
                    warnings.append(
                        f"Bass stem is non-silent ({stem_metrics['bass']['rms_dbfs']:.1f} dBFS) but extraction evidence "
                        f"is inconclusive (extraction_ratio={bass_extraction_ratio:.4f}, corr={corr_mb:.3f}, "
                        f"spectral_cosine={spec_cos_mb:.3f})."
                    )

        non_silent_count = len(stems) - len(silent_stems)
        requested_core_stems = [
            s
            for s in ("harmony", "bass", "drums")
            if s in stems
            and (
                (s == "harmony" and harmony_requested)
                or (s == "bass" and bass_requested)
                or (s == "drums" and drums_requested)
            )
        ]
        min_expected_active = (
            min(2, max(1, len(requested_core_stems)))
            if has_instrument_plan
            else (2 if len(stems) >= 3 else 1)
        )
        if non_silent_count < min_expected_active:
            separation_failures.append("insufficient_active_stems")
            warnings.append(
                f"Only {non_silent_count} of {len(stems)} stems have RMS >= {SILENT_STEM_RMS_DBFS:.0f} dBFS "
                f"(minimum {min_expected_active} expected for requested arrangement); separation output is unusable."
            )

        diff = mix_audio - reconstructed
        rmse = float(np.sqrt(np.mean(diff ** 2)))
        mix_rms = float(np.sqrt(np.mean(mix_audio ** 2)))
        recon_snr_db = float(20.0 * np.log10((mix_rms + 1e-12) / (rmse + 1e-12)))
        max_abs_err = float(np.max(np.abs(diff)))

        inst_report, inst_warnings, inst_ok = _evaluate_instrumental_purity(
            mix_audio, mix_sr, separation_metadata, generation_metadata
        )
        warnings.extend(inst_warnings)

        max_dur_err = max(duration_errors)
        checks = {
            "exact_duration_within_tolerance": max_dur_err <= duration_tolerance_s,
            "sample_rate_matches": sr_ok,
            "at_least_three_stems": len(stems) >= 3,
            "no_stem_separation_failure": len(separation_failures) == 0,
            "loudness_within_1lu": abs(lufs - target_lufs) <= loudness_tolerance_lu if np.isfinite(lufs) else False,
            "true_peak_within_limit": tp_dbtp <= max_true_peak_dbtp,
            "no_clipping": clipped == 0,
            "stem_sum_matches_mix": recon_snr_db >= 40.0,
            "no_unintended_vocals_detected": inst_ok,
        }

        validation_errors: List[str] = []
        if not checks["exact_duration_within_tolerance"]:
            err_msg = f"Duration error {max_dur_err:.4f}s exceeds tolerance {duration_tolerance_s}s."
            validation_errors.append(err_msg)
            warnings.append(err_msg)
        if not checks["sample_rate_matches"]:
            err_msg = f"Audio sample rate does not match target {target_sample_rate} Hz."
            validation_errors.append(err_msg)
            warnings.append(err_msg)
        if not checks["at_least_three_stems"]:
            err_msg = f"Expected at least 3 separated stems, got {len(stems)}."
            validation_errors.append(err_msg)
            warnings.append(err_msg)
        if not checks["no_stem_separation_failure"]:
            for failed_stem in separation_failures:
                sm = stem_metrics.get(failed_stem)
                if sm:
                    validation_errors.append(
                        f"Stem '{failed_stem}' separation failure: RMS {sm['rms_dbfs']:.2f} dBFS "
                        f"despite active source role energy ({sm['source_role_rms_dbfs']:.1f} dBFS)."
                    )
                else:
                    validation_errors.append(
                        f"Stem separation unusable: fewer than 2 active stems out of {len(stems)}."
                    )
        if not checks["loudness_within_1lu"]:
            err_msg = f"Integrated loudness {lufs:.2f} LUFS is outside {target_lufs} +- {loudness_tolerance_lu} LU."
            validation_errors.append(err_msg)
            warnings.append(err_msg)
        if not checks["true_peak_within_limit"]:
            err_msg = f"True peak {tp_dbtp:.2f} dBTP exceeds {max_true_peak_dbtp} dBTP."
            validation_errors.append(err_msg)
            warnings.append(err_msg)
        if not checks["no_clipping"]:
            validation_errors.append(f"Detected {clipped} clipped samples in mix WAV.")
        if not checks["stem_sum_matches_mix"]:
            validation_errors.append(
                f"Stem reconstruction SNR {recon_snr_db:.2f} dB is below minimum 40.0 dB threshold."
            )
        if not checks["no_unintended_vocals_detected"]:
            validation_errors.append(
                f"Possible unintended vocals detected by acoustic vocal mask ({inst_report.get('vocal_mask_residual_dbfs')} dBFS)."
            )

        technical_passed = all(checks.values())
        stem_separation_passed = bool(checks["no_stem_separation_failure"] and checks["at_least_three_stems"])
        vocal_compliance_passed = bool(checks["no_unintended_vocals_detected"])
        (
            source_presence_passed,
            prompt_fidelity_passed,
            req_instruments,
            det_instruments,
            missing_req,
            presence_checks,
            pf_errors,
            pf_warnings,
        ) = _evaluate_instrument_presence(
            required_instruments=required_instruments,
            optional_instruments=optional_instruments,
            excluded_instruments=excluded_instruments,
            stem_metrics=stem_metrics,
            stem_acoustics=stem_acoustics,
            role_energies=role_energies,
        )
        # A requested instrument present in source that failed stem extraction must not count as delivered
        if any(
            chk.get("required") and chk.get("source_present") and not chk.get("extracted", chk.get("present"))
            for chk in presence_checks
        ):
            stem_separation_passed = False
        validation_errors.extend(pf_errors)
        warnings.extend(pf_errors)
        warnings.extend(pf_warnings)

        overall_passed = bool(technical_passed and prompt_fidelity_passed)
        measured_tempo, measured_key = _estimate_tempo_and_key(mix_audio, mix_sr)

        return AudioValidationReport(
            passed=overall_passed,
            checks=checks,
            requested_duration_s=requested_duration_s,
            mix_duration_s=round(mix_dur, 4),
            max_duration_error_s=round(max_dur_err, 5),
            sample_rate=int(mix_sr),
            integrated_lufs=round(lufs, 3) if np.isfinite(lufs) else -70.0,
            true_peak_dbtp=round(tp_dbtp, 3),
            clipped_samples=clipped,
            reconstruction_metrics={
                "rmse": round(rmse, 8),
                "snr_db": round(recon_snr_db, 2),
                "max_abs_error": round(max_abs_err, 8),
            },
            stem_metrics=stem_metrics,
            measured_tempo_bpm=measured_tempo,
            measured_key_estimate=measured_key,
            instrumental_check=inst_report,
            source_role_energies_dbfs=role_energies,
            technical_validation_passed=technical_passed,
            stem_separation_passed=stem_separation_passed,
            source_presence_passed=source_presence_passed,
            prompt_fidelity_passed=prompt_fidelity_passed,
            vocal_compliance_passed=vocal_compliance_passed,
            requested_instruments=req_instruments,
            detected_instruments=det_instruments,
            missing_required_instruments=missing_req,
            instrument_presence_checks=presence_checks,
            validation_errors=list(dict.fromkeys(validation_errors)),
            warnings=list(dict.fromkeys(warnings)),
        )
