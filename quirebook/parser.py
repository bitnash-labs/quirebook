"""Reading Claude Code session files (~/.claude/projects/<project>/<id>.jsonl).

Each line of the file is a JSON record. The ones we care about:
  user / assistant      conversation messages
  custom-title          title given with /rename (or by Quirebook)
  ai-title              automatically generated title
  tag                   session tag
  last-prompt           last prompt typed
  cost-state            cumulative cost and duration
Some records (api-request-blob, api-request-shape, attachment) are huge and
we don't need them: we discard them without JSON parsing, so even files of hundreds of
MB are read in a few seconds.

The format is Claude Code's, undocumented, and changes between versions. So:
  - a record of an unexpected shape never stops the reading: it is skipped and counted;
  - every session keeps count of its records, the unknown types and the records that
    could not be read (fmt_*): format_health() looks at the recent sessions and says when
    Claude Code's format seems to have changed (qb status, the Today page);
  - tests/fixtures holds anonymised sessions of several Claude Code versions (KNOWN_TYPES
    and TESTED_VERSION say which), each checked against the values it must give.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

from . import pricing

# Records with {"type":"..." at the start of the line that are never needed.
_SKIP_TYPES = {"api-request-blob", "api-request-shape", "api-request", "api-request-route",
               "file-history-snapshot", "data-flow-records", "data-flow-incomplete",
               "atis-latch", "session-owner"}
_TYPE_PREFIX = re.compile(r'^\{"type":"([a-z-]+)"')
# Record types read or knowingly ignored. Anything else is "unknown": a new kind of record,
# a sign that the format moved on (counted, never an error).
KNOWN_TYPES = _SKIP_TYPES | {
    "user", "assistant", "system", "summary", "custom-title", "ai-title", "tag", "last-prompt",
    "cost-state", "derived-from", "attachment", "permission-mode", "mode", "queue-operation",
    "file-history-delta", "bridge-session", "tools-used", "artifact-autoreact-ledger",
    "progress", "agent-name", "pr-link"}
TESTED_VERSION = "2.1.337"          # newest Claude Code version in tests/fixtures
_NOT_HUMAN_PREFIXES = ("<command-", "<local-command", "<bash-", "<system-reminder",
                       "<task-notification", "<user-memory-input", "Caveat:")
_EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

MAX_PROMPTS = 200
TEXT_CLIP = 500


@dataclass
class SessionSummary:
    session_id: str
    path: str
    project: str                      # folder name in ~/.claude/projects
    size: int = 0
    mtime: float = 0.0
    cwd: str | None = None
    git_branch: str | None = None
    first_ts: str | None = None
    last_ts: str | None = None
    custom_title: str | None = None
    ai_title: str | None = None
    tag: str | None = None
    first_prompt: str | None = None
    last_prompt: str | None = None
    last_assistant_text: str | None = None
    prompts: list[str] = field(default_factory=list)
    n_prompts: int = 0
    n_assistant: int = 0
    n_compactions: int = 0
    tools: dict[str, int] = field(default_factory=dict)
    models: dict[str, int] = field(default_factory=dict)
    files_edited: list[str] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cache_read: int = 0
    tokens_cache_write: int = 0
    context_tokens: int = 0           # context size at the last turn
    cost_usd: float = 0.0
    cost_estimated: bool = False      # True: Claude Code hasn't recorded the cost yet (open session)
    inherited_cost: float = 0.0       # estimate of responses copied from another session (fork)
    cost_estimate: float = 0.0        # estimate of own responses, from tokens
    forked_from: list[str] = field(default_factory=list)   # fork chain, oldest first
    started_by: str | None = None     # session that launched this one as a subprocess (claude -p, Quirebook)
    lines_added: int = 0
    lines_removed: int = 0
    version: str | None = None
    entrypoint: str | None = None
    fmt_records: int = 0              # records read (heavy ones skipped unread are not counted)
    fmt_unknown: dict[str, int] = field(default_factory=dict)   # record types not in KNOWN_TYPES
    fmt_broken: int = 0               # lines that are not JSON objects, or records of an unexpected shape
    ai_summary: dict | None = None    # generated summary (summaries table), not from the file
    archive_state: str | None = None  # None, 'synced', 'stale', 'archive_only'

    @property
    def title(self) -> str:
        return (self.custom_title or self.ai_title or _clip(self.first_prompt or "", 80)
                or "(untitled)")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["title"] = self.title
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "SessionSummary":
        d = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**d)


def _clip(s: str, n: int = TEXT_CLIP) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _d(x: Any) -> dict:
    """x if it is a dict: the fields of a record may change shape from one version to the next."""
    return x if isinstance(x, dict) else {}


def _n(x: Any) -> float:
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def _str(x: Any) -> str | None:
    return x if isinstance(x, str) and x else None


def _blocks(content: Any) -> list[dict]:
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b["text"] for b in _blocks(content)
                     if b.get("type") == "text" and isinstance(b.get("text"), str))


def _is_tool_result(content: Any) -> bool:
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def human_prompt(rec: dict) -> str | None:
    """The record's text if it is a prompt written by a person, otherwise None."""
    if rec.get("type") != "user" or rec.get("isMeta") or rec.get("isSidechain"):
        return None
    if rec.get("isCompactSummary"):
        return None
    content = _d(rec.get("message")).get("content")
    if _is_tool_result(content):
        return None
    origin = rec.get("origin")
    if isinstance(origin, dict) and origin.get("kind") != "human":
        return None
    text = _text_of(content).strip()
    if not text or text.startswith(_NOT_HUMAN_PREFIXES):
        return None
    return text


