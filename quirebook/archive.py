"""Archive: copies of sessions outside ~/.claude, safe from automatic cleanup.

Unlike the trash, archiving COPIES: the original stays where it is and Claude Code
keeps using it. If the original grows, `sync` updates the copy. If it disappears
(automatic cleanup, deletion done outside Quirebook), Quirebook shows the session from the
copy and `restore` puts it back in place, ready for `claude --resume`.

Structure: ~/.local/share/quirebook/archive/<id>/manifest.json + the copied files.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .parser import SessionSummary
from .paths import claude_dir, config_dir, data_dir, projects_dir


def archive_dir() -> Path:
    d = data_dir() / "archive"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sources(session_id: str, jsonl: Path) -> list[Path]:
    """What to keep: the conversation, its folder (tools, subagents) and the backups
    of modified files. session-env is ephemeral and not needed."""
    cand = [jsonl, jsonl.with_suffix(""), claude_dir() / "file-history" / session_id]
    return [p for p in cand if p.exists()]


def _copy(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)


def _sig(p: Path) -> list:
    st = p.stat()
    return [st.st_size, st.st_mtime]


# --- manifest ---------------------------------------------------------------------------

def load_manifest(session_id: str) -> dict | None:
    m = archive_dir() / session_id / "manifest.json"
    try:
        return json.loads(m.read_text())
    except (OSError, ValueError):
        return None


def _save_manifest(m: dict) -> None:
    d = archive_dir() / m["session_id"]
    tmp = d / "manifest.json.tmp"
    tmp.write_text(json.dumps(m, indent=1, ensure_ascii=False))
    tmp.replace(d / "manifest.json")


def list_archive() -> list[dict]:
    out = []
    for f in archive_dir().glob("*/manifest.json"):
        try:
            m = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        m["state"] = state_of(m)
        out.append(m)
    return sorted(out, key=lambda m: m.get("last_ts") or "", reverse=True)


def copy_path(m: dict) -> Path:
    """Path of the .jsonl copy."""
    return archive_dir() / m["session_id"] / m["files"][0]["stored"]


def state_of(m: dict) -> str:
    """'synced', 'stale' or 'archive_only' (original gone)."""
    orig = Path(m["files"][0]["orig"])
    if not orig.exists():
        return "archive_only"
    return "synced" if _sig(orig) == m["files"][0].get("sig") else "stale"


# --- operations ------------------------------------------------------------------------------

def archive(s: SessionSummary, auto: bool = False) -> dict:
    """Copy (or re-copy) the session into the archive."""
    jsonl = Path(s.path)
    if not jsonl.is_relative_to(projects_dir()):
        raise ValueError("This session exists only in the archive: there is nothing to copy")
    dest = archive_dir() / s.session_id
    dest.mkdir(exist_ok=True)
    old = load_manifest(s.session_id) or {}
    files = []
    for i, p in enumerate(_sources(s.session_id, jsonl)):
        stored = f"{i}_{p.name}"
        _copy(p, dest / stored)
        files.append({"orig": str(p), "stored": stored, "sig": _sig(p) if p.is_file() else None})
    m = {
        "session_id": s.session_id, "title": s.title, "cwd": s.cwd, "project": s.project,
        "last_ts": s.last_ts, "n_prompts": s.n_prompts, "cost_usd": s.cost_usd,
        "archived_at": old.get("archived_at") or _now(), "synced_at": _now(),
        "auto": old.get("auto", auto) and auto,     # a manual archive stays manual
        "files": files,
        "size": sum(_size(dest / f["stored"]) for f in files),
    }
    _save_manifest(m)
    return m


def _size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def sync(sessions: list[SessionSummary], live: set[str]) -> list[str]:
    """Re-copy archived sessions whose original has changed. Skip open ones
    (it will happen next time, once the session is closed). Returns the updated ids."""
    by_id = {s.session_id: s for s in sessions}
    done = []
    for m in list_archive():
        if m["state"] != "stale" or m["session_id"] in live:
            continue
        s = by_id.get(m["session_id"])
        if s and Path(s.path).is_relative_to(projects_dir()):
            archive(s, auto=m.get("auto", False))
            done.append(m["session_id"])
    return done


def restore(session_id: str) -> dict:
    """Put the files back in place (only the missing ones) and refresh the date of the
    conversation, so automatic cleanup doesn't consider it old."""
    m = load_manifest(session_id)
    if not m:
        raise LookupError(f"{session_id[:8]} is not in the archive")
    src = archive_dir() / session_id
    restored = []
    for f in m["files"]:
        orig = Path(f["orig"])
        if orig.exists():
            continue
        orig.parent.mkdir(parents=True, exist_ok=True)
        _copy(src / f["stored"], orig)
        restored.append(str(orig))
    jsonl = Path(m["files"][0]["orig"])
    if jsonl.exists():
        os.utime(jsonl)
        m["files"][0]["sig"] = _sig(jsonl)
        _save_manifest(m)
    m["restored"] = restored
    return m


def remove(session_id: str) -> None:
    """Remove the copy from the archive (the original, if present, is not touched)."""
    d = archive_dir() / session_id
    if not d.exists():
        raise LookupError(f"{session_id[:8]} is not in the archive")
    shutil.rmtree(d)


def archive_only_files() -> list[tuple[Path, dict]]:
    """Copies whose original no longer exists: the index shows them in its place."""
    out = []
    for m in list_archive():
        if m["state"] == "archive_only":
            p = copy_path(m)
            if p.exists():
                out.append((p, m))
    return out


# --- automatic mode ----------------------------------------------------------------------

def _settings_path() -> Path:
    return config_dir() / "settings.json"


def settings() -> dict:
    try:
        return json.loads(_settings_path().read_text())
    except (OSError, ValueError):
        return {}


def set_auto(on: bool, min_prompts: int = 1) -> None:
    d = settings()
    d["auto_archive"] = {"enabled": on, "min_prompts": min_prompts}
    _settings_path().write_text(json.dumps(d, indent=2))


def auto_run(sessions: list[SessionSummary], live: set[str]) -> dict:
    """If automatic mode is on: archive new sessions and update the copies."""
    cfg = settings().get("auto_archive") or {}
    result = {"archived": [], "synced": []}
    if not cfg.get("enabled"):
        return result
    have = {m["session_id"] for m in list_archive()}
    for s in sessions:
        if (s.session_id not in have and s.session_id not in live
                and s.n_prompts >= cfg.get("min_prompts", 1)
                and Path(s.path).is_relative_to(projects_dir())):
            archive(s, auto=True)
            result["archived"].append(s.session_id)
    result["synced"] = sync(sessions, live)
    return result