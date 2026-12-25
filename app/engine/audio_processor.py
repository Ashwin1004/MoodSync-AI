"""Audio conditioning: DC removal, anti-click smoothing, seamless looping, and voiceover ducking."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import soundfile as sf
from scipy.ndimage import maximum_filter1d, uniform_filter1d

from app.config import AudioProcessingError
from app.providers.base import SectionSpec


@dataclass
class AudioProcessingSummary:
    stems: Dict[str, Path]
    steps_applied: List[str]
    loopable: bool
    loop_crossfade_s: float = 0.0
    ducking_applied: bool = False
    ducking_curve: Optional[List[Dict[str, float]]] = None


class AudioProcessor:
    """Applies synchronous conditioning across stems so mix == sum(stems) always holds."""

    def process_stems(
        self,
        stems: Dict[str, Path],
        sample_rate: int,
        sections: Optional[List[SectionSpec]] = None,
        loopable: bool = False,
        tempo_bpm: float = 110.0,
    ) -> AudioProcessingSummary:
        if not stems:
            raise AudioProcessingError("No stems passed to AudioProcessor.")

        steps: List[str] = ["dc_offset_removal"]
        arrays: Dict[str, np.ndarray] = {}
        for name, path in stems.items():
            data, sr = sf.read(str(path), dtype="float64", always_2d=True)
            if sr != sample_rate:
                raise AudioProcessingError(f"Stem '{name}' SR {sr} != {sample_rate}.")
            # Remove tiny DC offset per channel without altering AC waveform alignment
            data = data - np.mean(data, axis=0, keepdims=True)
            arrays[name] = data

        # Smooth micro-envelope at section change boundaries (20 ms tiny cosine notch-free cross-blend)
        # Note: applied identically to all stems so stem-sum invariant is strictly preserved.
        if sections and len(sections) > 1:
            n_frames = len(next(iter(arrays.values())))
            boundary_env = np.ones(n_frames, dtype=np.float64)
            half_win = max(1, int(0.012 * sample_rate))
            for sec in sections[1:]:
                idx = int(round(sec.start_s * sample_rate))
                if half_win < idx < n_frames - half_win:
                    dip = 1.0 - 0.06 * np.hanning(2 * half_win)
                    boundary_env[idx - half_win : idx + half_win] *= dip
            for name in arrays:
                arrays[name] *= boundary_env[:, None]
            steps.append("section_boundary_declick_smoothing")

        loop_xfade_s = 0.0
        if loopable:
            # Make end blend seamlessly into start using an equal-power loop crossfade
            # over 1 beat (clamped to <= 15% of track length) applied identically to every stem.
            n_frames = len(next(iter(arrays.values())))
            beat_s = 60.0 / max(40.0, tempo_bpm)
            xfade_frames = min(int(round(beat_s * sample_rate)), max(1, int(0.15 * n_frames)))
            if xfade_frames > 16:
                t = np.linspace(0.0, 1.0, xfade_frames)[:, None]
                fade_out = np.sqrt(1.0 - t)
                fade_in = np.sqrt(t)
                for name, arr in arrays.items():
                    head = arr[:xfade_frames].copy()
                    tail = arr[-xfade_frames:].copy()
                    # Blend head into tail and tail-continuation into head
                    blended = tail * fade_out + head * fade_in
                    arr[-xfade_frames:] = blended
                    # Also smooth very first 10ms to match final sample amplitude cleanly
                    micro = min(int(0.01 * sample_rate), xfade_frames)
                    w = np.linspace(0.0, 1.0, micro)[:, None]
                    arr[:micro] = arr[:micro] * w + arr[-micro:] * (1.0 - w)
                loop_xfade_s = round(xfade_frames / sample_rate, 4)
                steps.append(f"seamless_equal_power_loop_crossfade_{loop_xfade_s}s")

        for name, path in stems.items():
            sf.write(str(path), arrays[name].astype(np.float32), sample_rate, subtype="PCM_24")

        return AudioProcessingSummary(
            stems=stems,
            steps_applied=steps,
            loopable=loopable,
            loop_crossfade_s=loop_xfade_s,
        )

    def duck_mix_under_narration(
        self,
        mix_wav_path: Path,
        narration_wav_path: Path,
        output_ducked_path: Path,
        duck_db: float = -11.0,
        threshold_db: float = -36.0,
    ) -> List[Dict[str, float]]:
        """Lower background mix by 8-15 dB during speech with smooth attack/release (no pumping)."""
        mix, sr = sf.read(str(mix_wav_path), dtype="float64", always_2d=True)
        narr, narr_sr = sf.read(str(narration_wav_path), dtype="float64", always_2d=True)
        if narr_sr != sr:
            # Simple linear interpolation resampling if sample rates differ
            x_old = np.linspace(0.0, 1.0, len(narr))
            new_len = int(round(len(narr) * (sr / narr_sr)))
            x_new = np.linspace(0.0, 1.0, new_len)
            narr = np.column_stack([np.interp(x_new, x_old, narr[:, c]) for c in range(narr.shape[1])])

        n_frames = len(mix)
        narr_mono = np.mean(narr, axis=1)
        if len(narr_mono) < n_frames:
            narr_mono = np.pad(narr_mono, (0, n_frames - len(narr_mono)))
        else:
            narr_mono = narr_mono[:n_frames]

        # Speech activity envelope (RMS in 40 ms windows + 350 ms hold so syllables don't pump)
        win = max(1, int(0.04 * sr))
        rms_env = np.sqrt(uniform_filter1d(narr_mono ** 2, size=win) + 1e-12)
        rms_db = 20.0 * np.log10(rms_env)
        speech_active = (rms_db > threshold_db).astype(np.float64)

        hold_samples = max(1, int(0.35 * sr))
        held = maximum_filter1d(speech_active, size=hold_samples)

        # Smooth attack/release (250 ms)
        smooth_samples = max(1, int(0.25 * sr))
        smooth_gate = uniform_filter1d(held, size=smooth_samples)

        gain_db_curve = duck_db * smooth_gate
        gain_linear = 10.0 ** (gain_db_curve / 20.0)
        ducked = mix * gain_linear[:, None]

        output_ducked_path = Path(output_ducked_path)
        output_ducked_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_ducked_path), ducked.astype(np.float32), sr, subtype="PCM_24")

        # Downsample volume curve at 0.25s steps for manifest
        step = max(1, int(0.25 * sr))
        curve = [
            {"time_s": round(idx / sr, 2), "gain_db": round(float(gain_db_curve[idx]), 2)}
            for idx in range(0, n_frames, step)
        ]
        return curve
