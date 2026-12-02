"""Tests run against a separate database, kst_test, on the same server as DATABASE_URL
(created and migrated on first use). Models are not loaded."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pydantic_settings import BaseSettings, SettingsConfigDict  # noqa: E402


class _Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    database_url: str = "postgresql+psycopg://kst:kst@127.0.0.1:5432/kst"


_base = _Env().database_url
TEST_URL = _base.rsplit("/", 1)[0] + "/kst_test"
os.environ["DATABASE_URL"] = TEST_URL
os.environ["LOAD_MODELS"] = "false"
os.environ["STREAMER_API"] = ""

import pytest  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402


def _ensure_db() -> None:
    admin = create_engine(_base.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.scalar(text("SELECT 1 FROM pg_database WHERE datname='kst_test'")):
            c.execute(text("CREATE DATABASE kst_test"))
    admin.dispose()
    from alembic import command
    from alembic.config import Config
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    command.upgrade(cfg, "head")


_ensure_db()


@pytest.fixture()
def db():
    from backend.app.db.engine import get_engine, session_scope
    with get_engine().begin() as c:
        c.execute(text("TRUNCATE sightings, runs RESTART IDENTITY CASCADE"))
    with session_scope() as s:
        yield s


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from backend.app.main import app
    with TestClient(app) as c:
        yield c
