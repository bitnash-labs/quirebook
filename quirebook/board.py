"""The board: work to do, as cards in columns, fed by the sessions.

Sessions are the log of how work was done; cards are the work itself.

  backlog   ideas and accepted proposals
  todo      chosen to be done next
  doing     being worked on (a session was started from the card)
  blocked   waiting for something
  done      finished

Where cards come from:
  - proposals: the open next steps of the summaries (sessions in progress or blocked).
    They are only suggestions until accepted; dismissing one hides it for good.
  - by hand ("+ New card").

How they move: ▶ Start opens a Claude session on the card (the card goes to "doing" and
the session is linked to it). When the summary of a linked session says it finished or is
blocked, or when the step a card came from is ticked off, the card shows a suggested move:
it never moves by itself.

Stored locally in state.db. Cards of a shared project can also be team cards: they are
synced with the team on the project's cards branch, have an assignee ("I'll take it") and
show up in per-person lanes (teamboard.py).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .identity import display_name
from .parser import SessionSummary
from .tasks import OPEN_STATUSES, State, effective_status, items

COLUMNS = ("backlog", "todo", "doing", "blocked", "done")
COLUMN_LABELS = {"backlog": "Backlog", "todo": "To do", "doing": "In progress",
                 "blocked": "Blocked", "done": "Done"}
DONE_VISIBLE_DAYS = 14            # done cards older than this are hidden unless asked for


def _now() -> str:
    # milliseconds: team cards are merged by "most recent change wins"
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# Columns added for the team board (T3): ALTER TABLE on existing databases.
TEAM_COLUMNS = {
    "team": "INTEGER NOT NULL DEFAULT 0",   # 1 = synced with the team of its project
    "assignee_id": "TEXT", "assignee_name": "TEXT",
    "author_id": "TEXT", "author_name": "TEXT",
    "updated_by_id": "TEXT", "updated_by_name": "TEXT",
    "team_sessions": "TEXT",                # JSON list: sessions on it, by anyone in the team
    "deleted_at": "TEXT",                   # team cards: deleted for everyone (kept as a marker)
}


def init(state: State) -> None:
    with state._lock:
        state.db.executescript("""
            CREATE TABLE IF NOT EXISTS work_items (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                notes TEXT,
                col TEXT NOT NULL,
                position REAL NOT NULL,
                root TEXT,                 -- project folder (NULL = no project)
                source_session TEXT,       -- the session whose next step it came from
                source_key TEXT,           -- that step's key (tasks.item_key)
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                done_at TEXT
            );
            CREATE TABLE IF NOT EXISTS work_links (
                item_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (item_id, session_id)
            );
            CREATE TABLE IF NOT EXISTS step_dismissed (
                session_id TEXT NOT NULL,
                item_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (session_id, item_key)
            );
        """)
        have = {r[1] for r in state.db.execute("PRAGMA table_info(work_items)")}
        for col, decl in TEAM_COLUMNS.items():
            if col not in have:
                state.db.execute(f"ALTER TABLE work_items ADD COLUMN {col} {decl}")
        state.db.commit()
    state._board_ready = True


def ready(state: State) -> None:
    if not getattr(state, "_board_ready", False):
        init(state)


def _row(r) -> dict:
    return dict(r) if r else None


def get(state: State, item_id: str) -> dict:
    with state._lock:
        rows = state.db.execute("SELECT * FROM work_items WHERE id LIKE ? AND deleted_at IS NULL",
                                (item_id + "%",)).fetchall()
    if not rows:
        raise LookupError(f"No card '{item_id}'")
    if len(rows) > 1:
        raise LookupError(f"'{item_id}' is ambiguous")
    return dict(rows[0])


def all_items(state: State) -> list[dict]:
    with state._lock:
        return [dict(r) for r in state.db.execute(
            "SELECT * FROM work_items WHERE deleted_at IS NULL ORDER BY col, position")]


def links(state: State) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    with state._lock:
        for r in state.db.execute("SELECT item_id, session_id FROM work_links ORDER BY created_at"):
            out.setdefault(r["item_id"], []).append(r["session_id"])
    return out


def _last_position(state: State, col: str) -> float:
    r = state.db.execute("SELECT MAX(position) FROM work_items WHERE col = ? AND deleted_at IS NULL",
                         (col,)).fetchone()
    return (r[0] or 0) + 1


def add(state: State, title: str, col: str = "backlog", root: str | None = None,
        notes: str | None = None, source_session: str | None = None,
        source_key: str | None = None, team: bool = False, author: dict | None = None) -> dict:
    title = " ".join((title or "").split())
    if not title:
        raise ValueError("The card needs a title")
    if col not in COLUMNS:
        raise ValueError(f"Unknown column '{col}': {', '.join(COLUMNS)}")
    if team and not root:
        raise ValueError("A team card belongs to a project")
    author = author or {}
    with state._lock:
        if source_session and source_key:
            dup = state.db.execute("SELECT id FROM work_items WHERE source_session = ? AND source_key = ?",
                                   (source_session, source_key)).fetchone()
            if dup:
                raise ValueError("That step is already a card")
        iid, now = uuid.uuid4().hex[:10], _now()
        state.db.execute(
            "INSERT INTO work_items (id, title, notes, col, position, root, source_session, source_key, "
            "created_at, updated_at, done_at, team, author_id, author_name, updated_by_id, updated_by_name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (iid, title[:300], (notes or "").strip()[:5000] or None, col, _last_position(state, col),
             root, source_session, source_key, now, now, now if col == "done" else None,
             int(bool(team)), author.get("id"), author.get("name"), author.get("id"), author.get("name")))
        state.db.commit()
    return get(state, iid)


def update(state: State, item_id: str, title: str | None = None, notes: str | None = None,
           root: str | None = None, clear_root: bool = False, by: dict | None = None) -> dict:
    it = get(state, item_id)
    fields = {}
    if title is not None:
        title = " ".join(title.split())
        if not title:
            raise ValueError("The card needs a title")
        fields["title"] = title[:300]
    if notes is not None:
        fields["notes"] = notes.strip()[:5000] or None
    if root is not None or clear_root:
        new_root = None if clear_root else root
        if it["team"] and new_root != it["root"]:
            raise ValueError("A team card stays in its project: remove it from the team board first")
        fields["root"] = new_root
    if fields:
        fields.update(updated_at=_now(), updated_by_id=(by or {}).get("id"),
                      updated_by_name=(by or {}).get("name"))
        with state._lock:
            state.db.execute(f"UPDATE work_items SET {', '.join(k + ' = ?' for k in fields)} WHERE id = ?",
                             (*fields.values(), it["id"]))
            state.db.commit()
    return get(state, it["id"])


def move(state: State, item_id: str, col: str, before: str | None = None, by: dict | None = None) -> dict:
    """Moves a card to a column; before = id of the card it goes in front of (else at the end)."""
    if col not in COLUMNS:
        raise ValueError(f"Unknown column '{col}': {', '.join(COLUMNS)}")
    it = get(state, item_id)
    with state._lock:
        pos = None
        if before:
            b = state.db.execute("SELECT position FROM work_items WHERE id = ? AND col = ?", (before, col)).fetchone()
            if b:
                prev = state.db.execute("SELECT MAX(position) FROM work_items WHERE col = ? AND position < ? "
                                        "AND id != ? AND deleted_at IS NULL",
                                        (col, b[0], it["id"])).fetchone()[0]
                pos = ((prev if prev is not None else b[0] - 1) + b[0]) / 2
        if pos is None:
            pos = _last_position(state, col)
        done_at = it["done_at"] if col == "done" and it["col"] == "done" else (_now() if col == "done" else None)
        state.db.execute("UPDATE work_items SET col = ?, position = ?, done_at = ?, updated_at = ?, "
                         "updated_by_id = ?, updated_by_name = ? WHERE id = ?",
                         (col, pos, done_at, _now(), (by or {}).get("id"), (by or {}).get("name"), it["id"]))
        state.db.commit()
    return get(state, it["id"])


def remove(state: State, item_id: str, by: dict | None = None) -> dict:
    """Deletes the card. A team card is deleted for everyone: a marker stays, so that the
    deletion reaches the others at the next sync."""
    it = get(state, item_id)
    with state._lock:
        if it["team"]:
            now = _now()
            state.db.execute("UPDATE work_items SET deleted_at = ?, updated_at = ?, updated_by_id = ?, "
                             "updated_by_name = ? WHERE id = ?",
                             (now, now, (by or {}).get("id"), (by or {}).get("name"), it["id"]))
        else:
            state.db.execute("DELETE FROM work_items WHERE id = ?", (it["id"],))
        state.db.execute("DELETE FROM work_links WHERE item_id = ?", (it["id"],))
        state.db.commit()
    return it


def touch(state: State, item_id: str, by: dict | None, **fields) -> dict:
    """Changes fields of a card, recording who changed it (team cards: the newest change wins)."""
    it = get(state, item_id)
    fields.update(updated_at=_now(), updated_by_id=(by or {}).get("id"), updated_by_name=(by or {}).get("name"))
    with state._lock:
        state.db.execute(f"UPDATE work_items SET {', '.join(k + ' = ?' for k in fields)} WHERE id = ?",
                         (*fields.values(), it["id"]))
        state.db.commit()
    return get(state, it["id"])


def team_sessions(it: dict) -> list[str]:
    try:
        v = json.loads(it.get("team_sessions") or "[]")
    except ValueError:
        return []
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def link(state: State, item_id: str, session_id: str, start: bool = True, by: dict | None = None) -> dict:
    """A session works on the card; start=True also moves it to "doing".
    A team card nobody has taken yet becomes yours."""
    it = get(state, item_id)
    with state._lock:
        state.db.execute("INSERT OR IGNORE INTO work_links (item_id, session_id, created_at) VALUES (?, ?, ?)",
                         (it["id"], session_id, _now()))
        state.db.commit()
    if it["team"] and not it["assignee_id"] and by and by.get("id"):
        it = touch(state, it["id"], by, assignee_id=by["id"], assignee_name=by.get("name"))
    if start and it["col"] in ("backlog", "todo", "blocked"):
        return move(state, it["id"], "doing", by=by)
    if it["team"]:                       # the team sees the new session on it
        return touch(state, it["id"], by)
    return get(state, it["id"])


def dismiss(state: State, session_id: str, key: str) -> None:
    with state._lock:
        state.db.execute("INSERT OR IGNORE INTO step_dismissed (session_id, item_key, created_at) VALUES (?, ?, ?)",
                         (session_id, key, _now()))
        state.db.commit()


def _dismissed(state: State) -> set[tuple[str, str]]:
    with state._lock:
        return {(r[0], r[1]) for r in state.db.execute("SELECT session_id, item_key FROM step_dismissed")}


def accept(state: State, s: SessionSummary, key: str, root: str | None, col: str = "backlog") -> dict:
    """Turns a proposed step into a card."""
    it = next((i for i in items(s, set()) if i["key"] == key and i["kind"] == "step"), None)
    if not it:
        raise LookupError("Step not found: has the summary changed?")
    return add(state, it["text"], col=col, root=root, source_session=s.session_id, source_key=key)


# --- the view ----------------------------------------------------------------------------------

def proposals(sessions: list[SessionSummary], state: State, root_of: dict[str, str]) -> list[dict]:
    """Open next steps of sessions in progress/blocked that are not cards yet."""
    with state._lock:                    # deleted team cards too: their step was handled
        taken = {(r[0], r[1]) for r in state.db.execute(
            "SELECT source_session, source_key FROM work_items WHERE source_session IS NOT NULL")}
    hidden = _dismissed(state)
    out = []
    for s in sessions:
        if not s.ai_summary or s.archive_state == "archive_only":
            continue
        status, _ = effective_status(s, state.get(s.session_id))
        if status not in OPEN_STATUSES:
            continue
        for i in items(s, state.done_keys(s.session_id)):
            if i["kind"] != "step" or i["done"]:
                continue
            if (s.session_id, i["key"]) in taken or (s.session_id, i["key"]) in hidden:
                continue
            out.append({"session_id": s.session_id, "session_title": s.title, "key": i["key"],
                        "text": i["text"], "root": root_of.get(s.session_id), "last_ts": s.last_ts,
                        "status": status})
    out.sort(key=lambda p: p["last_ts"] or "", reverse=True)
    return out


def _suggest(it: dict, linked: list[SessionSummary], state: State) -> dict | None:
    """A move the card probably needs, with the reason (never applied automatically)."""
    col = it["col"]
    if col == "done":
        return None
    if it["source_session"] and it["source_key"] and \
            it["source_key"] in state.done_keys(it["source_session"]):
        return {"col": "done", "reason": "its step was ticked off in the session it came from"}
    if not linked:
        return None
    last = max(linked, key=lambda s: s.last_ts or "")
    status, _ = effective_status(last, state.get(last.session_id))
    if status == "completed":
        return {"col": "done", "reason": f"the session “{last.title}” is completed"}
    if status == "blocked" and col != "blocked":
        return {"col": "blocked", "reason": f"the session “{last.title}” is blocked"}
    if status == "in_progress" and col == "blocked":
        return {"col": "doing", "reason": f"the session “{last.title}” is in progress again"}
    return None


def view(sessions: list[SessionSummary], state: State, live: set[str], root_of: dict[str, str],
         show_done_days: int | None = DONE_VISIBLE_DAYS) -> dict:
    by_id = {s.session_id: s for s in sessions}
    lk = links(state)
    now = datetime.now(timezone.utc)
    cols: dict[str, list[dict]] = {c: [] for c in COLUMNS}
    hidden_done = 0
    names: dict[str, str | None] = {}
    for it in all_items(state):
        if it["col"] == "done" and show_done_days is not None and it["done_at"]:
            try:
                age = (now - datetime.fromisoformat(it["done_at"])).days
            except ValueError:
                age = 0
            if age > show_done_days:
                hidden_done += 1
                continue
        sids = lk.get(it["id"], [])
        linked = [by_id[x] for x in sids if x in by_id]
        source = by_id.get(it["source_session"]) if it["source_session"] else None
        involved = linked + ([source] if source and source not in linked else [])
        who = lambda k: {"id": it[k + "_id"], "name": it[k + "_name"]} if it[k + "_id"] else None
        cols.setdefault(it["col"], []).append({
            **{k: v for k, v in it.items() if not k.endswith(("_id", "_name"))},
            "team": bool(it["team"]),
            "assignee": who("assignee"), "author": who("author"), "updated_by": who("updated_by"),
            "team_sessions": [x for x in team_sessions(it) if x not in sids],
            "project": names.setdefault(it["root"], display_name(it["root"])) if it["root"] else None,
            "sessions": [{"session_id": s.session_id, "title": s.title, "last_ts": s.last_ts,
                          "live": s.session_id in live} for s in linked],
            "missing_sessions": len(sids) - len(linked),
            "source": {"session_id": source.session_id, "title": source.title} if source else None,
            "live": any(s.session_id in live for s in linked),
            "cost_usd": round(sum(max(s.cost_usd, s.cost_estimate) for s in linked), 4),
            "last_ts": max([it["updated_at"]] + [s.last_ts or "" for s in involved]),
            "suggest": _suggest(it, linked, state),
        })
    return {"columns": [{"key": c, "label": COLUMN_LABELS[c], "cards": cols[c]} for c in COLUMNS],
            "proposals": proposals(sessions, state, root_of), "hidden_done": hidden_done}


def start_prompt(it: dict, linked: list[SessionSummary], source: SessionSummary | None,
                 state: State, shared: list[dict] | None = None) -> str:
    """The first message of a session started on the card."""
    out = [f"## Task\n{it['title']}"]
    if it.get("notes"):
        out += ["", f"## Notes\n{it['notes']}"]
    prev = max(linked, key=lambda s: s.last_ts or "") if linked else None
    ctx = prev if prev and prev.ai_summary else (source if source and source.ai_summary else None)
    if ctx:
        sm = ctx.ai_summary
        why = "Previous work on this task" if ctx is prev else "Where this task comes from"
        out += ["", f"## {why}: “{ctx.title}” ({ctx.session_id}, {(ctx.last_ts or '')[:10]})",
                f"Goal: {sm.get('goal', '')}", f"Outcome: {sm.get('outcome', '')}"]
        open_steps = [i["text"] for i in items(ctx, state.done_keys(ctx.session_id))
                      if i["kind"] == "step" and not i["done"]]
        if open_steps:
            out += ["Steps still open there:", *[f"- {x}" for x in open_steps[:10]]]
        out += [f"Full transcript, if you need a detail: `{ctx.path}` (JSONL: search it with grep)."]
    elif shared:                         # done by someone else in the team: only their shared card
        c = max(shared, key=lambda c: c.get("last_ts") or "")
        who = c.get("author") or (c.get("machine") or {}).get("name") or "a teammate"
        out += ["", f"## Previous work on this task, by {who}: “{c.get('title')}” ({(c.get('last_ts') or '')[:10]})",
                "Their conversation is not available here: only the summary they shared."]
        for key, lab in (("goal", "Goal"), ("outcome", "Outcome")):
            if c.get(key):
                out.append(f"{lab}: {c[key]}")
        if c.get("open_steps"):
            out += ["Steps still open there:", *[f"- {x}" for x in c["open_steps"][:10]]]
        if c.get("branch"):
            out.append(f"They worked on the git branch `{c['branch']}`.")
    out += ["", "Focus on this task only. Check the current state of the files first, "
                "then tell me briefly how you plan to do it before changing anything."]
    return "\n".join(out)
