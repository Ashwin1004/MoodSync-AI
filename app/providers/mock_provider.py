"""Deterministic mock providers for zero-API-key unit, integration, and offline tests."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import soundfile as sf

from app.config import AppConfig
from app.providers.base import (
    GeneratedAudioAsset,
    MusicGenerationRequest,
    MusicProvider,
    SeparationOutput,
    SeparationProvider,
)

# Frequency tables (Hz) for root notes
_NOTE_FREQS = {
    "C": 261.63,
    "C#": 277.18,
    "DB": 277.18,
    "D": 293.66,
    "D#": 311.13,
    "EB": 311.13,
    "E": 329.63,
    "F": 349.23,
    "F#": 369.99,
    "GB": 369.99,
    "G": 392.00,
    "G#": 415.30,
    "AB": 415.30,
    "A": 440.00,
    "A#": 466.16,
    "BB": 466.16,
    "B": 493.88,
}


def _parse_key_to_root_hz_and_mode(key: Optional[str]) -> tuple[float, bool]:
    if not key:
        return 261.63, True
    parts = key.strip().split()
    note = parts[0].upper()
    is_minor = any("min" in p.lower() for p in parts[1:]) or note.endswith("M") and len(note) > 1
    note = note.rstrip("M")
    return _NOTE_FREQS.get(note, 261.63), not is_minor


def _energy_scale(energy: str) -> float:
    mapping = {
        "low": 0.45,
        "low_to_medium": 0.65,
        "medium": 0.80,
        "medium_to_high": 0.95,
        "high": 1.15,
    }
    return mapping.get(energy.lower(), 0.80)


class MockMusicProvider(MusicProvider):
    """Synthesizes deterministic, beat-aligned multi-instrument music without external APIs."""

    name = "mock"

    def __init__(self, config: Optional[AppConfig] = None):
        self.config = config

    def generate(self, request: MusicGenerationRequest, output_path: Path) -> GeneratedAudioAsset:
        t0 = time.perf_counter()
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        sr = request.sample_rate
        # Generate slightly longer raw track (+1.5s) to exercise Phase 1 duration trimming/ending logic
        raw_duration_s = request.duration_s + 1.5
        n_samples = int(round(raw_duration_s * sr))
        t = np.linspace(0.0, raw_duration_s, n_samples, endpoint=False, dtype=np.float64)

        tempo = float(request.tempo_bpm or 110.0)
        beat_period = 60.0 / tempo
        root_hz, is_major = _parse_key_to_root_hz_and_mode(request.key)
        third_ratio = 2 ** (4 / 12) if is_major else 2 ** (3 / 12)
        fifth_ratio = 2 ** (7 / 12)

        # Build time-varying section energy curve
        energy_curve = np.ones(n_samples, dtype=np.float64) * 0.80
        if request.sections:
            sorted_secs = sorted(request.sections, key=lambda s: s.start_s)
            for idx, sec in enumerate(sorted_secs):
                start_idx = max(0, min(n_samples, int(sec.start_s * sr)))
                end_s = sorted_secs[idx + 1].start_s if idx + 1 < len(sorted_secs) else raw_duration_s
                end_idx = max(start_idx, min(n_samples, int(end_s * sr)))
                energy_curve[start_idx:end_idx] = _energy_scale(sec.energy)

        # Smooth transitions across section points (40 ms cosine smoothing)
        win = max(1, int(0.04 * sr))
        kernel = np.ones(win) / win
        energy_curve = np.convolve(energy_curve, kernel, mode="same")

        rng = np.random.default_rng(request.seed if request.seed is not None else 42)

        # 1. Drums stem: kick on beat, snare on off-beats, subtle hi-hat subdivisions
        beat_phase = np.mod(t, beat_period)
        kick_env = np.exp(-16.0 * beat_phase)
        kick = 0.45 * np.sin(2.0 * np.pi * (95.0 * np.exp(-14.0 * beat_phase) + 38.0) * beat_phase) * kick_env

        half_beat_phase = np.mod(t + beat_period * 0.5, beat_period)
        snare_env = np.exp(-24.0 * half_beat_phase) * (np.mod(t, 2 * beat_period) >= beat_period * 0.9)
        snare = 0.22 * rng.standard_normal(n_samples) * snare_env

        sub_phase = np.mod(t, beat_period / 2.0)
        hat = 0.08 * rng.standard_normal(n_samples) * np.exp(-45.0 * sub_phase)
        drums_mono = (kick + snare + hat) * energy_curve

        # 2. Bass stem: root & fifth movement per bar (4 beats)
        bar_idx = np.floor(t / (4.0 * beat_period)).astype(int) % 4
        bass_mult = np.select([bar_idx == 0, bar_idx == 1, bar_idx == 2], [1.0, 0.75, 0.89], default=1.12)
        bass_hz = (root_hz / 4.0) * bass_mult
        bass_env = 0.5 + 0.5 * np.exp(-4.0 * beat_phase)
        bass_mono = (
            0.32 * np.sin(2.0 * np.pi * bass_hz * t) + 0.08 * np.sin(4.0 * np.pi * bass_hz * t)
        ) * bass_env * energy_curve

        # 3. Harmony stem: warm stereo triad chords + gentle arpeggiated melody
        arp_step = np.floor(t / (beat_period / 2.0)).astype(int) % 4
        arp_mult = np.select([arp_step == 0, arp_step == 1, arp_step == 2], [1.0, third_ratio, fifth_ratio], default=2.0)
        arp_env = np.exp(-5.0 * sub_phase)
        pad = (
            0.14 * np.sin(2.0 * np.pi * root_hz * t)
            + 0.11 * np.sin(2.0 * np.pi * (root_hz * third_ratio) * t)
            + 0.11 * np.sin(2.0 * np.pi * (root_hz * fifth_ratio) * t)
        )
        melody = 0.12 * np.sin(2.0 * np.pi * (root_hz * 2.0 * arp_mult) * t) * arp_env
        harmony_l = (pad + melody) * energy_curve
        harmony_r = (0.94 * pad + 1.04 * melody) * energy_curve

        drums = np.column_stack([drums_mono, drums_mono]).astype(np.float32)
        bass = np.column_stack([bass_mono, bass_mono]).astype(np.float32)
        harmony = np.column_stack([harmony_l, harmony_r]).astype(np.float32)

        mix = drums + bass + harmony
        peak = float(np.max(np.abs(mix)))
        if peak > 0.85:
            scale = 0.85 / peak
            drums *= scale
            bass *= scale
            harmony *= scale
            mix *= scale

        sf.write(str(output_path), mix, sr, subtype="PCM_24")

        # Save sidecar clean stems so MockSeparationProvider can retrieve them deterministically
        sidecar_dir = output_path.parent / f".mock_stems_{output_path.stem}"
        sidecar_dir.mkdir(parents=True, exist_ok=True)
        sf.write(str(sidecar_dir / "drums.wav"), drums, sr, subtype="PCM_24")
        sf.write(str(sidecar_dir / "bass.wav"), bass, sr, subtype="PCM_24")
        sf.write(str(sidecar_dir / "harmony.wav"), harmony, sr, subtype="PCM_24")
        (sidecar_dir / "meta.json").write_text(
            json.dumps({"tempo_bpm": tempo, "key": request.key or "C major", "seed": request.seed}),
            encoding="utf-8",
        )

        elapsed = round(time.perf_counter() - t0, 4)
        return GeneratedAudioAsset(
            audio_path=output_path,
            provider=self.name,
            model="synthetic_deterministic_v1",
            sample_rate=sr,
            duration_s=round(len(mix) / sr, 4),
            generation_time_s=elapsed,
            cost_estimate_usd=0.0,
            license_info={
                "commercial_use_permitted": True,
                "license": "Project-owned deterministic synthesizer (no third-party training data).",
                "ai_generated": False,
            },
            seed=request.seed,
            tempo_bpm=tempo,
            key=request.key or "C major",
            metadata={"sidecar_stems_dir": str(sidecar_dir)},
            warnings=["Generated with offline MockMusicProvider (no external AI API called)."],
        )


class MockSeparationProvider(SeparationProvider):
    """Mock stem separator using deterministic sidecar stems or HPSS+bass spectral decomposition for tests."""

    name = "mock"

    def __init__(self, config: Optional[AppConfig] = None):
        self.config = config

    def separate(
        self,
        input_wav_path: Path,
        stems_dir: Path,
        target_sample_rate: int = 48000,
    ) -> SeparationOutput:
        t0 = time.perf_counter()
        input_wav_path = Path(input_wav_path)
        stems_dir = Path(stems_dir)
        stems_dir.mkdir(parents=True, exist_ok=True)

        sidecar_dir = input_wav_path.parent / f".mock_stems_{input_wav_path.stem}"
        ref_data, ref_sr = sf.read(str(input_wav_path), dtype="float32", always_2d=True)
        n_frames = len(ref_data)

        saved: Dict[str, Path] = {}
        if sidecar_dir.exists() and (sidecar_dir / "drums.wav").exists():
            for name in ("drums", "bass", "harmony"):
                arr, _ = sf.read(str(sidecar_dir / f"{name}.wav"), dtype="float32", always_2d=True)
                arr = arr[:n_frames]
                dest = stems_dir / f"{name}.wav"
                sf.write(str(dest), arr, ref_sr, subtype="PCM_24")
                saved[name] = dest
        else:
            # Fallback deterministic percussive/bass/harmonic split for arbitrary test WAVs
            import librosa

            mono = np.mean(ref_data, axis=1)
            harm_mono, perc_mono = librosa.effects.hpss(mono)
            drums = np.column_stack([perc_mono, perc_mono]).astype(np.float32)

            # Extract low-frequency bass from harmonic component via FFT mask
            freqs = np.fft.rfftfreq(len(harm_mono), d=1.0 / ref_sr)
            spec = np.fft.rfft(harm_mono)
            bass_mask = 1.0 / (1.0 + (freqs / 180.0) ** 4)
            bass_mono = np.fft.irfft(spec * bass_mask, n=len(harm_mono)).astype(np.float32)
            harm_rest = (harm_mono - bass_mono).astype(np.float32)

            for name, arr in (
                ("drums", drums),
                ("bass", np.column_stack([bass_mono, bass_mono])),
                ("harmony", np.column_stack([harm_rest, harm_rest])),
            ):
                dest = stems_dir / f"{name}.wav"
                sf.write(str(dest), arr, ref_sr, subtype="PCM_24")
                saved[name] = dest

        elapsed = round(time.perf_counter() - t0, 4)
        return SeparationOutput(
            stems=saved,
            provider=self.name,
            model="mock_stem_splitter_v1",
            sample_rate=ref_sr,
            duration_s=round(n_frames / ref_sr, 4),
            separation_time_s=elapsed,
            cost_estimate_usd=0.0,
            license_info={"commercial_use_permitted": True, "license": "Internal test mock"},
            warnings=["Used MockSeparationProvider (for testing only)."],
        )
