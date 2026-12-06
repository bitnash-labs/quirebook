"""Transcript retention in Claude Code (`cleanupPeriodDays`).

Claude Code deletes transcripts whose file has not been modified for more than
cleanupPeriodDays days (default 30). The value is global; here we read it and
write it in the user settings (~/.claude/settings.json) and we calculate the
expiry of each session from the modification date of its file.

We cannot see the settings managed by the organisation (managed settings): if
they exist and set a different value, that one wins.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .paths import claude_dir, projects_dir

DEFAULT_DAYS = 30


def settings_path() -> Path:
    return claude_dir() / "settings.json"


def _read() -> dict:
    p = settings_path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except ValueError as e:
        raise ValueError(f"{p} is not valid JSON ({e}): fix it first, Quirebook will not overwrite it")
    if not isinstance(data, dict):
        raise ValueError(f"{p} does not contain a JSON object")
    return data


def info() -> dict:
    try:
        data, error = _read(), None
    except ValueError as e:
        data, error = {}, str(e)
    days = data.get("cleanupPeriodDays")
    marker = claude_dir() / ".last-cleanup"
    last = (datetime.fromtimestamp(marker.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
            if marker.exists() else None)
    return {"days": days if isinstance(days, int) else DEFAULT_DAYS,
            "explicit": isinstance(days, int), "default": DEFAULT_DAYS,
            "settings_path": str(settings_path()), "last_cleanup": last, "error": error}


def set_days(days: int) -> dict:
    """Writes cleanupPeriodDays in the user settings, leaving the rest untouched.
    First saves a copy of the file as settings.json.bak-quirebook."""
    if not isinstance(days, int) or days < 1:
        raise ValueError("The value must be a whole number of days, at least 1")
    p = settings_path()
    data = _read()
    if p.exists():
        shutil.copy2(p, p.with_name(p.name + ".bak-quirebook"))
    data["cleanupPeriodDays"] = days
    tmp = p.with_name(p.name + ".tmp-quirebook")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(p)
    return info()


def expiry(path: str, days: int) -> str | None:
    """Date on which automatic cleanup would delete the session (None: not applicable,
    for example for copies in the archive)."""
    p = Path(path)
    if not p.is_relative_to(projects_dir()) or not p.exists():
        return None
    when = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc) + timedelta(days=days)
    return when.isoformat(timespec="seconds")


def days_left(exp: str | None) -> float | None:
    if not exp:
        return None
    return (datetime.fromisoformat(exp) - datetime.now(timezone.utc)).total_seconds() / 86400