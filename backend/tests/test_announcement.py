from app.config import settings


def test_announcement_disabled_when_path_not_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "ANNOUNCEMENT_PATH", "")
    response = client.get("/api/announcement")
    assert response.status_code == 200
    assert response.json() == {"enabled": False}


def test_announcement_serves_markdown_with_title_and_updated_at(client, tmp_path, monkeypatch):
    path = tmp_path / "notice.md"
    path.write_text("# MirrorX 使用说明\n\n支持 **Markdown** 与 `code`。\n\n- 第一条\n- 第二条\n", encoding="utf-8")
    monkeypatch.setattr(settings, "ANNOUNCEMENT_PATH", str(path))
    response = client.get("/api/announcement")
    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is True
    assert payload["title"] == "MirrorX 使用说明"
    assert "支持 **Markdown**" in payload["content"]
    assert not payload["content"].lstrip().startswith("# MirrorX 使用说明")
    assert payload["updated_at"].endswith("+00:00")


def test_announcement_title_falls_back_and_bom_is_stripped(client, tmp_path, monkeypatch):
    path = tmp_path / "notice.md"
    path.write_text("\ufeff## 只有二级标题\n\n正文", encoding="utf-8")
    monkeypatch.setattr(settings, "ANNOUNCEMENT_PATH", str(path))
    payload = client.get("/api/announcement").json()
    assert payload["enabled"] is True
    assert payload["title"] == "公告与教程"
    assert payload["content"].startswith("## 只有二级标题")


def test_announcement_missing_empty_or_directory_is_disabled(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ANNOUNCEMENT_PATH", str(tmp_path / "missing.md"))
    assert client.get("/api/announcement").json() == {"enabled": False}
    empty = tmp_path / "empty.md"
    empty.write_text(" \n", encoding="utf-8")
    monkeypatch.setattr(settings, "ANNOUNCEMENT_PATH", str(empty))
    assert client.get("/api/announcement").json() == {"enabled": False}
    monkeypatch.setattr(settings, "ANNOUNCEMENT_PATH", str(tmp_path))
    assert client.get("/api/announcement").json() == {"enabled": False}
