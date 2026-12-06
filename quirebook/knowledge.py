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
from . import safe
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


# Team rules, versioned with the project in .quirebook/project.json under "team": the team
# decides them and can change them at any time. Each person can be stricter for themselves
# (personal setting, never shared), never looser.
#   share_policy       off: nothing is shared · review: only the sessions you publish, after
#                      seeing the card · auto: every session (as before policies existed)
#   show_costs         cost and tokens on the cards and per person
#   allow_transcripts  whole conversations may be shared on explicit request (not available yet)
POLICIES = ("off", "review", "auto")
TEAM_DEFAULTS = {"share_policy": "review", "show_costs": False, "allow_transcripts": False}


def _write_meta(root: str | Path, meta: dict) -> None:
    _project_json(root).write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")


def _require_meta(root: str | Path) -> dict:
    meta = project_meta(root)
    if meta is None:
        raise ValueError(f"{root} is not initialised: run `qb init {root}` first "
                         "(it gives the project a stable id)")
    return meta


def team_settings(root: str | Path) -> dict:
    meta = project_meta(root) or {}
    team = meta.get("team") if isinstance(meta.get("team"), dict) else {}
    out = dict(TEAM_DEFAULTS)
    if "share_policy" not in team:
        # before policies existed: "share": true meant every session, absent meant nothing yet
        out["share_policy"] = "auto" if meta.get("share") else ("review" if "share" not in meta else "off")
    for k, v in team.items():
        if k == "share_policy" and v in POLICIES or k in ("show_costs", "allow_transcripts") and isinstance(v, bool):
            out[k] = v
    return out


def set_team_settings(root: str | Path, **changes) -> dict:
    meta = _require_meta(root)
    team = dict(team_settings(root))
    for k, v in changes.items():
        if v is None:
            continue
        if k == "share_policy":
            if v not in POLICIES:
                raise ValueError(f"share_policy must be one of {', '.join(POLICIES)}")
        elif k in ("show_costs", "allow_transcripts"):
            v = bool(v)
        else:
            raise ValueError(f"Unknown team setting '{k}'")
        team[k] = v
    meta["team"] = team
    meta.pop("share", None)                       # replaced by team.share_policy
    _write_meta(root, meta)
    return team


def _personal() -> dict:
    from .archive import settings
    p = settings().get("share_personal")
    return p if isinstance(p, dict) else {}


def personal_policy(root: str | Path) -> str | None:
    """Your own limit for this project (None = follow the project's rule)."""
    v = _personal().get(str(root))
    return v if v in POLICIES else None


def set_personal_policy(root: str | Path, policy: str | None) -> None:
    from .archive import _settings_path, settings
    if policy is not None and policy not in POLICIES:
        raise ValueError(f"policy must be one of {', '.join(POLICIES)}")
    s = settings()
    p = s.get("share_personal") if isinstance(s.get("share_personal"), dict) else {}
    if policy is None:
        p.pop(str(root), None)
    else:
        p[str(root)] = policy
    s["share_personal"] = p
    _settings_path().write_text(json.dumps(s, indent=2))


def effective_policy(root: str | Path) -> str:
    """The stricter of the project's rule and your own."""
    if project_meta(root) is None:
        return "off"
    team = team_settings(root)["share_policy"]
    mine = personal_policy(root)
    return min(team, mine, key=POLICIES.index) if mine else team


def is_shared(root: str | Path) -> bool:
    """Something of this machine may be shared from this project."""
    return effective_policy(root) != "off"


def set_shared(root: str | Path, on: bool, policy: str | None = None) -> dict:
    """on: the given policy (default review); off: nothing is shared."""
    _require_meta(root)
    return set_team_settings(root, share_policy=(policy or "review") if on else "off")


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
    return safe.scrub({                   # well-known secret formats never leave the machine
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
    })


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
    policy = effective_policy(root)
    published = state.published_ids()
    show_costs = team_settings(root)["show_costs"]
    parents = {}
    for l in links or []:
        parents[l["child_id"]] = {"session_id": l["parent_id"], "kind": l["kind"]}
    written, removed = [], []
    for s in sessions:
        if s.n_prompts == 0 or s.archive_state == "archive_only":
            continue
        if s.session_id in private or (policy == "review" and s.session_id not in published) \
                or policy == "off":
            if remove_card(root, s.session_id):
                removed.append(s.session_id)
            continue
        status, _ = effective_status(s, state.get(s.session_id))
        open_items = [i for i in items(s, state.done_keys(s.session_id)) if not i["done"]]
        parent = parents.get(s.session_id)
        if not parent and s.forked_from:
            parent = {"session_id": s.forked_from[-1], "kind": "fork"}
        c = card(s, root, status, open_items, parent)
        if not show_costs:
            c.pop("cost_usd", None); c.pop("tokens", None)
        if write_card(root, c):
            written.append(s.session_id)
    if written or (sessions_dir(root).is_dir() and any(sessions_dir(root).glob("*.json"))):
        touch_machine(root)               # only once something of ours is shared
    return {"written": written, "removed": removed}


def to_review(root: str | Path, sessions: list[SessionSummary], state) -> list[SessionSummary]:
    """With the review policy: sessions with a summary not yet published nor kept private."""
    if effective_policy(root) != "review":
        return []
    done = state.published_ids() | state.private_ids()
    return [s for s in sessions if s.ai_summary and s.n_prompts and s.session_id not in done
            and s.archive_state != "archive_only"]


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
            c = safe.card(json.loads(p.read_text()))    # written by anyone with repo access
        except (OSError, ValueError):
            continue
        if c:
            out.append(c)
    out.sort(key=lambda c: c.get("last_ts") or "", reverse=True)
    return out


def machines(root: str | Path) -> list[dict]:
    out = []
    d = Path(root) / ".quirebook" / "machines"
    me = machine()["id"]
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            m = safe.machine_entry(json.loads(p.read_text()))
        except (OSError, ValueError):
            continue
        if not m:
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
