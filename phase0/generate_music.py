"""Phase 0: Generate a 30-second instrumental track via the ElevenLabs Music API."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx
import soundfile as sf
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
_PLACEHOLDER_KEYS = {"", "your_elevenlabs_api_key_here", "changeme", "replace_me"}


def load_phase0_env(env_file: Optional[Path] = None) -> Optional[Path]:
    """Load `.env` reliably from the project root regardless of current working directory."""
    if env_file is not None:
        resolved = Path(env_file).resolve()
        if not resolved.exists():
            raise FileNotFoundError(f"Specified env file does not exist: {resolved}")
        load_dotenv(dotenv_path=resolved, override=False)
        return resolved

    if DEFAULT_ENV_FILE.exists():
        load_dotenv(dotenv_path=DEFAULT_ENV_FILE, override=False)
        return DEFAULT_ENV_FILE

    load_dotenv(override=False)
    return None


def validate_phase0_credentials(api_key: Optional[str] = None) -> str:
    """Validate that ELEVENLABS_API_KEY is present without ever exposing or logging its value."""
    load_phase0_env()
    resolved_key = (api_key if api_key is not None else os.getenv("ELEVENLABS_API_KEY", "")).strip()
    if resolved_key.lower() in _PLACEHOLDER_KEYS:
        raise EnvironmentError(
            f"ELEVENLABS_API_KEY is missing or empty. Please add your key to '{DEFAULT_ENV_FILE}' "
            "or set ELEVENLABS_API_KEY in the environment."
        )
    return resolved_key


@dataclass
class MusicGenerationResult:
    output_wav_path: Path
    raw_audio_path: Path
    provider: str
    model_id: str
    prompt: str
    requested_duration_s: float
    actual_duration_s: float
    sample_rate: int
    channels: int
    generation_time_s: float
    force_instrumental: bool
    commercial_license_note: str


def _convert_to_wav(input_path: Path, output_wav: Path, target_sr: int = 48000) -> None:
    """Convert any audio container to uncompressed PCM WAV at target sample rate using FFmpeg."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-ar",
        str(target_sr),
        "-ac",
        "2",
        "-c:a",
        "pcm_s24le",
        str(output_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg WAV conversion failed: {proc.stderr.strip()}")


def generate_instrumental_track(
    prompt: str,
    output_wav_path: Path,
    duration_s: float = 30.0,
    target_sample_rate: Optional[int] = None,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    model_id: Optional[str] = None,
    timeout_s: Optional[float] = None,
) -> MusicGenerationResult:
    """Call ElevenLabs Music API (`POST /v1/music`) with `force_instrumental=True` and save WAV."""
    resolved_key = validate_phase0_credentials(api_key)

    resolved_base_url = (base_url or os.getenv("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io")).strip().rstrip("/")
    resolved_model = (model_id or os.getenv("ELEVENLABS_MUSIC_MODEL", "music_v2_5")).strip()
    resolved_sr = int(target_sample_rate or os.getenv("TARGET_SAMPLE_RATE", "48000"))
    resolved_timeout = float(timeout_s or os.getenv("REQUEST_TIMEOUT_S", "180"))

    duration_ms = int(round(duration_s * 1000))
    if not (3000 <= duration_ms <= 600000):
        raise ValueError(f"ElevenLabs Music API requires 3000..600000 ms, got {duration_ms} ms.")

    endpoint = f"{resolved_base_url}/v1/music"
    headers = {
        "xi-api-key": resolved_key,
        "Content-Type": "application/json",
    }
    payload = {
        "prompt": prompt,
        "music_length_ms": duration_ms,
        "model_id": resolved_model,
        "force_instrumental": True,
        "output_format": "mp3_44100_192",
    }

    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=resolved_timeout) as client:
            response = client.post(endpoint, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        raise TimeoutError(f"ElevenLabs Music API timed out after {resolved_timeout}s.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError(f"ElevenLabs Music API HTTP error: {type(exc).__name__}") from exc

    if response.status_code >= 400:
        detail = response.text[:300]
        raise RuntimeError(
            f"ElevenLabs Music API failed with status {response.status_code}: {detail}"
        )

    generation_time_s = round(time.perf_counter() - t0, 3)

    output_wav_path = Path(output_wav_path)
    output_wav_path.parent.mkdir(parents=True, exist_ok=True)
    raw_mp3_path = output_wav_path.with_suffix(".raw.mp3")
    raw_mp3_path.write_bytes(response.content)

    _convert_to_wav(raw_mp3_path, output_wav_path, target_sr=resolved_sr)

    info = sf.info(str(output_wav_path))
    return MusicGenerationResult(
        output_wav_path=output_wav_path,
        raw_audio_path=raw_mp3_path,
        provider="elevenlabs",
        model_id=resolved_model,
        prompt=prompt,
        requested_duration_s=duration_s,
        actual_duration_s=round(float(info.duration), 4),
        sample_rate=int(info.samplerate),
        channels=int(info.channels),
        generation_time_s=generation_time_s,
        force_instrumental=True,
        commercial_license_note=(
            "ElevenLabs Music API grants commercial use on paid subscription tiers "
            "(Starter/Creator/Pro/Scale/Enterprise); Free tier is non-commercial. "
            "See https://elevenlabs.io/service-specific-terms"
        ),
    )


def main() -> int:
    load_phase0_env()
    default_sr = int(os.getenv("TARGET_SAMPLE_RATE", "48000"))

    parser = argparse.ArgumentParser(description="Phase 0: Generate 30s instrumental music with ElevenLabs.")
    parser.add_argument(
        "--prompt",
        default="Warm uplifting cinematic acoustic piano, soft strings, gentle bass, and subtle percussion, instrumental background music",
        help="Instrumental music prompt",
    )
    parser.add_argument("--duration", type=float, default=30.0, help="Track duration in seconds")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "phase0/outputs/original.wav", help="Output WAV path")
    parser.add_argument("--sample-rate", type=int, default=default_sr, help="Target sample rate")
    args = parser.parse_args()

    try:
        result = generate_instrumental_track(
            prompt=args.prompt,
            output_wav_path=args.output,
            duration_s=args.duration,
            target_sample_rate=args.sample_rate,
        )
    except EnvironmentError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    print(f"Generated: {result.output_wav_path} ({result.actual_duration_s}s @ {result.sample_rate} Hz, {result.generation_time_s}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