def iter_records(path: Path, skip_heavy: bool = True, bad: list | None = None) -> Iterator[dict]:
    """The file's records (dicts). Lines that are not a JSON object are skipped; if `bad` is
    given, one item is appended to it for each, except an unfinished last line (being written)."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if skip_heavy:
                m = _TYPE_PREFIX.match(line)
                if m and m.group(1) in _SKIP_TYPES:
                    continue
                if '"attachment":{' in line[:200]:
                    continue
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                if bad is not None and line.endswith("\n"):
                    bad.append(1)           # a whole line that is not JSON (the unfinished last one is fine)
                continue
            if isinstance(rec, dict):
                yield rec
            elif bad is not None:
                bad.append(1)


def parse_session(path: Path) -> SessionSummary:
    st = path.stat()
    s = SessionSummary(session_id=path.stem, path=str(path), project=path.parent.name,
                       size=st.st_size, mtime=st.st_mtime)
    tools: Counter[str] = Counter()
    models: Counter[str] = Counter()
    files: dict[str, None] = {}
    seen_msg: set[str] = set()

    bad: list = []
    unknown: Counter[str] = Counter()
    acc = {"est_cost": 0.0}
    for rec in iter_records(path, bad=bad):
        s.fmt_records += 1
        t = rec.get("type")
        if t not in KNOWN_TYPES:
            unknown[str(t)[:40]] += 1
        try:
            _read_record(s, rec, t, tools, models, files, seen_msg, acc)
        except (TypeError, AttributeError, ValueError, KeyError):
            s.fmt_broken += 1               # an unexpected shape: skip it, keep reading
    est_cost = acc["est_cost"]
    s.fmt_broken += len(bad)
    s.fmt_unknown = dict(unknown.most_common(20))

    s.cost_estimate = est_cost
    if s.cost_usd == 0 and est_cost > 0:   # no cost-state: the session hasn't closed yet
        s.cost_usd, s.cost_estimated = est_cost, True
    s.tools = dict(tools.most_common())
    s.models = dict(models.most_common())
    s.files_edited = list(files)[:500]
    return s


def _read_record(s: SessionSummary, rec: dict, t: Any, tools: Counter, models: Counter,
                 files: dict, seen_msg: set, acc: dict) -> None:
    ts = _str(rec.get("timestamp"))
    if ts:
        s.first_ts = s.first_ts or ts
        s.last_ts = ts
    if _str(rec.get("cwd")) and not s.cwd and not rec.get("isSidechain"):
        s.cwd = rec["cwd"]          # startup folder, not the one from later cd commands
    for key, attr in (("gitBranch", "git_branch"), ("version", "version"), ("entrypoint", "entrypoint")):
        if _str(rec.get(key)):
            setattr(s, attr, rec[key])

    if t == "derived-from":
        links = [_d(x) for x in rec.get("sessions") or [] if isinstance(x, dict)]
        forks = [x.get("id") for x in links if x.get("via") == "fork" and _str(x.get("id"))]
        if forks:
            s.forked_from = [f for f in forks if f != s.session_id]
        for x in links:
            if x.get("via") == "subprocess" and x.get("started") == s.session_id \
                    and _str(x.get("id")) and x["id"] != s.session_id:
                s.started_by = x["id"]
    elif t == "custom-title":
        s.custom_title = _str(rec.get("customTitle"))
    elif t == "ai-title":
        s.ai_title = _str(rec.get("aiTitle"))
    elif t == "tag":
        s.tag = _str(rec.get("tag"))
    elif t == "last-prompt":
        s.last_prompt = _clip(_str(rec.get("lastPrompt")) or "") or s.last_prompt
    elif t == "cost-state":
        s.cost_usd = max(s.cost_usd, _n(rec.get("totalCostUSD")))
        s.lines_added = max(s.lines_added, int(_n(rec.get("totalLinesAdded"))))
        s.lines_removed = max(s.lines_removed, int(_n(rec.get("totalLinesRemoved"))))
    elif t == "system" and rec.get("subtype") == "compact_boundary":
        s.n_compactions += 1
    elif t == "user":
        if not isinstance(rec.get("message"), dict):
            raise ValueError("user record without a message")
        text = human_prompt(rec)
        if text:
            s.n_prompts += 1
            s.first_prompt = s.first_prompt or _clip(text)
            if len(s.prompts) < MAX_PROMPTS:
                s.prompts.append(_clip(text, 300))
    elif t == "assistant":
        msg = rec.get("message")
        if not isinstance(msg, dict):
            raise ValueError("assistant record without a message")
        for b in _blocks(msg.get("content")):
            if b.get("type") == "tool_use":
                name = _str(b.get("name")) or "?"
                tools[name] += 1
                fp = _str(_d(b.get("input")).get("file_path"))
                if name in _EDIT_TOOLS and fp:
                    files[fp] = None
            elif b.get("type") == "text" and (_str(b.get("text")) or "").strip() \
                    and not rec.get("isSidechain"):
                s.last_assistant_text = _clip(b["text"])
        # The same API message is split across multiple lines (one per block):
        # count tokens and model only once.
        mid = _str(msg.get("id"))
        if mid and mid in seen_msg:
            return
        if mid:
            seen_msg.add(mid)
        s.n_assistant += 1
        model = _str(msg.get("model"))
        if model and not model.startswith("<"):
            models[model] += 1
        u = _d(msg.get("usage"))
        ti, tr, tw = (int(_n(u.get("input_tokens"))), int(_n(u.get("cache_read_input_tokens"))),
                      int(_n(u.get("cache_creation_input_tokens"))))
        # In a fork the file also contains the responses of the originating session: they
        # are identified by requestSessionId. The other session already paid for those.
        if is_inherited(rec, s.session_id):
            s.inherited_cost += pricing.cost(model, u) or 0.0
        else:
            s.tokens_in += ti
            s.tokens_out += int(_n(u.get("output_tokens")))
            s.tokens_cache_read += tr
            s.tokens_cache_write += tw
            acc["est_cost"] += pricing.cost(model, u) or 0.0
        if not rec.get("isSidechain") and (ti + tr + tw):
            s.context_tokens = ti + tr + tw


def is_inherited(rec: dict, session_id: str) -> bool:
    """Response copied from another session via a fork (made and paid for by that one)."""
    req = rec.get("requestSessionId")
    return bool(req) and req != session_id


def timeline(path: Path, include_tools: bool = True) -> list[dict]:
    """The conversation in readable form: prompts, responses, tool calls."""
    out: list[dict] = []
    for rec in iter_records(path):
        try:
            _timeline_record(out, rec, include_tools)
        except (TypeError, AttributeError, ValueError, KeyError):
            continue                        # an unexpected shape: counted by parse_session
    return out


def _timeline_record(out: list[dict], rec: dict, include_tools: bool) -> None:
    t = rec.get("type")
    if rec.get("isSidechain"):
        return
    ts = _str(rec.get("timestamp"))
    if t == "user":
        if rec.get("isCompactSummary"):
            out.append({"kind": "compact", "ts": ts,
                        "text": _clip(_text_of(_d(rec.get("message")).get("content")), 2000)})
            return
        text = human_prompt(rec)
        if text:
            out.append({"kind": "prompt", "ts": ts, "text": text})
    elif t == "assistant":
        for b in _blocks(_d(rec.get("message")).get("content")):
            if b.get("type") == "text" and (_str(b.get("text")) or "").strip():
                out.append({"kind": "answer", "ts": ts, "text": b["text"]})
            elif include_tools and b.get("type") == "tool_use":
                out.append({"kind": "tool", "ts": ts, "name": _str(b.get("name")),
                            "text": _tool_hint(_d(b.get("input")))})
    elif t in ("custom-title", "tag"):
        out.append({"kind": t, "ts": ts,
                    "text": _str(rec.get("customTitle")) or _str(rec.get("tag")) or ""})


def _tool_hint(inp: dict) -> str:
    for k in ("file_path", "command", "pattern", "url", "query", "description", "prompt"):
        if inp.get(k):
            return _clip(str(inp[k]), 160)
    return ""

# --- has Claude Code's format changed? -------------------------------------------------------

HEALTH_DAYS = 14
BROKEN_RATIO = 0.01         # over 1% of the records unreadable
EMPTY_RATIO = 0.3           # over 30% of the sessions with no conversation recognised


def _version_key(v: str | None) -> tuple:
    try:
        return tuple(int(x) for x in (v or "").split("."))
    except ValueError:
        return ()


def format_health(sessions: list[SessionSummary], days: int = HEALTH_DAYS) -> dict:
    """Looks at the sessions of the last `days` days: are they being read as they should?
    problems: what to tell the user (empty = fine). unknown_types: new kinds of records,
    usually harmless metadata, shown for information."""
    from datetime import datetime, timedelta, timezone
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    recent = [s for s in sessions if (s.last_ts or "") >= since and s.fmt_records]
    records = sum(s.fmt_records for s in recent)
    broken = sum(s.fmt_broken for s in recent)
    unknown: Counter[str] = Counter()
    for s in recent:
        unknown.update(s.fmt_unknown or {})
    # a session with plenty of records but neither prompts nor answers: its conversation was not recognised
    empty = [s for s in recent if s.fmt_records >= 20 and not s.n_prompts and not s.n_assistant]
    newest = max((s.version for s in recent if s.version), key=_version_key, default=None)
    problems = []
    if records and broken >= 5 and broken / records > BROKEN_RATIO:
        problems.append(f"{broken} of {records} records of the recent sessions could not be read")
    if len(empty) >= 2 and len(empty) / len(recent) > EMPTY_RATIO:
        problems.append(f"in {len(empty)} of {len(recent)} recent sessions no conversation was recognised")
    if problems and newest and _version_key(newest) > _version_key(TESTED_VERSION):
        problems.append(f"Claude Code {newest} is newer than the last version tested with Quirebook ({TESTED_VERSION})")
    return {"ok": not problems, "problems": problems, "sessions": len(recent), "records": records,
            "broken": broken, "unknown_types": dict(unknown.most_common(10)),
            "newest_version": newest, "tested_version": TESTED_VERSION, "days": days}
