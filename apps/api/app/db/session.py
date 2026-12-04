"""Engine + session factory + FastAPI ``get_db`` dependency.

``DATABASE_URL`` env var selects the backend; default is a local
SQLite file (``sqlite:///./forgeai_v2.db``). The same models run on
Neon Postgres by pointing ``DATABASE_URL`` at the Postgres DSN —
no code change needed.
"""
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from ..config import settings
from .models import Base

_connect_args = {}
if settings.database_url.startswith("sqlite"):
    _connect_args = {"check_same_thread": False}

engine = create_engine(settings.database_url, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    """FastAPI dependency: one session per request, closed afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def db_reachable() -> bool:
    """True when a trivial query succeeds — used by GET /health."""
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
