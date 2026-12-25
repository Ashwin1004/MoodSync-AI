"""ElevenLabs Music API and Stem Separation API adapters."""

from __future__ import annotations

import io
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import numpy as np
import soundfile as sf

from app.config import AppConfig, ConfigurationError, ProviderError, ProviderTimeoutError, get_logger
from app.providers.base import (
    GeneratedAudioAsset,
    MusicGenerationRequest,
    MusicProvider,
    SectionSpec,
    SeparationOutput,
    SeparationProvider,
)

logger = get_logger(__name__)


def _ffmpeg_to_wav(src: Path, dst: Path, sample_rate: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src),
        "-ar",
        str(sample_rate),
        "-ac",
        "2",
        "-c:a",
        "pcm_s24le",
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ProviderError(f"FFmpeg conversion failed: {proc.stderr.strip()}", retryable=False)


class ElevenLabsMusicProvider(MusicProvider):
    """Commercially cleared instrumental generation via ElevenLabs Music API (`POST /v1/music`)."""

    name = "elevenlabs"

    def __init__(self, config: AppConfig):
        self.config = config
        if not config.elevenlabs_api_key or config.elevenlabs_api_key == "your_elevenlabs_api_key_here":
            raise ConfigurationError(
                "ELEVENLABS_API_KEY is missing. Set ELEVENLABS_API_KEY or use --provider mock."
            )

    def _build_payload(self, request: MusicGenerationRequest) -> tuple[Dict[str, Any], List[str]]:
        warnings: List[str] = []
        duration_ms = int(round(request.duration_s * 1000))
        # ElevenLabs API supports 3,000 ms to 600,000 ms (3s to 10m).
        if duration_ms < 3000 or duration_ms > 600000:
            raise ProviderError(
                f"Requested duration {request.duration_s}s ({duration_ms}ms) outside ElevenLabs range [3s, 600s].",
                code="INVALID_DURATION",
                retryable=False,
            )

        # Build composition_plan only for longer forms (>45s) where every chunk is >= 10s.
        # On short tracks (<=45s) 5-chunk composition_plan causes 6-10s silent intros, omits
        # force_instrumental=true, and fragments continuous upright-bass/rhythm grooves.
        min_chunk_ms = 0
        intro_chunk_ms = 0
        if request.sections and len(request.sections) >= 2:
            sorted_secs = sorted(request.sections, key=lambda s: s.start_s)
            chunk_durs = [
                int(round(((sorted_secs[i + 1].start_s if i + 1 < len(sorted_secs) else request.duration_s) - sorted_secs[i].start_s) * 1000))
                for i in range(len(sorted_secs))
            ]
            min_chunk_ms = min(chunk_durs) if chunk_durs else 0
            intro_chunk_ms = chunk_durs[0] if chunk_durs else 0

        if (
            request.sections
            and len(request.sections) >= 2
            and request.duration_s > 45.0
            and intro_chunk_ms >= 10000
            and min_chunk_ms >= 5000
        ):
            model_id = self.config.elevenlabs_music_model
            if model_id.startswith("music_v1"):
                v1_plan = self._build_v1_composition_plan(request.sections, duration_ms, request)
                if v1_plan is not None:
                    return {
                        "model_id": model_id,
                        "respect_sections_durations": True,
                        "output_format": "auto",
                        "composition_plan": v1_plan,
                    }, warnings
            else:
                chunks = self._build_composition_chunks(request.sections, duration_ms, request)
                if chunks is not None:
                    return {
                        "model_id": model_id,
                        "output_format": "auto",
                        "composition_plan": {"chunks": chunks},
                    }, warnings
            warnings.append(
                "Section durations were outside ElevenLabs chunk bounds (10s-120s); fell back to unified prompt."
            )
        elif request.sections and len(request.sections) >= 2:
            warnings.append(
                "Using unified prompt mode with force_instrumental=true for <=45s/compact tracks to prevent "
                "chunk-0 silent intros and preserve continuous multi-instrument bass groove."
            )

        enriched_prompt = request.prompt.strip()
        extras: List[str] = []
        if request.tempo_bpm:
            extras.append(f"{int(round(request.tempo_bpm))} BPM")
        if request.key:
            extras.append(f"in {request.key}")
        if request.instruments:
            extras.append("instruments: " + ", ".join(request.instruments))
        if extras and not any(tok in enriched_prompt.lower() for tok in ("bpm", "instruments:")):
            enriched_prompt = f"{enriched_prompt} ({'; '.join(extras)})"
        if "instrumental" not in enriched_prompt.lower():
            enriched_prompt = f"{enriched_prompt}, purely instrumental, no vocals"

        return {
            "prompt": enriched_prompt,
            "music_length_ms": duration_ms,
            "model_id": self.config.elevenlabs_music_model,
            "force_instrumental": True,
            "output_format": "auto",
        }, warnings

    def _build_v1_composition_plan(
        self,
        sections: List[SectionSpec],
        total_duration_ms: int,
        request: MusicGenerationRequest,
    ) -> Optional[Dict[str, Any]]:
        sorted_secs = sorted(sections, key=lambda s: s.start_s)
        built_sections: List[Dict[str, Any]] = []
        for idx, sec in enumerate(sorted_secs):
            start_ms = int(round(sec.start_s * 1000))
            end_ms = int(round(sorted_secs[idx + 1].start_s * 1000)) if idx + 1 < len(sorted_secs) else total_duration_ms
            chunk_dur = end_ms - start_ms
            if chunk_dur < 3000 or chunk_dur > 120000:
                return None
            local_styles = [sec.mood, f"{sec.energy} energy", "instrumental", "no vocals"]
            local_styles.extend(sec.instruments or request.instruments)
            built_sections.append(
                {
                    "section_name": f"Section {idx + 1}: {sec.mood}"[:100],
                    "positive_local_styles": [s for s in local_styles if s][:50],
                    "negative_local_styles": list(dict.fromkeys([*request.negative_styles, "vocals", "singing", "lyrics"]))[:20],
                    "duration_ms": chunk_dur,
                    "lines": [],
                }
            )
        global_pos = ["instrumental", "background music", "no vocals"]
        if request.tempo_bpm:
            global_pos.append(f"{int(round(request.tempo_bpm))} BPM")
        if request.key:
            global_pos.append(request.key)
        global_pos.extend(request.instruments)
        return {
            "positive_global_styles": [s for s in global_pos if s][:50],
            "negative_global_styles": list(dict.fromkeys([*request.negative_styles, "vocals", "singing", "lyrics", "choir"]))[:20],
            "sections": built_sections,
        }

    def _build_composition_chunks(
        self,
        sections: List[SectionSpec],
        total_duration_ms: int,
        request: MusicGenerationRequest,
    ) -> Optional[List[Dict[str, Any]]]:
        sorted_secs = sorted(sections, key=lambda s: s.start_s)
        chunks: List[Dict[str, Any]] = []
        for idx, sec in enumerate(sorted_secs):
            start_ms = int(round(sec.start_s * 1000))
            if idx + 1 < len(sorted_secs):
                end_ms = int(round(sorted_secs[idx + 1].start_s * 1000))
            else:
                end_ms = total_duration_ms
            chunk_dur = end_ms - start_ms
            if chunk_dur < 3000 or chunk_dur > 120000:
                return None

            pos_styles: List[str] = [sec.mood, f"{sec.energy} energy", "instrumental", "no vocals", "background music"]
            if idx == 0:
                pos_styles.append("immediate entry at 0.0s, continuous bass groove")
                pos_styles.append(request.prompt[:320].rsplit(" ", 1)[0] if len(request.prompt) > 320 else request.prompt)
            if request.tempo_bpm:
                pos_styles.append(f"{int(round(request.tempo_bpm))} BPM")
            if request.key:
                pos_styles.append(request.key)
            pos_styles.extend(sec.instruments or request.instruments)

            neg_styles = list(dict.fromkeys([*request.negative_styles, "vocals", "singing", "lyrics", "choir"]))
            chunks.append(
                {
                    "text": f"Purely instrumental {sec.mood}, {sec.energy} energy, no vocals",
                    "duration_ms": chunk_dur,
                    "positive_styles": [s for s in pos_styles if s][:50],
                    "negative_styles": neg_styles[:20],
                    "context_adherence": "medium",
                }
            )
        return chunks

    def generate(self, request: MusicGenerationRequest, output_path: Path) -> GeneratedAudioAsset:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        payload, warnings = self._build_payload(request)
        endpoint = f"{self.config.elevenlabs_base_url}/v1/music"
        headers = {
            "xi-api-key": self.config.elevenlabs_api_key,
            "Content-Type": "application/json",
        }

        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=self.config.request_timeout_s) as client:
                resp = client.post(endpoint, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                f"ElevenLabs Music API request timed out after {self.config.request_timeout_s}s.",
                details={"endpoint": endpoint, "error": str(exc)},
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"ElevenLabs Music API network error: {exc}",
                details={"endpoint": endpoint},
            ) from exc

        if resp.status_code == 429:
            raise ProviderError(
                "ElevenLabs Music API rate limit exceeded (429).",
                code="RATE_LIMITED",
                retryable=True,
                details={"body": resp.text[:300]},
            )
        if resp.status_code >= 500:
            raise ProviderError(
                f"ElevenLabs Music API server error ({resp.status_code}).",
                code="PROVIDER_UNAVAILABLE",
                retryable=True,
                details={"body": resp.text[:300]},
            )
        if resp.status_code >= 400:
            raise ProviderError(
                f"ElevenLabs Music API rejected request ({resp.status_code}): {resp.text[:400]}",
                code="PROVIDER_BAD_REQUEST",
                retryable=False,
                details={"status_code": resp.status_code},
            )

        gen_time_s = round(time.perf_counter() - t0, 3)
        raw_mp3 = output_path.with_suffix(".raw.mp3")
        raw_mp3.write_bytes(resp.content)
        _ffmpeg_to_wav(raw_mp3, output_path, request.sample_rate)

        info = sf.info(str(output_path))
        est_cost = round((request.duration_s / 60.0) * self.config.elevenlabs_cost_per_min_usd, 4)

        logger.info(
            "ElevenLabs track generated",
            extra={"provider": self.name, "step": "generate", "duration_s": round(info.duration, 3)},
        )

        payload_mode = "composition_plan" if "composition_plan" in payload else "prompt"
        force_inst_used = bool(payload.get("force_instrumental", False))
        return GeneratedAudioAsset(
            audio_path=output_path,
            provider=self.name,
            model=self.config.elevenlabs_music_model,
            sample_rate=int(info.samplerate),
            duration_s=round(float(info.duration), 4),
            generation_time_s=gen_time_s,
            cost_estimate_usd=est_cost,
            license_info={
                "commercial_use_permitted": True,
                "plan_requirement": "Paid ElevenLabs plan (Starter/Creator/Pro/Scale/Enterprise); Free plan is non-commercial.",
                "terms_url": "https://elevenlabs.io/service-specific-terms",
                "ai_generated": True,
            },
            seed=request.seed,
            tempo_bpm=request.tempo_bpm,
            key=request.key,
            metadata={
                "endpoint": endpoint,
                "payload_mode": payload_mode,
                "force_instrumental_api_flag_used": force_inst_used,
            },
            warnings=warnings,
        )


