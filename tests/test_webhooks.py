"""Webhook HMAC-SHA256 signing, replay protection, and retry tests."""

from __future__ import annotations

import logging

import httpx

from app.config import AppConfig
from app.webhooks.dispatcher import WebhookDispatcher
from app.webhooks.signer import SIGNATURE_HEADER, canonical_json_bytes, sign_payload, verify_signature


def test_hmac_signature_verification_and_replay_protection() -> None:
    secret = "super-secret-webhook-key"
    payload = {"job_id": "job-1", "status": "completed", "duration_seconds": 30.0}
    raw = canonical_json_bytes(payload)
    header = sign_payload(raw, secret, timestamp=1_700_000_000)

    assert verify_signature(raw, header, secret, tolerance_s=300, now=1_700_000_120) is True
    # Wrong secret
    assert verify_signature(raw, header, "wrong-secret", tolerance_s=300, now=1_700_000_120) is False
    # Tampered payload
    tampered = canonical_json_bytes({"job_id": "job-1", "status": "failed", "duration_seconds": 30.0})
    assert verify_signature(tampered, header, secret, tolerance_s=300, now=1_700_000_120) is False
    # Expired timestamp (replay attack)
    assert verify_signature(raw, header, secret, tolerance_s=300, now=1_700_000_500) is False


def test_webhook_dispatcher_retries_and_never_logs_secret(caplog) -> None:
    secret = "do-not-log-this-webhook-secret"
    cfg = AppConfig(webhook_secret=secret, webhook_max_retries=3, webhook_timeout_s=5.0)
    calls = {"count": 0}
    captured_headers = {}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        captured_headers.update(dict(request.headers))
        if calls["count"] < 3:
            return httpx.Response(503, text="temporary unavailable")
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    dispatcher = WebhookDispatcher(
        cfg,
        http_client_factory=lambda: httpx.Client(transport=transport),
        sleep_fn=lambda _sec: None,
    )

    caplog.set_level(logging.INFO)
    res = dispatcher.dispatch(
        callback_url="https://hooks.example.com/music",
        payload={"event": "music.job.completed", "job_id": "job-42"},
        correlation_id="corr-hook-42",
    )

    assert res.status == "delivered"
    assert res.attempts == 3
    assert calls["count"] == 3
    assert captured_headers.get("x-correlation-id") == "corr-hook-42"
    assert SIGNATURE_HEADER.lower() in {k.lower() for k in captured_headers}
    assert secret not in caplog.text


def test_webhook_dispatcher_records_failure_when_exhausted() -> None:
    cfg = AppConfig(webhook_secret="sec", webhook_max_retries=2)
    transport = httpx.MockTransport(lambda _req: httpx.Response(500, text="server error"))
    dispatcher = WebhookDispatcher(
        cfg,
        http_client_factory=lambda: httpx.Client(transport=transport),
        sleep_fn=lambda _sec: None,
    )
    res = dispatcher.dispatch(
        callback_url="https://hooks.example.com/fail",
        payload={"job_id": "job-99"},
        correlation_id="corr-99",
    )
    assert res.status == "failed"
    assert res.attempts == 2
    assert res.http_status == 500
