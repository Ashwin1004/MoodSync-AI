"""SQLAlchemy engine and session management with SQLite WAL persistence."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.database.models import Base


def build_engine(database_url: str) -> Engine:
    connect_args = {}
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite:
        connect_args["check_same_thread"] = False
        if ":///" in database_url and not database_url.endswith(":memory:"):
            db_path = Path(database_url.split("///", 1)[1])
            db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )

    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _configure_sqlite_pragmas(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


def create_session_factory(database_url: str) -> tuple[Engine, sessionmaker[Session]]:
    engine = build_engine(database_url)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return engine, factory


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "sqlite":
        expected_cols = {
            "processing_status": "VARCHAR(24) NOT NULL DEFAULT 'queued'",
            "validation_status": "VARCHAR(24) NOT NULL DEFAULT 'pending'",
            "validation_passed": "BOOLEAN",
            "technical_validation_passed": "BOOLEAN",
            "stem_separation_passed": "BOOLEAN",
            "source_presence_passed": "BOOLEAN",
            "prompt_fidelity_passed": "BOOLEAN",
            "vocal_compliance_passed": "BOOLEAN",
            "requested_instruments_json": "JSON",
            "detected_instruments_json": "JSON",
            "missing_required_instruments_json": "JSON",
            "instrument_presence_checks_json": "JSON",
            "validation_errors_json": "JSON",
            "validation_checks_json": "JSON",
            "warnings_json": "JSON",
        }
        with engine.begin() as conn:
            existing = {row[1] for row in conn.execute(text("PRAGMA table_info(music_jobs)")).fetchall()}
            for col_name, col_ddl in expected_cols.items():
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE music_jobs ADD COLUMN {col_name} {col_ddl}"))


def check_db_health(engine: Engine) -> bool:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True


@contextmanager
def get_db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
