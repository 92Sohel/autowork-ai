"""SQLAlchemy database engine, session factory, and declarative base."""
from __future__ import annotations

from typing import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine():
    settings = get_settings()
    settings.ensure_dirs()
    connect_args = {}
    if settings.is_sqlite:
        connect_args = {"check_same_thread": False, "timeout": 30}
    eng = create_engine(
        settings.sqlalchemy_database_url,
        connect_args=connect_args,
        pool_pre_ping=True,
        future=True,
    )
    if settings.is_sqlite:
        @event.listens_for(eng, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()
    return eng


engine = _build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_column_exists(table: str, column: str, col_ddl: str) -> None:
    """Safely add new columns to existing local/prod databases without wiping data."""
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return
    existing = {c["name"] for c in inspector.get_columns(table)}
    if column not in existing:
        with engine.begin() as conn:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_ddl}"))


def init_db() -> None:
    """Create all database tables and apply lightweight additive migrations."""
    from app.models import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _ensure_column_exists("automation_settings", "ollama_api_key_encrypted", "TEXT DEFAULT ''")
    # Opportunity Preservation & Hybrid Autonomous Applications migrations
    _ensure_column_exists("jobs", "direct_application_url", "VARCHAR(1024) DEFAULT ''")
    _ensure_column_exists("jobs", "opportunity_status", "VARCHAR(50) DEFAULT 'DISCOVERED'")
    _ensure_column_exists("jobs", "eligibility_flagged_for_review", "BOOLEAN DEFAULT 0")
    _ensure_column_exists("jobs", "countries_eligible", "JSON DEFAULT '[]'")
    _ensure_column_exists("jobs", "geographic_restrictions", "JSON DEFAULT '[]'")
    _ensure_column_exists("jobs", "timezone_requirements", "VARCHAR(255) DEFAULT ''")
    _ensure_column_exists("jobs", "work_auth_requirements", "VARCHAR(255) DEFAULT ''")
    _ensure_column_exists("jobs", "manual_action_required", "TEXT DEFAULT ''")
    _ensure_column_exists("jobs", "failure_reason", "TEXT DEFAULT ''")
    _ensure_column_exists("jobs", "deadline_at", "DATETIME")
    _ensure_column_exists("jobs", "manual_alert_sent_at", "DATETIME")
    _ensure_column_exists("automation_settings", "manual_alert_min_score", "FLOAT DEFAULT 50.0")
    _ensure_column_exists("automation_settings", "ai_primary_provider", "VARCHAR(60) DEFAULT 'ollama'")
    _ensure_column_exists("automation_settings", "ai_auto_fallback", "BOOLEAN DEFAULT 1")
    _ensure_column_exists("automation_settings", "ai_provider_configs", "JSON DEFAULT '{}'")
    _ensure_column_exists("automation_settings", "ai_provider_keys_encrypted", "TEXT DEFAULT ''")
    _ensure_column_exists("job_matches", "authenticity_score", "FLOAT DEFAULT 50.0")
    _ensure_column_exists("job_matches", "authenticity_status", "VARCHAR(50) DEFAULT 'AUTHENTICITY_CHECK_PENDING'")
    _ensure_column_exists("job_matches", "authenticity_breakdown", "JSON DEFAULT '{}'")
    _ensure_column_exists("job_matches", "authenticity_reasons", "JSON DEFAULT '[]'")
