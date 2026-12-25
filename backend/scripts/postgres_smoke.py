"""Real PostgreSQL smoke test for MirrorX.

Usage (a disposable database is required):
    DATABASE_URL=postgresql://mirrorx:secret@127.0.0.1:5432/mirrorx_test \
        python scripts/postgres_smoke.py --reset

The script resets MirrorX tables when ``--reset`` is given, initializes the
schema through the native ``app/sql/postgresql_schema.sql`` PostgreSQL DDL,
and exercises task API/pagination, task failure results, registry image
queries and model indexing against a real PostgreSQL server.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

parser = argparse.ArgumentParser()
parser.add_argument("--reset", action="store_true", help="drop MirrorX tables in the target DB first")
args = parser.parse_args()

if not (os.getenv("DATABASE_URL") or "").strip():
    raise SystemExit("Set DATABASE_URL to a disposable PostgreSQL database")

if args.reset:
    from sqlalchemy import create_engine, text

    from app.database import normalize_database_url

    admin = create_engine(normalize_database_url(os.environ["DATABASE_URL"]))
    with admin.begin() as conn:
        for table in ("sync_logs", "sync_tasks", "model_assets", "registry_images", "alembic_version"):
            conn.execute(text(f'DROP TABLE IF EXISTS "{table}" CASCADE'))
    admin.dispose()

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app import execution
from app.config import settings
from app.database import SessionLocal, database_backend, engine, init_db
from app.features.images import bundle_service
from app.features.models import service as model_service
from app.main import app
from app.models import ModelAsset, RegistryImage, SyncTask


def _reset_rows() -> None:
    with SessionLocal() as db:
        db.query(RegistryImage).delete(synchronize_session=False)
        db.query(ModelAsset).delete(synchronize_session=False)
        db.commit()


assert database_backend() == "postgresql", database_backend()
init_db()
init_db()  # idempotent second startup on the versioned schema

insp = inspect(engine)
tables = set(insp.get_table_names())
assert {"sync_tasks", "sync_logs", "model_assets", "registry_images", "alembic_version"} <= tables, tables
with engine.connect() as conn:
    assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "3e5f7a9c1b2d"
    assert conn.execute(text("SHOW TIME ZONE")).scalar() == "UTC"
    timestamptz_columns = conn.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'sync_tasks' "
        "AND data_type = 'timestamp with time zone'"
    )).scalars().all()
    assert {"created_at", "updated_at", "last_run_time"} <= set(timestamptz_columns), timestamptz_columns
    assert "image_bundles" not in {
        row[0] for row in conn.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()"
        ))
    }
print("schema: native PostgreSQL DDL initialized at head")

from fastapi.testclient import TestClient


async def _run_failure(task_id: int) -> None:
    async def fake_dispatch(task, ctx):
        return {"success": False, "error": "postgres smoke failure"}

    execution._dispatch_operation = fake_dispatch
    await execution.execute_operation(task_id)


with TestClient(app) as client:
    health = client.get("/api/health")
    assert health.status_code == 200 and health.json()["database"] == "postgresql", health.text
    ready = client.get("/api/ready")
    db_check = ready.json()["checks"]["database"]
    assert db_check["status"] == "ok" and db_check["backend"] == "postgresql", db_check

    created_ids: list[int] = []
    for index in range(3):
        response = client.post("/api/tasks", json={
            "source_image": f"docker.io/library/nginx:{index}",
            "target_image": f"registry.example.com/team/nginx:{index}",
            "schedule": "",
            "task_type": "once",
            "status": "active",
            "src_tls_verify": True,
            "dest_tls_verify": True,
        })
        assert response.status_code == 201, response.text
        created_ids.append(response.json()["id"])
    page = client.get("/api/tasks", params={"page": 2, "page_size": 2})
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == 3 and body["page"] == 2 and body["page_size"] == 2 and len(body["items"]) == 1, body
    legacy = client.get("/api/tasks", params={"skip": 2, "limit": 2})
    assert [item["id"] for item in legacy.json()["items"]] == [item["id"] for item in body["items"]]
    searched = client.get("/api/tasks", params={"search": "NGINX:1", "page": 1, "page_size": 5})
    assert searched.json()["total"] == 1 and searched.json()["items"][0]["id"] == created_ids[1], searched.text
    detail = client.get(f"/api/tasks/{created_ids[0]}")
    assert detail.status_code == 200 and detail.json()["created_at"].endswith("+00:00"), detail.text

    failed = client.post("/api/tasks", json={
        "source_image": "org/failing-model", "target_image": "/mnt/model/failing-model",
        "schedule": "", "task_type": "once", "status": "active",
        "src_tls_verify": True, "dest_tls_verify": True,
    }).json()
    with SessionLocal() as db:
        row = db.get(SyncTask, failed["id"])
        row.kind = "model_pull"
        row.last_status = "queued"
        row.spec_json = "{}"
        db.commit()
    asyncio.run(_run_failure(failed["id"]))
    failed_now = client.get(f"/api/tasks/{failed['id']}").json()
    assert failed_now["last_status"] == "failed" and failed_now["result"] == {
        "success": False, "error": "postgres smoke failure"
    }, failed_now
    for task_id in [*created_ids, failed["id"]]:
        assert client.delete(f"/api/tasks/{task_id}").status_code == 200
print("tasks: CRUD, pagination, ilike search, timestamps and failure result OK")

# Registry images pagination + SQL lower/contains on PostgreSQL
settings.MANAGED_REGISTRIES = "good.example.com"
with SessionLocal() as db:
    for repo in ("models/qwen", "models/vllm"):
        for tag in ("latest", "v1"):
            db.add(RegistryImage(
                registry="good.example.com", repository=repo, tag=tag,
                source="catalog", last_seen_at=datetime.now(timezone.utc),
            ))
    db.commit()
    r = bundle_service.list_registry_images(db, registry="good.example.com", page=1, page_size=2)
    assert r["total"] == 4 and r["pages"] == 2 and len(r["items"]) == 2, r
    filtered = bundle_service.list_registry_images(db, registry="good.example.com", q="VLLM", page=2, page_size=1)
    assert filtered["total"] == 2 and filtered["items"][0]["tag"] == "v1", filtered
    db.query(RegistryImage).delete(synchronize_session=False)
    db.commit()
print("registry images: pagination + SQL filter OK")

# Model index scan on PostgreSQL
root = Path(settings.MODEL_ROOT)
(root / "pg-demo-model").mkdir(parents=True, exist_ok=True)
(root / "pg-demo-model" / "config.json").write_text("{}", encoding="utf-8")
with SessionLocal() as db:
    models = model_service.list_models(db, page=1, page_size=1)
    assert models["total"] >= 1 and models["page"] == 1 and len(models["items"]) == 1, models
    db.query(ModelAsset).delete(synchronize_session=False)
    db.commit()
print("models: index rebuild/list OK")

print("POSTGRES_SMOKE_OK")
