"""Optional Markdown announcement/tutorial served from a configured file."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter

from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter(tags=["announcement"])

MAX_ANNOUNCEMENT_BYTES = 2 * 1024 * 1024


def _extract_title(content: str) -> str:
    for line in content.splitlines():
        match = re.match(r"^\s*#\s+(.+?)\s*#*\s*$", line)
        if match:
            title = re.sub(r"[*_`]+", "", match.group(1)).strip()
            if title:
                return title[:120]
    return "公告与教程"


def _strip_leading_h1(content: str) -> str:
    """Remove the first H1 already shown as the dialog title."""
    lines = content.splitlines()
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        if re.match(r"^\s*#\s+", line):
            return "\n".join(lines[:index] + lines[index + 1 :]).lstrip("\n")
        break
    return content


@router.get("/announcement")
def get_announcement() -> dict:
    """Return raw Markdown for the frontend renderer; never HTML.

    Missing/unreadable files are treated as "no announcement" so a bad path
    cannot break the app. The Markdown is rendered with react-markdown
    (raw HTML disabled) on the client.
    """
    raw = (settings.ANNOUNCEMENT_PATH or "").strip()
    if not raw:
        return {"enabled": False}
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    try:
        if not path.is_file():
            logger.warning("ANNOUNCEMENT_PATH is set but file does not exist: %s", path)
            return {"enabled": False}
        stat = path.stat()
        if stat.st_size > MAX_ANNOUNCEMENT_BYTES:
            logger.warning("Announcement file too large (%s bytes): %s", stat.st_size, path)
            return {"enabled": False}
        content = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        logger.warning("Could not read announcement file %s: %s", path, exc)
        return {"enabled": False}
    if not content.strip():
        return {"enabled": False}
    return {
        "enabled": True,
        "title": _extract_title(content),
        "content": _strip_leading_h1(content),
        "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
    }
