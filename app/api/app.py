"""FastAPI application factory with standardized error responses and local background executor."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Callable, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes import router
from app.config import AppConfig, MoodSyncError, get_logger
from app.database.repository import JobRepository
from app.database.session import create_session_factory, init_db
from app.middleware.correlation import CorrelationIdMiddleware
from app.providers.base import MusicProvider, SeparationProvider
from app.services.job_service import JobExecutionService, JobService
from app.storage.local_storage import LocalStorage, StorageInterface
from app.workers.local_executor import LocalJobExecutor

logger = get_logger(__name__)


def _error_response(http_status: int, *, code: str, message: str, retryable: bool = False, details=None) -> JSONResponse:
    return JSONResponse(
        status_code=http_status,
        content={
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
                "details": details,
            }
        },
    )


def create_app(
    *,
    config: Optional[AppConfig] = None,
    storage: Optional[StorageInterface] = None,
    enqueue_fn: Optional[Callable[[str, str], None]] = None,
    music_provider: Optional[MusicProvider] = None,
    separation_provider: Optional[SeparationProvider] = None,
    initialize_database: bool = True,
) -> FastAPI:
    cfg = config or AppConfig.from_env()
    _, session_factory = create_session_factory(cfg.database_url)
    if initialize_database:
        engine = session_factory.kw.get("bind")
        if engine is not None:
            init_db(engine)

    repo = JobRepository(session_factory)
    storage_adapter = storage or LocalStorage(cfg)

    local_executor: Optional[LocalJobExecutor] = None
    if enqueue_fn is None:
        local_executor = LocalJobExecutor(
            config=cfg,
            execution_service_factory=lambda: JobExecutionService(
                config=cfg,
                repository=repo,
                storage=storage_adapter,
                music_provider=music_provider,
                separation_provider=separation_provider,
            ),
        )
        resolved_enqueue = local_executor.submit
    else:
        resolved_enqueue = enqueue_fn

    job_service = JobService(
        config=cfg,
        repository=repo,
        storage=storage_adapter,
        enqueue_fn=resolved_enqueue,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        if local_executor is not None:
            local_executor.shutdown(wait=False)

    app = FastAPI(
        title=cfg.api_title,
        version=cfg.api_version,
        description="Standalone local API for MoodSync AI background music generation, stem separation, and mastering.",
        lifespan=lifespan,
    )
    app.state.config = cfg
    app.state.repository = repo
    app.state.storage = storage_adapter
    app.state.executor = local_executor
    app.state.job_service = job_service

    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4173",
            "http://localhost:4173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-Id", "Content-Disposition"],
    )
    app.include_router(router)

    @app.exception_handler(MoodSyncError)
    async def handle_moodsync_error(_request: Request, exc: MoodSyncError) -> JSONResponse:
        return _error_response(
            exc.http_status,
            code=exc.code,
            message=str(exc),
            retryable=exc.retryable,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return _error_response(
            422,
            code="REQUEST_VALIDATION_ERROR",
            message="Request validation failed.",
            retryable=False,
            details=exc.errors(),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        return _error_response(
            exc.status_code,
            code=code,
            message=str(exc.detail),
            retryable=exc.status_code >= 500,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled API exception")
        return _error_response(
            500,
            code="INTERNAL_SERVER_ERROR",
            message="An unexpected internal server error occurred.",
            retryable=True,
        )

    return app


def get_app() -> FastAPI:
    return create_app()
