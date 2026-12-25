"""Deterministic JSON serialization and HMAC-SHA256 webhook signing with replay protection."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Dict, Optional

SIGNATURE_HEADER = "X-IncuBrix-Signature"


def canonical_json_bytes(payload: Dict[str, Any]) -> bytes:
    """Serialize payload deterministically so sender and receiver compute identical HMAC digests."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_payload(
    payload_bytes: bytes,
    secret: str,
    timestamp: Optional[int] = None,
) -> str:
    """Compute `t=<unix_ts>,v1=<hex_hmac_sha256>` signature header."""
    ts = int(timestamp if timestamp is not None else time.time())
    signed_content = f"{ts}.".encode("utf-8") + payload_bytes
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return f"t={ts},v1={digest}"


def verify_signature(
    payload_bytes: bytes,
    signature_header: str,
    secret: str,
    *,
    tolerance_s: int = 300,
    now: Optional[int] = None,
) -> bool:
    """Verify HMAC-SHA256 signature and enforce timestamp replay window."""
    if not signature_header or not secret:
        return False

    parts: Dict[str, str] = {}
    for item in signature_header.split(","):
        if "=" not in item:
            continue
        k, v = item.strip().split("=", 1)
        parts[k.strip()] = v.strip()

    ts_raw = parts.get("t")
    sig_hex = parts.get("v1")
    if not ts_raw or not sig_hex:
        return False

    try:
        ts = int(ts_raw)
    except ValueError:
        return False

    current_ts = int(now if now is not None else time.time())
    if abs(current_ts - ts) > tolerance_s:
        return False

    signed_content = f"{ts}.".encode("utf-8") + payload_bytes
    expected = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig_hex)
