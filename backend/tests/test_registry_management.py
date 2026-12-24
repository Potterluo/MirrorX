from app.config import settings
from app.features.images import bundle_service
from app.features.tasks.models import SyncTask


def _task(db, source="quay.io/org/demo:v1", target="harbor.local/demo:v1"):
    db.add(SyncTask(source_image=source, target_image=target, schedule="", task_type="once", status="active", last_status="success"))
    db.commit()


def test_configured_registries_merge_with_task_references(db_session, monkeypatch):
    _task(db_session)
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", "harbor.example.com, https://quay.io/, index.docker.io")
    result = bundle_service.list_registries(db_session)
    by_id = {item["id"]: item for item in result["items"]}
    assert by_id["harbor.example.com"]["configured"] is True
    assert by_id["harbor.example.com"]["count"] == 0
    assert by_id["harbor.example.com"]["source"] == "configured"
    assert by_id["quay.io"]["count"] == 1 and by_id["quay.io"]["source"] == "configured+known"
    assert by_id["docker.io"]["configured"] is True
    # auth credentials are intentionally not an inventory; known tasks still contribute
    assert by_id["harbor.local"]["count"] == 1 and by_id["harbor.local"]["configured"] is False


def test_configured_registries_accepts_json_and_ignores_bad_values(db_session, monkeypatch):
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", '[{"registry":"registry.example.com"}, {"host":"https://Harbor.Test/"}, "harbor.test", ""]')
    hosts = bundle_service.configured_registries()
    assert hosts == ["registry.example.com", "harbor.test"]
    assert bundle_service.list_registries(db_session)["items"] == [
        {"id": "harbor.test", "label": "harbor.test", "online": True, "count": 0, "configured": True, "source": "configured"},
        {"id": "registry.example.com", "label": "registry.example.com", "online": True, "count": 0, "configured": True, "source": "configured"},
    ]
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", "[not-json")
    assert bundle_service.configured_registries() == []
