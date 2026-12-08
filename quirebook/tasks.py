"""Pending tasks: sessions that are still open and their next steps.

Tasks come from the summaries (status, next_steps, open_questions). The state you
set yourself (step done, session closed, note) lives in a separate database in
~/.local/share/quirebook/state.db, because it is not cache and must not be lost.

Rule: a manually set status holds until the session moves on. If you resume working
on it afterwards, the summary decides again.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
from functools import wraps
from datetime import datetime, timezone
from pathlib import Path

from .parser import SessionSummary
from .paths import data_dir

OPEN_STATUSES = ("in_progress", "blocked")
ALL_STATUSES = ("completed", "in_progress", "blocked", "abandoned", "exploratory")
# Status values written by earlier (Italian) versions of Quirebook
LEGACY_STATUS = {"completata": "completed", "in corso": "in_progress", "bloccata": "blocked",
                 "abbandonata": "abandoned", "esplorativa": "exploratory"}


def normalize_status(status: str | None) -> str | None:
    return LEGACY_STATUS.get(status, status) if status else status


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def item_key(kind: str, text: str) -> str:
    return hashlib.sha1(f"{kind}\0{text.strip()}".encode()).hexdigest()[:12]



def _locked(fn):
    """The web server calls from multiple threads: one SQLite connection, one operation at a time."""
    @wraps(fn)
    def wrapper(self, *a, **kw):
        with self._lock:
            return fn(self, *a, **kw)
    return wrapper

class State:
    def __init__(self, db_path: Path | None = None):
        self.db = sqlite3.connect(db_path or data_dir() / "state.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS session_state (
                session_id TEXT PRIMARY KEY,
                status TEXT,            -- manually chosen status, NULL = the summary decides
                status_at TEXT,
                note TEXT
            );
            -- Projects initialised with Quirebook (they also appear before the first session)
            CREATE TABLE IF NOT EXISTS projects (
                root TEXT PRIMARY KEY,
                project_id TEXT,
                name TEXT,
                created_at TEXT NOT NULL
            );
            -- Links between sessions created by Quirebook (e.g. handoff: the child continues the parent)
            CREATE TABLE IF NOT EXISTS links (
                child_id TEXT NOT NULL,
                parent_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (child_id, parent_id)
            );
            -- Session moved by hand to another project (only in Quirebook's view: files untouched)
            CREATE TABLE IF NOT EXISTS assigned_project (
                session_id TEXT PRIMARY KEY,
                root TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            -- Sessions never shared in the project's .quirebook/ folder
            CREATE TABLE IF NOT EXISTS private_sessions (
                session_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS published_sessions (
                -- Sessions you chose to share with the team (review policy)
                session_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS item_done (
                session_id TEXT NOT NULL,
                item_key TEXT NOT NULL,
                text TEXT,
                done_at TEXT NOT NULL,
                PRIMARY KEY (session_id, item_key)
            );
        """)
        self.db.commit()
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(projects)")}
        if "moved_to" not in cols:                      # the folder was moved: where it went
            self.db.execute("ALTER TABLE projects ADD COLUMN moved_to TEXT")
        for old, new in LEGACY_STATUS.items():          # migrate statuses saved in Italian
            self.db.execute("UPDATE session_state SET status = ? WHERE status = ?", (new, old))
        self.db.commit()

    # --- session state ----------------------------------------------------
    @_locked
    def get(self, session_id: str) -> dict:
        r = self.db.execute("SELECT * FROM session_state WHERE session_id = ?",
                            (session_id,)).fetchone()
        return dict(r) if r else {}

    @_locked
    def set_status(self, session_id: str, status: str | None) -> None:
        if status is not None and status not in ALL_STATUSES:
            raise ValueError(f"Invalid status: {status}. Valid: {', '.join(ALL_STATUSES)}")
        self.db.execute("""
            INSERT INTO session_state (session_id, status, status_at) VALUES (?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET status = excluded.status,
                                                  status_at = excluded.status_at""",
                        (session_id, status, _now() if status else None))
        self.db.commit()

    @_locked
    def set_note(self, session_id: str, note: str) -> None:
        self.db.execute("""
            INSERT INTO session_state (session_id, note) VALUES (?, ?)
            ON CONFLICT(session_id) DO UPDATE SET note = excluded.note""",
                        (session_id, note.strip() or None))
        self.db.commit()

    # --- links between sessions ----------------------------------------------------------
    @_locked
    def add_link(self, child_id: str, parent_id: str, kind: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO links VALUES (?, ?, ?, ?)",
                        (child_id, parent_id, kind, _now()))
        self.db.commit()

    @_locked
    def links_of(self, session_id: str) -> dict:
        q = "SELECT {0} AS id, kind, created_at FROM links WHERE {1} = ? ORDER BY created_at"
        return {"parents": [dict(r) for r in self.db.execute(q.format("parent_id", "child_id"), (session_id,))],
                "children": [dict(r) for r in self.db.execute(q.format("child_id", "parent_id"), (session_id,))]}

    @_locked
    def all_links(self) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT child_id, parent_id, kind, created_at FROM links ORDER BY created_at")]

    # --- registered projects ---------------------------------------------------------
    @_locked
    def register_project(self, root: str, project_id: str, name: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO projects (root, project_id, name, created_at) VALUES (?, ?, ?, ?)",
                        (root, project_id, name, _now()))
        self.db.commit()

    @_locked
    def set_moved(self, root: str, moved_to: str | None) -> None:
        self.db.execute("UPDATE projects SET moved_to = ? WHERE root = ?", (moved_to, root))
        self.db.commit()

    @_locked
    def registered_projects(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM projects ORDER BY created_at DESC")]

    # --- sharing ---------------------------------------------------------------------
    @_locked
    def set_private(self, session_id: str, private: bool = True) -> None:
        if private:
            self.db.execute("INSERT OR REPLACE INTO private_sessions VALUES (?, ?)", (session_id, _now()))
        else:
            self.db.execute("DELETE FROM private_sessions WHERE session_id = ?", (session_id,))
        self.db.commit()

    @_locked
    def set_published(self, session_id: str, published: bool = True) -> None:
        if published:
            self.db.execute("INSERT OR IGNORE INTO published_sessions (session_id, created_at) VALUES (?, ?)",
                            (session_id, _now()))
            self.db.execute("DELETE FROM private_sessions WHERE session_id = ?", (session_id,))
        else:
            self.db.execute("DELETE FROM published_sessions WHERE session_id = ?", (session_id,))
        self.db.commit()

    @_locked
    def published_ids(self) -> set[str]:
        return {r[0] for r in self.db.execute("SELECT session_id FROM published_sessions")}

    @_locked
    def private_ids(self) -> set[str]:
        return {r[0] for r in self.db.execute("SELECT session_id FROM private_sessions")}

    @_locked
    def assign(self, session_id: str, root: str | None) -> None:
        if root:
            self.db.execute("INSERT OR REPLACE INTO assigned_project VALUES (?, ?, ?)",
                            (session_id, root, _now()))
        else:
            self.db.execute("DELETE FROM assigned_project WHERE session_id = ?", (session_id,))
        self.db.commit()

    @_locked
    def assigned(self) -> dict[str, str]:
        return {r[0]: r[1] for r in self.db.execute("SELECT session_id, root FROM assigned_project")}

    # --- for the trash --------------------------------------------------------------
    @_locked
    def export(self, session_id: str) -> dict:
        done = [dict(r) for r in self.db.execute(
            "SELECT item_key, text, done_at FROM item_done WHERE session_id = ?", (session_id,))]
        return {"session": self.get(session_id), "done": done}

    @_locked
    def forget(self, session_id: str) -> None:
        self.db.execute("DELETE FROM session_state WHERE session_id = ?", (session_id,))
        self.db.execute("DELETE FROM item_done WHERE session_id = ?", (session_id,))
        self.db.commit()

    @_locked
    def import_(self, session_id: str, data: dict) -> None:
        st = data.get("session") or {}
        if st:
            self.db.execute("INSERT OR REPLACE INTO session_state VALUES (?, ?, ?, ?)",
                            (session_id, normalize_status(st.get("status")), st.get("status_at"),
                             st.get("note")))
        for d in data.get("done") or []:
            self.db.execute("INSERT OR REPLACE INTO item_done VALUES (?, ?, ?, ?)",
                            (session_id, d["item_key"], d["text"], d["done_at"]))
        self.db.commit()

    # --- individual steps -------------------------------------------------------------
    @_locked
    def done_keys(self, session_id: str) -> set[str]:
        return {r[0] for r in self.db.execute(
            "SELECT item_key FROM item_done WHERE session_id = ?", (session_id,))}

    @_locked
    def set_done(self, session_id: str, key: str, text: str, done: bool = True) -> None:
        if done:
            self.db.execute("INSERT OR REPLACE INTO item_done VALUES (?, ?, ?, ?)",
                            (session_id, key, text, _now()))
        else:
            self.db.execute("DELETE FROM item_done WHERE session_id = ? AND item_key = ?",
                            (session_id, key))
        self.db.commit()


def effective_status(s: SessionSummary, st: dict) -> tuple[str | None, str]:
    """(status, source). Source: 'manual', 'summary' or 'none'."""
    manual, at = st.get("status"), st.get("status_at")
    if manual and (not s.last_ts or not at or s.last_ts <= at):
        return manual, "manual"
    if s.ai_summary:
        return s.ai_summary.get("status"), "summary"
    return None, "none"


def items(s: SessionSummary, done: set[str]) -> list[dict]:
    """Next steps (id 1, 2, …) and open questions (id q1, q2, …)."""
    sm = s.ai_summary or {}
    out = []
    for kind, field, prefix in (("step", "next_steps", ""), ("question", "open_questions", "q")):
        for i, text in enumerate(sm.get(field) or [], 1):
            k = item_key(kind, text)
            out.append({"id": f"{prefix}{i}", "kind": kind, "key": k, "text": text,
                        "done": k in done})
    return out


def task_view(s: SessionSummary, state: State) -> dict:
    st = state.get(s.session_id)
    status, source = effective_status(s, st)
    its = items(s, state.done_keys(s.session_id))
    return {
        "session_id": s.session_id, "title": s.title, "cwd": s.cwd, "project": s.project,
        "last_ts": s.last_ts, "status": status, "status_source": source,
        "note": st.get("note"), "goal": (s.ai_summary or {}).get("goal"),
        "outcome": (s.ai_summary or {}).get("outcome"),
        "stale": bool((s.ai_summary or {}).get("stale")),
        "items": its, "open_items": sum(not i["done"] for i in its),
        "cost_usd": s.cost_usd, "n_prompts": s.n_prompts,
    }


def pending(sessions: list[SessionSummary], state: State,
            statuses: tuple[str, ...] = OPEN_STATUSES) -> list[dict]:
    """Open sessions: blocked ones first, then by most recent activity."""
    out = [v for v in (task_view(s, state) for s in sessions) if v["status"] in statuses]
    out.sort(key=lambda v: v["last_ts"] or "", reverse=True)
    out.sort(key=lambda v: v["status"] != "blocked")      # stable sort
    return out


def needs_summary(sessions: list[SessionSummary], min_prompts: int = 2) -> list[SessionSummary]:
    """Sessions that don't appear among the tasks only because the summary is missing or outdated."""
    return [s for s in sessions if s.n_prompts >= min_prompts
            and (not s.ai_summary or s.ai_summary.get("stale"))]