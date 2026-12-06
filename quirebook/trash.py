"""Safe session deletion: trash, restore, permanent deletion.

A Claude Code session consists of:
  projects/<project>/<id>.jsonl    the conversation
  projects/<project>/<id>/         tool outputs and subagents
  file-history/<id>/               backups of modified files (needed by /rewind)
  session-env/<id>/                the session environment
Deleting means moving everything to ~/.local/share/quirebook/trash/<id>/,
with a manifest to put it back. The Quirebook summary and state travel with the
session. ~/.claude/history.jsonl (the prompt history, shared by all
sessions) is not touched.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from .parser import SessionSummary
from .paths import claude_dir, data_dir

RECENT_HOURS = 24
EXPENSIVE_USD = 5.0


def trash_dir() -> Path:
    d = data_dir() / "trash"
    d.mkdir(parents=True, exist_ok=True)
    return d


# --- open sessions -----------------------------------------------------------------

def live_session_ids() -> set[str]:
    """IDs of sessions with an active Claude Code process (see live.py)."""
    from .live import live_session_ids as _ids
    return _ids()


# --- what would be deleted ----------------------------------------------------------

def session_paths(s: SessionSummary) -> list[Path]:
    main = Path(s.path)
    cand = [main, main.with_suffix(""),
            claude_dir() / "file-history" / s.session_id,
            claude_dir() / "session-env" / s.session_id]
    return [p for p in cand if p.exists()]


def _size(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def check(s: SessionSummary, task: dict | None = None, live: set[str] | None = None) -> dict:
    """What would be moved and why to think twice.
    blocked: reasons that prevent deletion; warnings: reasons to confirm."""
    live = live_session_ids() if live is None else live
    paths = session_paths(s)
    blocked, warnings = [], []
    if s.session_id in live:
        blocked.append("The session is open in a Claude Code process: close it first.")
    if s.archive_state == "archive_only":
        blocked.append("It exists only in the archive: to delete it use 'qb archive rm'.")
    elif s.archive_state:
        warnings.append("It is archived: the archive copy will also go to the trash.")
    status = (task or {}).get("status")
    if status in ("in_progress", "blocked"):
        n = (task or {}).get("open_items", 0)
        warnings.append(f"It is among the pending tasks ({status}, {n} open steps).")
    if s.last_ts:
        try:
            age_h = (datetime.now(timezone.utc) -
                     datetime.fromisoformat(s.last_ts.replace("Z", "+00:00"))).total_seconds() / 3600
            if age_h < RECENT_HOURS:
                warnings.append(f"Used in the last {RECENT_HOURS} hours.")
        except ValueError:
            pass
    if s.cost_usd >= EXPENSIVE_USD:
        warnings.append(f"It cost $ {s.cost_usd:.2f}: the accumulated context will be lost.")
    if s.custom_title:
        warnings.append("It has a title you chose yourself.")
    if (task or {}).get("note"):
        warnings.append("It has a note of yours.")
    if any(p.parts[-2] == "file-history" for p in paths):
        warnings.append(f"There are backups of {len(s.files_edited)} modified files: "
                        "without them, /rewind will no longer be able to restore them.")
    return {
        "session_id": s.session_id, "title": s.title,
        "paths": [{"path": str(p), "size": _size(p)} for p in paths],
        "size": sum(_size(p) for p in paths),
        "blocked": blocked, "warnings": warnings,
    }


# --- trash -----------------------------------------------------------------------------

def move_to_trash(s: SessionSummary, index, state, task: dict | None = None) -> dict:
    """Move the session to the trash. index: Index, state: tasks.State."""
    info = check(s, task)
    if info["blocked"]:
        raise PermissionError(" ".join(info["blocked"]))
    dest = trash_dir() / s.session_id
    if dest.exists():
        raise FileExistsError(f"Session {s.session_id[:8]} is already in the trash")
    dest.mkdir()
    files = []
    try:
        for i, p in enumerate(session_paths(s)):
            stored = dest / f"{i}_{p.name}"
            shutil.move(str(p), stored)
            files.append({"orig": str(p), "stored": stored.name})
    except Exception:
        for f in files:                                       # roll back midway
            shutil.move(str(dest / f["stored"]), f["orig"])
        shutil.rmtree(dest, ignore_errors=True)
        raise
    from .archive import archive_dir
    arch = archive_dir() / s.session_id
    if arch.exists():          # the archive copy follows the session into the trash
        shutil.move(str(arch), dest / "archive")
    manifest = {
        "archived": arch.exists() or (dest / "archive").exists(),
        "session_id": s.session_id, "title": s.title, "cwd": s.cwd, "project": s.project,
        "last_ts": s.last_ts, "n_prompts": s.n_prompts, "cost_usd": s.cost_usd,
        "size": info["size"], "deleted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": files,
        "summary": index.get_summary(s.session_id),
        "state": state.export(s.session_id),
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    index.forget(s.session_id)
    state.forget(s.session_id)
    return manifest


def list_trash() -> list[dict]:
    out = []
    for m in trash_dir().glob("*/manifest.json"):
        try:
            out.append(json.loads(m.read_text()))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda m: m.get("deleted_at", ""), reverse=True)


def find_in_trash(ref: str) -> dict:
    matches = [m for m in list_trash() if m["session_id"].startswith(ref)]
    if not matches:
        raise LookupError(f"No session in the trash for '{ref}'")
    if len(matches) > 1:
        raise LookupError(f"'{ref}' is ambiguous in the trash")
    return matches[0]


def restore(ref: str, index, state) -> dict:
    m = find_in_trash(ref)
    src = trash_dir() / m["session_id"]
    clash = [f["orig"] for f in m["files"] if Path(f["orig"]).exists()]
    if clash:
        raise FileExistsError(f"Already exists: {clash[0]}")
    for f in m["files"]:
        Path(f["orig"]).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src / f["stored"]), f["orig"])
    if (src / "archive").exists():
        from .archive import archive_dir
        target = archive_dir() / m["session_id"]
        if target.exists():
            shutil.rmtree(target)          # older copy: the trash one wins
        shutil.move(str(src / "archive"), target)
    main = Path(m["files"][0]["orig"]) if m["files"] else None
    if main and main.suffix == ".jsonl" and main.exists():
        os.utime(main)     # date refreshed: automatic cleanup won't see it as old
    if m.get("summary"):
        index.restore_summary(m["session_id"], m["summary"])
    if m.get("state"):
        state.import_(m["session_id"], m["state"])
    shutil.rmtree(src)
    index.refresh()
    return m


def purge(ref: str | None = None, older_than_days: float | None = None) -> list[dict]:
    """Permanently delete from the trash: one session, those older than N days
    or (without arguments) everything."""
    gone = []
    now = time.time()
    for m in list_trash():
        if ref and not m["session_id"].startswith(ref):
            continue
        if older_than_days is not None:
            t = datetime.fromisoformat(m["deleted_at"]).timestamp()
            if now - t < older_than_days * 86400:
                continue
        shutil.rmtree(trash_dir() / m["session_id"])
        gone.append(m)
    return gone