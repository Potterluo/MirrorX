"""PostgreSQL support unit tests and optional real-server smoke test.

Set TEST_POSTGRES_URL to a *disposable* PostgreSQL database to run the real
PostgreSQL integration smoke (the test drops/recreates MirrorX tables):
    TEST_POSTGRES_URL=postgresql://mirrorx:mirrorx@127.0.0.1:55432/mirrorx_test
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app import database
from app.config import settings
from app.database import (
    Base,
    _POSTGRES_SCHEMA,
    database_backend_for_url,
    normalize_database_url,
    resolve_database_url,
    set_alembic_url,
    split_sql_statements,
)
import app.models  # noqa: F401  (register ORM tables on Base.metadata)

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_POSTGRES_URL = os.getenv("TEST_POSTGRES_URL", "").strip()


def test_postgres_url_normalization_and_backend_detection(monkeypatch):
    assert normalize_database_url("postgres://u:p@host:5432/db?sslmode=require") == (
        "postgresql+psycopg://u:p@host:5432/db?sslmode=require"
    )
    assert normalize_database_url("postgresql://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert normalize_database_url("postgresql+psycopg2://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert normalize_database_url("postgresql+psycopg://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert database_backend_for_url("postgres://u:p@host/db") == "postgresql"
    assert database_backend_for_url("sqlite:///tmp/x.db") == "sqlite"
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://u:p@host/db")
    assert resolve_database_url() == "postgresql+psycopg://u:p@host/db"
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    monkeypatch.setattr(settings, "DB_PATH", "data/fallback.db")
    assert resolve_database_url() == "sqlite:///data/fallback.db"
    engine = database.build_engine("postgres://u:p@host/db")
    try:
        assert engine.dialect.name == "postgresql"
        assert engine.url.drivername == "postgresql+psycopg"
    finally:
        engine.dispose()


def test_percent_in_postgres_url_survives_alembic_config():
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    url = "postgresql://user:p%40ss%25word@host/db"
    set_alembic_url(cfg, url)
    assert cfg.get_main_option("sqlalchemy.url") == "postgresql+psycopg://user:p%40ss%25word@host/db"


def test_native_postgresql_schema_covers_orm_tables_columns_and_indexes():
    sql = _POSTGRES_SCHEMA.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS" in sql
    assert "SERIAL" in sql
    assert "TIMESTAMP WITH TIME ZONE" in sql
    assert "AUTOINCREMENT" not in sql.upper()
    assert "PRAGMA" not in sql.upper()
    for table in Base.metadata.sorted_tables:
        match = re.search(
            rf"CREATE TABLE IF NOT EXISTS {re.escape(table.name)} \((.*?)\n\);",
            sql,
            re.DOTALL,
        )
        assert match, f"missing table {table.name}"
        body = match.group(1)
        for column in table.columns:
            assert re.search(rf"^\s*{re.escape(column.name)}\s", body, re.MULTILINE), (
                f"missing column {table.name}.{column.name}"
            )
        for index in table.indexes:
            assert f"CREATE INDEX IF NOT EXISTS {index.name} ON {table.name}" in sql
    statements = split_sql_statements(sql)
    assert len(statements) >= len(Base.metadata.tables)
    assert all(not statement.startswith("--") for statement in statements)
    assert statements[-1].endswith(")")


def test_sqlite_health_reports_database_backend(client):
    data = client.get("/api/health").json()
    assert data["database"] == "sqlite"
    ready = client.get("/api/ready").json()
    assert ready["checks"]["database"]["backend"] == "sqlite"


def test_init_db_dispatches_to_postgres_initializer(monkeypatch):
    called: list[bool] = []
    monkeypatch.setattr(database, "warn_if_network_database", lambda: None)
    monkeypatch.setattr(database, "database_backend", lambda: "postgresql")
    monkeypatch.setattr(database, "_init_postgres_db", lambda: called.append(True))
    database.init_db()
    assert called == [True]


@pytest.mark.skipif(not TEST_POSTGRES_URL, reason="TEST_POSTGRES_URL (disposable PostgreSQL database) is not set")
def test_real_postgres_smoke(tmp_path):
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": TEST_POSTGRES_URL,
            "STATE_DIR": str(tmp_path / "state"),
            "MODEL_ROOT": str(tmp_path / "models"),
            "MANAGED_REGISTRIES": "good.example.com",
            "REGISTRY_AUTH_FILE": str(tmp_path / "missing-auth.json"),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
    )
    result = subprocess.run(
        [sys.executable, str(BACKEND_DIR / "scripts" / "postgres_smoke.py"), "--reset"],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
    )
    assert result.returncode == 0, (result.stdout[-3000:] + "\n" + result.stderr[-3000:])
    assert "POSTGRES_SMOKE_OK" in result.stdout
