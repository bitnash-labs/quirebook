"""Untrusted input from outside this machine, and secrets that must not leave it.

Session cards (.quirebook/ in a git repository) can be written by anyone with access to
the repository, and other machines' overviews by whoever controls them. Both are reduced
to known fields of known types before they reach the page: ids and statuses only in
their expected form, everything else plain text (the page escapes it too).

scrub() removes well-known secret formats from text that is about to be shared.
"""
from __future__ import annotations

import re
from pathlib import Path

SESSION_ID = re.compile(r"^[0-9A-Za-z-]{8,64}$")
STATUSES = {"in_progress", "blocked", "completed", "abandoned", "exploratory"}
LINK_KINDS = {"fork", "handoff", "subprocess"}


def session_id(v) -> str | None:
    return v if isinstance(v, str) and SESSION_ID.match(v) else None


def status(v) -> str | None:
    return v if v in STATUSES else None


def text(v, limit: int = 2000) -> str | None:
    if v is None or isinstance(v, (dict, list)):
        return None
    return str(v)[:limit]


def texts(v, limit: int = 2000, count: int = 200) -> list[str]:
    return [t for t in (text(x, limit) for x in (v if isinstance(v, list) else [])[:count]) if t]


def number(v, kind=float):
    try:
        return kind(v) if v is not None and not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None


def card(c) -> dict | None:
    """A card read from a repository, keeping only well-formed fields."""
    if not isinstance(c, dict) or not session_id(c.get("session_id")):
        return None
    m = c.get("machine") if isinstance(c.get("machine"), dict) else {}
    tok = c.get("tokens") if isinstance(c.get("tokens"), dict) else {}
    par = c.get("parent") if isinstance(c.get("parent"), dict) else None
    out = {
        "v": number(c.get("v"), int),
        "session_id": c["session_id"],
        "title": text(c.get("title"), 300), "author": text(c.get("author"), 120),
        "machine": {"id": text(m.get("id"), 80), "name": text(m.get("name"), 120)},
        "branch": text(c.get("branch"), 200),
        "first_ts": text(c.get("first_ts"), 40), "last_ts": text(c.get("last_ts"), 40),
        "updated_at": text(c.get("updated_at"), 40),
        "n_prompts": number(c.get("n_prompts"), int), "cost_usd": number(c.get("cost_usd")),
        "tokens": {"in": number(tok.get("in"), int), "out": number(tok.get("out"), int)},
        "status": status(c.get("status")),
        "goal": text(c.get("goal")), "summary": text(c.get("summary"), 6000),
        "outcome": text(c.get("outcome")), "topics": texts(c.get("topics"), 100, 30),
        "open_steps": texts(c.get("open_steps")), "open_questions": texts(c.get("open_questions")),
        "files": texts(c.get("files"), 500),
        "parent": ({"session_id": session_id(par.get("session_id")),
                    "kind": par.get("kind") if par.get("kind") in LINK_KINDS else None}
                   if par and session_id(par.get("session_id")) else None),
    }
    return out


CARD_ID = re.compile(r"^[0-9a-f]{6,32}$")
BOARD_COLUMNS = ("backlog", "todo", "doing", "blocked", "done")


def person(p) -> dict | None:
    if not isinstance(p, dict) or not text(p.get("id"), 80):
        return None
    return {"id": text(p.get("id"), 80), "name": text(p.get("name"), 120)}


def board_card(c) -> dict | None:
    """A team board card read from a repository."""
    if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not CARD_ID.match(c["id"]) \
            or not text(c.get("updated_at"), 40):
        return None
    deleted = c.get("deleted") is True
    if not deleted and not text(c.get("title"), 300):
        return None
    return {
        "id": c["id"], "deleted": deleted,
        "title": text(c.get("title"), 300), "notes": text(c.get("notes"), 5000),
        "col": c.get("col") if c.get("col") in BOARD_COLUMNS else "backlog",
        "position": number(c.get("position")) or 0.0,
        "assignee": person(c.get("assignee")), "author": person(c.get("author")),
        "updated_by": person(c.get("updated_by")),
        "sessions": [x for x in (c.get("sessions") if isinstance(c.get("sessions"), list) else [])[:50]
                     if session_id(x)],
        "source_session": session_id(c.get("source_session")),
        "created_at": text(c.get("created_at"), 40), "updated_at": text(c.get("updated_at"), 40),
        "done_at": text(c.get("done_at"), 40),
    }


def machine_entry(m) -> dict | None:
    if not isinstance(m, dict):
        return None
    return {"id": text(m.get("id"), 80), "name": text(m.get("name"), 120),
            "folder": text(m.get("folder"), 200) or text(Path(str(m.get("root") or "")).name, 200),
            "last_seen": text(m.get("last_seen"), 40)}


def remote_session(s) -> dict | None:
    """A session or task in another machine's overview."""
    if not isinstance(s, dict) or not session_id(s.get("session_id")):
        return None
    return {"session_id": s["session_id"], "title": text(s.get("title"), 300),
            "cwd": text(s.get("cwd"), 1000), "last_ts": text(s.get("last_ts"), 40),
            "n_prompts": number(s.get("n_prompts"), int), "cost_usd": number(s.get("cost_usd")),
            "live": bool(s.get("live")), "status": status(s.get("status")),
            "open_items": number(s.get("open_items"), int)}


# --- secrets ---------------------------------------------------------------------------------

REDACTED = "[redacted]"
_SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),                         # Anthropic, OpenAI, …
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),                    # AWS access key id
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),                   # Slack
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),                        # Google API key
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),   # JWT
]
_ASSIGNED = re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)"
                       r"(\s*[:=]\s*)([\"']?)[^\s\"',;]{4,}")


def scrub(v):
    """The same value with well-known secret formats replaced; lists and dicts recursively."""
    if isinstance(v, str):
        for rx in _SECRETS:
            v = rx.sub(REDACTED, v)
        return _ASSIGNED.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{REDACTED}", v)
    if isinstance(v, list):
        return [scrub(x) for x in v]
    if isinstance(v, dict):
        return {k: scrub(x) for k, x in v.items()}
    return v
