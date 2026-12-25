"""Duration management, beat/bar grid generation, and musical ending synthesis."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import soundfile as sf

from app.config import AudioProcessingError, ValidationError


@dataclass
class DurationProcessResult:
    stems: Dict[str, Path]
    requested_duration_s: float
    actual_duration_s: float
    sample_rate: int
    target_frames: int
    beat_times_s: List[float]
    bar_times_s: List[float]
    ending_style: str
    ending_fade_start_s: float
    processing_notes: List[str]


def compute_beat_and_bar_grid(
    duration_s: float,
    tempo_bpm: float = 110.0,
    beats_per_bar: int = 4,
) -> Tuple[List[float], List[float]]:
    """Compute exact beat and bar timestamps in seconds across [0, duration_s]."""
    if tempo_bpm <= 0:
        raise ValidationError(f"tempo_bpm must be positive, got {tempo_bpm}")
    beat_period = 60.0 / tempo_bpm
    beat_times: List[float] = []
    t = 0.0
    while t <= duration_s + 1e-6:
        beat_times.append(round(t, 4))
        t += beat_period
    bar_times = [beat_times[i] for i in range(0, len(beat_times), beats_per_bar)]
    return beat_times, bar_times


def _choose_musical_fade_start(
    duration_s: float,
    beat_times: List[float],
    bar_times: List[float],
    min_fade_s: float = 0.8,
    max_fade_s: float = 3.0,
) -> float:
    """Pick a bar or beat boundary near the end of the track for a musical ending fade."""
    if duration_s <= 2.5:
        return max(0.0, duration_s * 0.65)
    target_min = max(0.0, duration_s - max_fade_s)
    target_max = max(0.0, duration_s - min_fade_s)

    bar_candidates = [b for b in bar_times if target_min <= b <= target_max]
    if bar_candidates:
        return float(bar_candidates[-1])
    beat_candidates = [b for b in beat_times if target_min <= b <= target_max]
    if beat_candidates:
        return float(beat_candidates[-1])
    return max(0.0, duration_s - min(1.8, duration_s * 0.2))


def _apply_smooth_fade_in_out(
    audio: np.ndarray,
    sr: int,
    fade_in_s: float,
    fade_out_start_frame: int,
    total_frames: int,
) -> np.ndarray:
    out = audio.copy()
    fade_in_frames = min(int(round(fade_in_s * sr)), total_frames // 4)
    if fade_in_frames > 0:
        # Raised-cosine fade-in eliminates start clicks
        ramp_in = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fade_in_frames)))
        out[:fade_in_frames] *= ramp_in[:, None]

    fade_out_start_frame = max(0, min(total_frames - 1, fade_out_start_frame))
    fade_out_frames = total_frames - fade_out_start_frame
    if fade_out_frames > 0:
        # Smooth S-curve musical fade-out to zero (no abrupt cutoff)
        x = np.linspace(0.0, 1.0, fade_out_frames)
        ramp_out = (0.5 * (1.0 + np.cos(np.pi * x))) ** 1.25
        out[fade_out_start_frame:] *= ramp_out[:, None]
    # Guarantee exact silence on the final few samples to avoid DC tail click
    tail_zero = min(8, total_frames)
    out[-tail_zero:] *= np.linspace(1.0, 0.0, tail_zero)[:, None]
    return out


class DurationManager:
    """Adjusts stems synchronously to exact requested duration with musical bar-aligned endings."""

    def process_stems_to_duration(
        self,
        stems: Dict[str, Path],
        output_dir: Path,
        requested_duration_s: float,
        tempo_bpm: float = 110.0,
        sample_rate: int = 48000,
    ) -> DurationProcessResult:
        if requested_duration_s < 3.0 or requested_duration_s > 600.0:
            raise ValidationError(
                f"Requested duration {requested_duration_s}s must be between 3.0 and 600.0 seconds."
            )
        if not stems:
            raise AudioProcessingError("No stems supplied to DurationManager.")

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        target_frames = int(round(requested_duration_s * sample_rate))
        beat_times, bar_times = compute_beat_and_bar_grid(requested_duration_s, tempo_bpm=tempo_bpm)
        fade_start_s = _choose_musical_fade_start(requested_duration_s, beat_times, bar_times)
        fade_start_frame = int(round(fade_start_s * sample_rate))

        notes: List[str] = []
        processed_stems: Dict[str, Path] = {}
        ending_style = "bar_aligned_musical_fade"

        for name, stem_path in stems.items():
            data, sr = sf.read(str(stem_path), dtype="float64", always_2d=True)
            if sr != sample_rate:
                raise AudioProcessingError(f"Stem '{name}' sample rate {sr} != {sample_rate}.")

            if len(data) > target_frames:
                trimmed = data[:target_frames].copy()
                if not notes:
                    notes.append(
                        f"Trimmed raw audio from {len(data) / sr:.3f}s to exact {target_frames / sample_rate:.4f}s "
                        f"with bar-aligned musical fade starting at {fade_start_s:.3f}s."
                    )
            elif len(data) < target_frames:
                deficit = target_frames - len(data)
                # Smoothly pad deficit with decaying tail echo/silence rather than hard gap
                tail_len = min(len(data), max(1, int(0.5 * sr)))
                pad = np.zeros((deficit, data.shape[1]), dtype=np.float64)
                if deficit <= tail_len and len(data) >= tail_len:
                    decay = np.linspace(0.35, 0.0, deficit)[:, None]
                    pad = data[-deficit:][::-1] * decay
                trimmed = np.vstack([data, pad])
                ending_style = "smooth_decay_extension_and_fade"
                if not notes:
                    notes.append(
                        f"Extended raw audio from {len(data) / sr:.3f}s to exact {target_frames / sample_rate:.4f}s "
                        "using smooth decaying tail."
                    )
            else:
                trimmed = data.copy()

            shaped = _apply_smooth_fade_in_out(
                trimmed,
                sr=sample_rate,
                fade_in_s=0.02,
                fade_out_start_frame=fade_start_frame,
                total_frames=target_frames,
            )

            dest = output_dir / f"{name}.wav"
            sf.write(str(dest), shaped.astype(np.float32), sample_rate, subtype="PCM_24")
            processed_stems[name] = dest

        return DurationProcessResult(
            stems=processed_stems,
            requested_duration_s=requested_duration_s,
            actual_duration_s=round(target_frames / sample_rate, 6),
            sample_rate=sample_rate,
            target_frames=target_frames,
            beat_times_s=beat_times,
            bar_times_s=bar_times,
            ending_style=ending_style,
            ending_fade_start_s=round(fade_start_s, 4),
            processing_notes=notes,
        )
