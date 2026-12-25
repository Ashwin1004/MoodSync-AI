"""Single-process Spleeter runner executed inside `.venv_spleeter`.

Avoids Windows `multiprocessing.Pool` (`SpawnPoolWorker`), FFmpeg stdin pipe
errors in `spleeter.audio.ffmpeg.save()`, and TensorFlow 2.12 Windows native
`0xC0000409` (`STATUS_STACK_BUFFER_OVERRUN`) aborts inside `oneDNN` / unconstrained
multi-threaded Estimator inference by enforcing single-thread non-oneDNN runtime
settings before TensorFlow initializes.

Includes reversible RMS/peak calibration before inference so quiet inputs
(e.g. -30 dBFS raw generations) stay within Spleeter's trained dynamic range
without altering the final stem amplitudes.
"""

from __future__ import annotations

import os

# Must be set BEFORE importing tensorflow / spleeter so native C++ libraries read them
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")
os.environ.setdefault("TF_NUM_INTRAOP_THREADS", "1")
os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import argparse
import faulthandler
import gc
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_WORKSPACE_TMP = _REPO_ROOT / ".cache" / "tmp"
_WORKSPACE_TMP.mkdir(parents=True, exist_ok=True)
os.environ["TMP"] = str(_WORKSPACE_TMP)
os.environ["TEMP"] = str(_WORKSPACE_TMP)
os.environ["TMPDIR"] = str(_WORKSPACE_TMP)

import numpy as np


def _ensure_stereo_float32(waveform: np.ndarray) -> np.ndarray:
    arr = np.asarray(waveform, dtype=np.float32)
    if arr.ndim == 1:
        arr = np.column_stack([arr, arr])
    elif arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    elif arr.shape[1] > 2:
        arr = arr[:, :2]
    return arr


def _compute_reversible_pre_gain(waveform: np.ndarray) -> tuple[float, float, float]:
    """Compute a safe temporary linear gain so quiet or hot inputs fall in Spleeter's operating range."""
    rms = float(np.sqrt(np.mean(np.square(waveform, dtype=np.float64))))
    peak = float(np.max(np.abs(waveform))) if waveform.size else 0.0
    rms_db = float(20.0 * np.log10(rms + 1e-12))

    pre_gain = 1.0
    if rms > 1e-6 and peak > 1e-6:
        target_rms = 10.0 ** (-16.0 / 20.0)
        threshold_rms = 10.0 ** (-18.0 / 20.0)
        if peak > 0.95 or rms > 10.0 ** (-8.0 / 20.0):
            pre_gain = min(0.90 / peak, target_rms / rms, 1.0)
        elif rms < threshold_rms:
            pre_gain = max(1.0, min(target_rms / rms, 0.90 / peak, 16.0))
    return float(pre_gain), round(rms_db, 2), round(peak, 6)


def main() -> int:
    faulthandler.enable(file=sys.stderr, all_threads=True)

    parser = argparse.ArgumentParser(description="Run Spleeter separation in single-process mode.")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--model", default="spleeter:4stems")
    args = parser.parse_args()

    if not args.input.exists() or not args.input.is_file():
        raise FileNotFoundError(f"Spleeter input audio file does not exist: {args.input}")
    if args.input.stat().st_size <= 44:
        raise ValueError(f"Spleeter input audio file is empty or corrupt ({args.input.stat().st_size} bytes): {args.input}")

    repo_root = Path(__file__).resolve().parent.parent
    keras_dir = repo_root / ".cache" / "keras"
    keras_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("KERAS_HOME", str(keras_dir))
    os.environ.setdefault("MODEL_PATH", str(repo_root / "pretrained_models"))

    import tensorflow as tf
    from scipy.io import wavfile
    from spleeter.audio.adapter import AudioAdapter
    from spleeter.separator import Separator

    try:
        tf.config.threading.set_intra_op_parallelism_threads(1)
        tf.config.threading.set_inter_op_parallelism_threads(1)
    except RuntimeError:
        pass

    args.output_dir.mkdir(parents=True, exist_ok=True)
    separator = Separator(args.model, multiprocess=False)
    adapter = AudioAdapter.default()
    waveform, sr = adapter.load(str(args.input), sample_rate=separator._sample_rate)
    waveform = _ensure_stereo_float32(waveform)
    if waveform.size == 0 or sr <= 0:
        raise ValueError(f"Loaded empty or invalid audio waveform from {args.input} (sr={sr}, frames={len(waveform)})")

    pre_gain, input_rms_db, input_peak = _compute_reversible_pre_gain(waveform)
    has_calibration = abs(pre_gain - 1.0) > 1e-6
    calibrated = (waveform * np.float32(pre_gain)).astype(np.float32) if has_calibration else waveform
    calibrated_rms_db = round(
        float(20.0 * np.log10(np.sqrt(np.mean(np.square(calibrated, dtype=np.float64))) + 1e-12)),
        2,
    )
    calibrated_peak = round(float(np.max(np.abs(calibrated))) if calibrated.size else 0.0, 6)
    sources = separator.separate(calibrated, str(args.input))

    calibrated_stem_rms_db: dict[str, float] = {}
    raw_stem_rms_db: dict[str, float] = {}
    raw_stem_peak_db: dict[str, float] = {}
    stem_keys = list(sources.keys())
    channels = int(waveform.shape[1])
    frames = int(waveform.shape[0])

    for name, arr in sources.items():
        cal_arr = np.asarray(arr, dtype=np.float32)
        calibrated_stem_rms_db[name] = round(
            float(20.0 * np.log10(np.sqrt(np.mean(np.square(cal_arr, dtype=np.float64))) + 1e-12)),
            2,
        )
        restored = (cal_arr / np.float32(pre_gain)).astype(np.float32) if has_calibration else cal_arr
        raw_stem_rms_db[name] = round(
            float(20.0 * np.log10(np.sqrt(np.mean(np.square(restored, dtype=np.float64))) + 1e-12)),
            2,
        )
        raw_stem_peak_db[name] = round(
            float(20.0 * np.log10(float(np.max(np.abs(restored))) + 1e-12)) if restored.size else -120.0,
            2,
        )
        out_path = args.output_dir / f"{name}.wav"
        wavfile.write(str(out_path), int(sr), restored)

    meta = {
        "model": args.model,
        "sample_rate": int(sr),
        "channels": channels,
        "frames": frames,
        "input_rms_dbfs": input_rms_db,
        "input_peak_linear": input_peak,
        "calibrated_input_used": has_calibration,
        "calibrated_rms_dbfs": calibrated_rms_db,
        "calibrated_peak_linear": calibrated_peak,
        "pre_gain_applied": round(pre_gain, 6),
        "pre_gain_db": round(float(20.0 * np.log10(pre_gain)), 3),
        "pre_gain_reversed": has_calibration,
        "stem_keys": stem_keys,
        "tf_onednn_opts": os.environ.get("TF_ENABLE_ONEDNN_OPTS"),
        "omp_num_threads": os.environ.get("OMP_NUM_THREADS"),
        "calibrated_stem_rms_dbfs": calibrated_stem_rms_db,
        "raw_stem_rms_dbfs": raw_stem_rms_db,
        "raw_stem_peak_dbfs": raw_stem_peak_db,
    }
    (args.output_dir / "_spleeter_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    del sources, calibrated, waveform
    gc.collect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
