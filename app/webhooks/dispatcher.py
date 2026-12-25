"""Signed webhook callback dispatcher with exponential-backoff retries."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

import httpx

from app.config import AppConfig, get_logger
from app.webhooks.signer import SIGNATURE_HEADER, canonical_json_bytes, sign_payload

logger = get_logger(__name__)


@dataclass
class WebhookDeliveryResult:
    status: str  # delivered | failed | skipped
    attempts: int
    last_error: Optional[str] = None
    http_status: Optional[int] = None
    delivery_time_s: float = 0.0


class WebhookDispatcher:
    """Sends completion/failure webhooks signed with HMAC-SHA256 and retries transient errors."""

    def __init__(
        self,
        config: AppConfig,
        http_client_factory: Optional[Callable[[], httpx.Client]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.config = config
        self._http_client_factory = http_client_factory
        self._sleep = sleep_fn

    def dispatch(
        self,
        *,
        callback_url: Optional[str],
        payload: Dict[str, Any],
        correlation_id: str,
    ) -> WebhookDeliveryResult:
        if not callback_url:
            return WebhookDeliveryResult(status="not_configured", attempts=0)

        t0 = time.perf_counter()
        body_bytes = canonical_json_bytes(payload)
        max_attempts = max(1, self.config.webhook_max_retries)
        last_error: Optional[str] = None
        last_status: Optional[int] = None

        for attempt in range(1, max_attempts + 1):
            headers = {
                "Content-Type": "application/json",
                "X-Correlation-Id": correlation_id,
            }
            if self.config.webhook_secret:
                headers[SIGNATURE_HEADER] = sign_payload(body_bytes, self.config.webhook_secret)

            try:
                if self._http_client_factory is not None:
                    with self._http_client_factory() as client:
                        resp = client.post(callback_url, content=body_bytes, headers=headers)
                else:
                    with httpx.Client(timeout=self.config.webhook_timeout_s) as client:
                        resp = client.post(callback_url, content=body_bytes, headers=headers)

                last_status = resp.status_code
                if 200 <= resp.status_code < 300:
                    elapsed = round(time.perf_counter() - t0, 3)
                    logger.info(
                        "Webhook delivered",
                        extra={"step": "webhook_dispatch", "attempts": attempt, "duration_s": elapsed, "status": "delivered"},
                    )
                    return WebhookDeliveryResult(
                        status="delivered",
                        attempts=attempt,
                        http_status=resp.status_code,
                        delivery_time_s=elapsed,
                    )
                last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"

            if attempt < max_attempts:
                backoff = min(8.0, float(2 ** (attempt - 1)))
                logger.warning(
                    f"Webhook attempt {attempt}/{max_attempts} failed; retrying in {backoff:.1f}s",
                    extra={"step": "webhook_retry", "attempts": attempt},
                )
                self._sleep(backoff)

        elapsed = round(time.perf_counter() - t0, 3)
        logger.error(
            f"Webhook delivery failed after {max_attempts} attempts: {last_error}",
            extra={"step": "webhook_dispatch", "attempts": max_attempts, "duration_s": elapsed, "status": "failed"},
        )
        return WebhookDeliveryResult(
            status="failed",
            attempts=max_attempts,
            last_error=last_error,
            http_status=last_status,
            delivery_time_s=elapsed,
        )
