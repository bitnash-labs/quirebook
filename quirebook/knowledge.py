"""Shared project knowledge, versioned with git in <project>/.quirebook/.

What is shared is knowledge, never transcripts (they contain secrets, tokens, personal paths):

  .quirebook/project.json                 stable project id; "share": true turns sharing on
  .quirebook/machines/<machine-id>.json   where the project lives on each machine that uses it
  .quirebook/sessions/<session-id>.json   one "card" per session: title, author, machine, status,
                                    goal, summary, outcome, open steps, topics, files touched
                                    (relative to the project), cost and tokens

A card never contains: prompts, answers, personal notes, absolute paths outside the
project. Sessions marked private (qb private <id>) are not shared, and their card is removed.

Quirebook writes the files; committing and pushing them stays with you (git add .quirebook && git commit).
On another machine, after git pull, the cards of the other machines show up in the project
(and in the pending tasks), and any of them can be continued here with a handoff.
"""
from __future__ import annotations

import json
import socket
import subprocess
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from . import __version__ as QUIREBOOK_VERSION
from .parser import SessionSummary
from .paths import data_dir

CARD_VERSION = 1
SUMMARY_KEYS = ("goal", "summary", "outcome", "topics")


# --- this machine -----------------------------------------------------------------------

def _machine_file() -> Path:
    return data_dir() / "machine.json"


def machine() -> dict:
    """{id, name}: a stable id for this machine, created the first time."""
    p = _machine_file()
    try:
        m = json.loads(p.read_text())
        if m.get("id"):
            return m
    except (OSError, ValueError):
        pass
    m = {"id": str(uuid.uuid4()), "name": socket.gethostname()}
    p.write_text(json.dumps(m, indent=2) + "\n")
    return m


def rename_machine(name: str) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("The machine name cannot be empty")
    m = machine()
    m["name"] = name
    _machine_file().write_text(json.dumps(m, indent=2) + "\n")
    return m


@lru_cache(maxsize=64)
def git_author(root: str) -> str | None:
    """git user.name configured for the project (never the e-mail)."""
    try:
        out = subprocess.run(["git", "-C", root, "config", "user.name"], capture_output=True,
                             text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None


# --- project settings ---------------------------------------------------------------------

def _project_json(root: str | Path) -> Path:
    return Path(root) / ".quirebook" / "project.json"


def project_meta(root: str | Path) -> dict | None:
    try:
        return json.loads(_project_json(root).read_text())
    except (OSError, ValueError):
        return None


def is_shared(root: str | Path) -> bool:
    return bool((project_meta(root) or {}).get("share"))


def set_shared(root: str | Path, on: bool) -> dict:
    """Turns sharing on/off. The project must be initialised (qb init) to have an id."""
    meta = project_meta(root)
    if meta is None:
        raise ValueError(f"{root} is not initialised: run `qb init {root}` first "
                         "(it gives the project a stable id)")
    meta["share"] = bool(on)
    _project_json(root).write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    return meta


# --- cards -----------------------------------------------------------------------------------

def _rel(path: str, root: str) -> str | None:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except (ValueError, OSError):
        return None                       # outside the project: not shared


def card(s: SessionSummary, root: str, status: str | None, open_items: list[dict],
         parent: dict | None = None) -> dict:
    """The shareable view of a session. Only knowledge, nothing from the transcript."""
    sm = s.ai_summary or {}
    files = sorted({r for r in (_rel(f, root) for f in s.files_edited) if r})
    m = machine()
    return {
        "v": CARD_VERSION,
        "session_id": s.session_id,
        "title": s.title if (s.custom_title or s.ai_title) else (sm.get("title") or s.title),
        "author": git_author(root),
        "machine": {"id": m["id"], "name": m["name"]},
        "branch": s.git_branch,
        "first_ts": s.first_ts,
        "last_ts": s.last_ts,
        "n_prompts": s.n_prompts,
        "cost_usd": round(max(s.cost_usd, s.cost_estimate), 4),
        "tokens": {"in": s.tokens_in + s.tokens_cache_read + s.tokens_cache_write,
                   "out": s.tokens_out},
        "status": status,
        **{k: sm.get(k) for k in SUMMARY_KEYS if sm.get(k)},
        "open_steps": [i["text"] for i in open_items if i["kind"] == "step"],
        "open_questions": [i["text"] for i in open_items if i["kind"] == "question"],
        "files": files[:200],
        "parent": parent,                 # {"session_id", "kind"}: fork/handoff lineage
    }


def _same(a: dict, b: dict) -> bool:
    strip = lambda d: {k: v for k, v in d.items() if k != "updated_at"}
    return strip(a) == strip(b)


def sessions_dir(root: str | Path) -> Path:
    return Path(root) / ".quirebook" / "sessions"


def write_card(root: str, c: dict) -> bool:
    """Writes the card if it changed. True if the file was written."""
    d = sessions_dir(root)
    p = d / f"{c['session_id']}.json"
    try:
        old = json.loads(p.read_text())
        if _same(old, c):
            return False
    except (OSError, ValueError):
        pass
    d.mkdir(parents=True, exist_ok=True)
    c = {**c, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    p.write_text(json.dumps(c, indent=2, ensure_ascii=False) + "\n")
    return True


def remove_card(root: str, session_id: str) -> bool:
    p = sessions_dir(root) / f"{session_id}.json"
    if p.exists():
        p.unlink()
        return True
    return False


def touch_machine(root: str) -> None:
    """Records where the project lives on this machine (rewritten at most once a day)."""
    m = machine()
    d = Path(root) / ".quirebook" / "machines"
    p = d / f"{m['id']}.json"
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        old = json.loads(p.read_text())
        if old.get("root") == str(root) and old.get("name") == m["name"] and \
                (old.get("last_seen") or "")[:10] == today:
            return
    except (OSError, ValueError):
        pass
    d.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"id": m["id"], "name": m["name"], "root": str(root),
                             "last_seen": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "quirebook_version": QUIREBOOK_VERSION}, indent=2) + "\n")


