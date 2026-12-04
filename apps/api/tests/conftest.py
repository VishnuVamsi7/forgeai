"""Shared fixtures: fresh tables for the session, TestClient, DB session."""
import pytest
from fastapi.testclient import TestClient

from app.db.models import Base
from app.db.session import SessionLocal, engine
from app.main import create_app

Base.metadata.create_all(engine)


@pytest.fixture(scope="session")
def client():
    return TestClient(create_app())


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