class ElevenLabsSeparationProvider(SeparationProvider):
    """Hosted stem separation via ElevenLabs `POST /v1/music/stem-separation`."""

    name = "elevenlabs"

    def __init__(self, config: AppConfig):
        self.config = config
        if not config.elevenlabs_api_key or config.elevenlabs_api_key == "your_elevenlabs_api_key_here":
            raise ConfigurationError("ELEVENLABS_API_KEY is missing for ElevenLabs stem separation.")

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
        ref_info = sf.info(str(input_wav_path))
        ref_frames = int(round(ref_info.duration * target_sample_rate))

        endpoint = f"{self.config.elevenlabs_base_url}/v1/music/stem-separation"
        try:
            with open(input_wav_path, "rb") as fh:
                files = {"file": (input_wav_path.name, fh, "audio/wav")}
                params = {"output_format": self.config.elevenlabs_stem_output_format}
                data = {"stem_variation_id": self.config.elevenlabs_stem_variation}
                with httpx.Client(timeout=self.config.request_timeout_s) as client:
                    resp = client.post(
                        endpoint,
                        headers={"xi-api-key": self.config.elevenlabs_api_key},
                        params=params,
                        files=files,
                        data=data,
                    )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"ElevenLabs stem separation timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"ElevenLabs stem separation HTTP error: {exc}") from exc

        if resp.status_code >= 400:
            raise ProviderError(
                f"ElevenLabs stem separation failed ({resp.status_code}): {resp.text[:400]}",
                retryable=resp.status_code >= 500 or resp.status_code == 429,
            )

        raw_stems: Dict[str, np.ndarray] = {}
        raw_filenames: Dict[str, str] = {}
        try:
            zf_cm = zipfile.ZipFile(io.BytesIO(resp.content))
        except zipfile.BadZipFile as exc:
            raise ProviderError(
                "ElevenLabs stem separation returned an invalid or non-ZIP response payload.",
                code="SEPARATION_FAILED",
                retryable=False,
            ) from exc

        stems_dir.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="el_sep_", dir=str(stems_dir.parent)) as tmp:
            with zf_cm as zf:
                zf.extractall(tmp)
            for item in sorted(Path(tmp).rglob("*")):
                if item.is_file() and item.suffix.lower() in {".wav", ".mp3", ".flac", ".pcm"}:
                    wav_tmp = Path(tmp) / f"{item.stem}.conv.wav"
                    _ffmpeg_to_wav(item, wav_tmp, target_sample_rate)
                    arr, _ = sf.read(str(wav_tmp), dtype="float32", always_2d=True)
                    if len(arr) < ref_frames:
                        arr = np.vstack([arr, np.zeros((ref_frames - len(arr), 2), dtype=np.float32)])
                    else:
                        arr = arr[:ref_frames]
                    norm_key = item.stem.lower()
                    for canonical_name in ("drums", "bass", "guitar", "piano", "vocals", "other"):
                        if canonical_name in norm_key:
                            norm_key = canonical_name
                            break
                    raw_stems[norm_key] = arr
                    raw_filenames[norm_key] = item.name

        if not raw_stems:
            raise ProviderError(
                "ElevenLabs stem separation ZIP archive contained zero supported audio stems.",
                code="SEPARATION_FAILED",
                retryable=False,
            )

        # Store bass, drums, and dedicated guitar/piano stems separately when six_stems_v1 provides them;
        # keep harmony as the non-guitar/non-piano residual ('other' + optional vocal bleed) so stem summation
        # reconstructs mix.wav accurately without double-counting guitar or piano.
        canonical: Dict[str, np.ndarray] = {}
        canonical["drums"] = raw_stems.get("drums", np.zeros((ref_frames, 2), dtype=np.float32))
        canonical["bass"] = raw_stems.get("bass", np.zeros((ref_frames, 2), dtype=np.float32))
        has_six_stem_sub = "guitar" in raw_stems or "piano" in raw_stems
        if "guitar" in raw_stems:
            canonical["guitar"] = raw_stems["guitar"]
        if "piano" in raw_stems:
            canonical["piano"] = raw_stems["piano"]

        harmony = raw_stems.get("other", np.zeros((ref_frames, 2), dtype=np.float32)).copy()
        if not has_six_stem_sub:
            for key in ("guitar", "piano"):
                if key in raw_stems:
                    harmony = harmony + raw_stems[key]

        vocal_bleed_db = -120.0
        vocal_speech_band_ratio = 0.0
        vocals_residual_dest: Optional[str] = None
        if "vocals" in raw_stems:
            v_arr = raw_stems["vocals"]
            vocal_bleed_db = float(20.0 * np.log10(np.sqrt(np.mean(v_arr ** 2)) + 1e-12))
            v_mono = np.mean(v_arr, axis=1)
            v_spec = np.abs(np.fft.rfft(v_mono)) ** 2
            v_freqs = np.fft.rfftfreq(len(v_mono), d=1.0 / target_sample_rate)
            vocal_speech_band_ratio = float(
                np.sum(v_spec[(v_freqs >= 300.0) & (v_freqs <= 3400.0)]) / (np.sum(v_spec) + 1e-12)
            )
            if self.config.merge_vocal_bleed_into_harmony:
                harmony = harmony + v_arr
            residual_path = stems_dir / "vocals_residual.wav"
            sf.write(str(residual_path), v_arr, target_sample_rate, subtype="PCM_24")
            vocals_residual_dest = str(residual_path)
        canonical["harmony"] = harmony

        saved: Dict[str, Path] = {}
        for name, arr in canonical.items():
            dest = stems_dir / f"{name}.wav"
            sf.write(str(dest), arr, target_sample_rate, subtype="PCM_24")
            saved[name] = dest

        elapsed = round(time.perf_counter() - t0, 3)
        return SeparationOutput(
            stems=saved,
            provider=self.name,
            model=self.config.elevenlabs_stem_variation,
            sample_rate=target_sample_rate,
            duration_s=round(ref_frames / target_sample_rate, 4),
            separation_time_s=elapsed,
            cost_estimate_usd=round((ref_info.duration / 60.0) * 0.10, 4),
            license_info={
                "commercial_use_permitted": True,
                "terms_url": "https://elevenlabs.io/service-specific-terms",
            },
            metadata={
                "vocal_mask_residual_dbfs": round(vocal_bleed_db, 2) if "vocals" in raw_stems else None,
                "vocal_mask_speech_band_ratio": round(vocal_speech_band_ratio, 4) if "vocals" in raw_stems else None,
                "vocals_residual_path": vocals_residual_dest,
                "stem_mapping": {
                    "drums": raw_filenames.get("drums", "drums"),
                    "bass": raw_filenames.get("bass", "bass"),
                    "guitar": raw_filenames.get("guitar") if "guitar" in canonical else None,
                    "piano": raw_filenames.get("piano") if "piano" in canonical else None,
                    "harmony": "other" + ("+vocals_residual" if ("vocals" in raw_stems and self.config.merge_vocal_bleed_into_harmony) else ""),
                    "vocals_residual": raw_filenames.get("vocals") if "vocals" in raw_stems else None,
                },
                "raw_zip_stems": list(raw_stems.keys()),
            },
        )