def sync_project(root: str, sessions: list[SessionSummary], state, links: list[dict] | None = None) -> dict:
    """Writes/updates the cards of this machine's sessions of the project."""
    from .tasks import effective_status, items
    private = state.private_ids()
    parents = {}
    for l in links or []:
        parents[l["child_id"]] = {"session_id": l["parent_id"], "kind": l["kind"]}
    written, removed = [], []
    for s in sessions:
        if s.n_prompts == 0 or s.archive_state == "archive_only":
            continue
        if s.session_id in private:
            if remove_card(root, s.session_id):
                removed.append(s.session_id)
            continue
        status, _ = effective_status(s, state.get(s.session_id))
        open_items = [i for i in items(s, state.done_keys(s.session_id)) if not i["done"]]
        parent = parents.get(s.session_id)
        if not parent and s.forked_from:
            parent = {"session_id": s.forked_from[-1], "kind": "fork"}
        if write_card(root, card(s, root, status, open_items, parent)):
            written.append(s.session_id)
    touch_machine(root)
    return {"written": written, "removed": removed}


def auto_sync(groups: dict[str, list[SessionSummary]], state, links: list[dict]) -> dict:
    """For every project with sharing turned on."""
    out = {}
    for root, ss in groups.items():
        if Path(root).is_dir() and is_shared(root):
            try:
                res = sync_project(root, ss, state, links)
            except OSError:
                continue
            if res["written"] or res["removed"]:
                out[root] = res
    return out


# --- reading ---------------------------------------------------------------------------------

def cards(root: str | Path) -> list[dict]:
    out = []
    d = sessions_dir(root)
    if not d.is_dir():
        return out
    for p in d.glob("*.json"):
        try:
            c = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(c, dict) and c.get("session_id"):
            out.append(c)
    out.sort(key=lambda c: c.get("last_ts") or "", reverse=True)
    return out


def machines(root: str | Path) -> list[dict]:
    out = []
    d = Path(root) / ".quirebook" / "machines"
    me = machine()["id"]
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            m = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        m["this"] = m.get("id") == me
        out.append(m)
    return out


def other_cards(root: str | Path, local_ids: set[str] = frozenset()) -> list[dict]:
    """Cards written by other machines (or by sessions no longer present here)."""
    me = machine()["id"]
    return [c for c in cards(root)
            if (c.get("machine") or {}).get("id") != me and c["session_id"] not in local_ids]


def team(root: str | Path) -> list[dict]:
    """Per author: sessions, cost, open steps, last activity, machines."""
    rows: dict[str, dict] = defaultdict(lambda: {"sessions": 0, "cost_usd": 0.0, "open_steps": 0,
                                                 "in_progress": 0, "last_ts": "", "machines": set()})
    for c in cards(root):
        r = rows[c.get("author") or "(unknown)"]
        r["sessions"] += 1
        r["cost_usd"] += c.get("cost_usd") or 0.0
        r["open_steps"] += len(c.get("open_steps") or [])
        r["in_progress"] += c.get("status") == "in_progress"
        r["last_ts"] = max(r["last_ts"], c.get("last_ts") or "")
        r["machines"].add((c.get("machine") or {}).get("name") or "?")
    out = [{"author": a, **{**r, "cost_usd": round(r["cost_usd"], 2),
                            "machines": sorted(r["machines"])}} for a, r in rows.items()]
    out.sort(key=lambda r: r["last_ts"], reverse=True)
    return out


def find_card(root: str | Path, ref: str) -> dict:
    found = [c for c in cards(root) if c["session_id"].startswith(ref)]
    if not found:
        raise LookupError(f"No shared session '{ref}' in {root}")
    if len(found) > 1:
        raise LookupError(f"'{ref}' is ambiguous: {', '.join(c['session_id'][:8] for c in found)}")
    return found[0]


def handoff_prompt(c: dict, extra: str | None = None) -> str:
    """First message for continuing, here, a session that ran on another machine."""
    who = " by " + c["author"] if c.get("author") else ""
    where = (c.get("machine") or {}).get("name") or "another machine"
    out = [f'I am continuing work started in a session on {where}{who}: "{c.get("title")}" '
           f"({c['session_id']}, last activity {(c.get('last_ts') or '')[:10]}).",
           "The transcript is not available here: only this summary."]
    for key, label in (("goal", "Goal"), ("summary", "What was done"), ("outcome", "Outcome")):
        if c.get(key):
            out += ["", f"## {label}\n{c[key]}"]
    if c.get("open_steps"):
        out += ["", "## Next steps still to do", *[f"- {x}" for x in c["open_steps"]]]
    if c.get("open_questions"):
        out += ["", "## Open questions", *[f"- {x}" for x in c["open_questions"]]]
    if c.get("files"):
        out += ["", "## Files touched (relative to the project)", *[f"- {f}" for f in c["files"][:25]]]
    if c.get("branch"):
        out += ["", f"The work was on the git branch `{c['branch']}`."]
    if extra:
        out += ["", f"## Instructions\n{extra.strip()}"]
    out += ["", "Before starting, check the current state of the files (pull first if needed), "
                "then briefly tell me where you suggest we pick up."]
    return "\n".join(out)
