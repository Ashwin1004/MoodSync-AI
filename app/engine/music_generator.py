"""Music generation orchestrator with provider selection and retry handling."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from app.config import AppConfig, ConfigurationError, ProviderError, get_logger, is_valid_api_key
from app.providers.base import GeneratedAudioAsset, MusicGenerationRequest, MusicProvider
from app.providers.elevenlabs_provider import ElevenLabsMusicProvider
from app.providers.mock_provider import MockMusicProvider

logger = get_logger(__name__)


def create_music_provider(config: AppConfig) -> MusicProvider:
    selected = config.music_provider.lower()
    if selected == "mock":
        return MockMusicProvider(config)
    if selected == "elevenlabs":
        if not is_valid_api_key(config.elevenlabs_api_key):
            raise ConfigurationError(
                "ELEVENLABS_API_KEY is missing or empty. Set it in .env / environment or explicitly pass --provider mock."
            )
        return ElevenLabsMusicProvider(config)
    raise ConfigurationError(f"Unsupported MUSIC_PROVIDER '{selected}'.")


class MusicGenerator:
    """Generates instrumental music via the configured provider with retry on transient failures."""

    def __init__(self, config: AppConfig, provider: Optional[MusicProvider] = None, max_retries: int = 2):
        self.config = config
        self.provider = provider or create_music_provider(config)
        self.max_retries = max_retries

    def generate(self, request: MusicGenerationRequest, output_path: Path) -> GeneratedAudioAsset:
        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                asset = self.provider.generate(request, output_path)
                if not asset.audio_path.exists() or asset.audio_path.stat().st_size == 0:
                    raise ProviderError(
                        f"Provider '{self.provider.name}' produced missing or empty audio at {asset.audio_path}",
                        retryable=True,
                    )
                return asset
            except ProviderError as exc:
                last_error = exc
                if not exc.retryable or attempt >= self.max_retries:
                    raise
                backoff = min(4.0, 0.75 * (2 ** attempt))
                logger.warning(
                    f"Transient provider error ({exc.code}); retrying in {backoff:.2f}s (attempt {attempt + 1}/{self.max_retries})",
                    extra={"provider": self.provider.name, "step": "generate_retry"},
                )
                time.sleep(backoff)
        assert last_error is not None
        raise last_error
