"""X-Correlation-Id propagation middleware and async-safe context variables."""

from __future__ import annotations

import uuid
from contextvars import ContextVar, Token
from typing import Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_correlation_id_ctx: ContextVar[Optional[str]] = ContextVar("correlation_id", default=None)
_job_id_ctx: ContextVar[Optional[str]] = ContextVar("job_id", default=None)


def get_correlation_id() -> Optional[str]:
    return _correlation_id_ctx.get()


def set_correlation_id(value: Optional[str]) -> Token:
    return _correlation_id_ctx.set(value)


def get_job_id() -> Optional[str]:
    return _job_id_ctx.get()


def set_job_id(value: Optional[str]) -> Token:
    return _job_id_ctx.set(value)


def reset_correlation_context(corr_token: Optional[Token] = None, job_token: Optional[Token] = None) -> None:
    if corr_token is not None:
        _correlation_id_ctx.reset(corr_token)
    if job_token is not None:
        _job_id_ctx.reset(job_token)


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Reads `X-Correlation-Id` from requests or generates a UUID, propagating it to logs and responses."""

    header_name = "X-Correlation-Id"

    async def dispatch(self, request: Request, call_next) -> Response:
        incoming = (request.headers.get(self.header_name) or "").strip()
        correlation_id = incoming or str(uuid.uuid4())
        token = set_correlation_id(correlation_id)
        job_token = set_job_id(None)
        request.state.correlation_id = correlation_id
        try:
            response = await call_next(request)
        finally:
            reset_correlation_context(token, job_token)
        response.headers[self.header_name] = correlation_id
        return response
