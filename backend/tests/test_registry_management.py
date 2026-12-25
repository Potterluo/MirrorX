from app.config import settings
from app.features.images import bundle_service
from app.features.tasks.models import SyncTask


def _task(db, source="quay.io/org/demo:v1", target="harbor.local/demo:v1"):
    db.add(SyncTask(source_image=source, target_image=target, schedule="", task_type="once", status="active", last_status="success"))
    db.commit()


def test_configured_registries_only_do_not_merge_task_references(db_session, monkeypatch):
    from app.features.models.orm import RegistryImage

    _task(db_session)
    db_session.add(RegistryImage(registry="quay.io", repository="org/demo", tag="v1", source="catalog"))
    db_session.add(RegistryImage(registry="quay.io", repository="org/demo", tag="v2", source="skopeo"))
    db_session.add(RegistryImage(registry="known.example.com", repository="team/app", tag="v1", source="catalog"))
    db_session.commit()
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", "harbor.example.com, https://quay.io/, index.docker.io")
    result = bundle_service.list_registries(db_session)
    by_id = {item["id"]: item for item in result["items"]}
    assert result["total"] == 3
    assert set(by_id) == {"harbor.example.com", "quay.io", "docker.io"}
    assert by_id["harbor.example.com"]["configured"] is True
    assert by_id["harbor.example.com"]["count"] == 0
    assert by_id["harbor.example.com"]["source"] == "configured"
    # Only catalog rows for configured hosts count; known task refs and skopeo rows are ignored.
    assert by_id["quay.io"]["count"] == 1 and by_id["quay.io"]["source"] == "configured"
    assert by_id["docker.io"]["configured"] is True
    assert by_id["docker.io"]["count"] == 0
    assert "harbor.local" not in by_id
    assert "known.example.com" not in by_id
    assert bundle_service.list_registry_images(db_session, registry="harbor.local")["total"] == 0
    assert bundle_service.list_registry_images(db_session, registry="quay.io")["total"] == 1


def test_configured_registries_accepts_json_and_ignores_bad_values(db_session, monkeypatch):
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", '[{"registry":"registry.example.com"}, {"host":"https://Harbor.Test/"}, "harbor.test", ""]')
    hosts = bundle_service.configured_registries()
    assert hosts == ["registry.example.com", "harbor.test"]
    assert bundle_service.list_registries(db_session)["items"] == [
        {"id": "harbor.test", "label": "harbor.test", "online": True, "count": 0, "configured": True, "source": "configured", "tls_verify": False},
        {"id": "registry.example.com", "label": "registry.example.com", "online": True, "count": 0, "configured": True, "source": "configured", "tls_verify": True},
    ]
    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", "[not-json")
    assert bundle_service.configured_registries() == []


def test_cached_cache_repositories_are_hidden_from_browsing(db_session, monkeypatch):
    from app.features.models.orm import RegistryImage

    monkeypatch.setattr(settings, "MANAGED_REGISTRIES", "harbor.example.com")
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_EXCLUDE_REPOSITORIES", "*/cache")
    db_session.add_all(
        [
            RegistryImage(registry="harbor.example.com", repository="team/app", tag="v1", source="catalog"),
            RegistryImage(registry="harbor.example.com", repository="team/app/cache", tag="sha256:abc", source="catalog"),
            RegistryImage(registry="harbor.example.com", repository="team/app-cache", tag="v1", source="catalog"),
        ]
    )
    db_session.commit()
    registries = bundle_service.list_registries(db_session)["items"]
    assert len(registries) == 1 and registries[0]["count"] == 2
    images = bundle_service.list_registry_images(db_session, registry="harbor.example.com")
    assert [item["repository"] for item in images["items"]] == ["team/app", "team/app-cache"]
    assert images["total"] == 2
    monkeypatch.setattr(settings, "REGISTRY_CATALOG_EXCLUDE_REPOSITORIES", "")
    assert bundle_service.list_registry_images(db_session, registry="harbor.example.com")["total"] == 3
