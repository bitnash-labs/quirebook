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


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _is_tool_result(content: Any) -> bool:
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def human_prompt(rec: dict) -> str | None:
    """The record's text if it is a prompt written by a person, otherwise None."""
    if rec.get("type") != "user" or rec.get("isMeta") or rec.get("isSidechain"):
        return None
    if rec.get("isCompactSummary"):
        return None
    content = rec.get("message", {}).get("content")
    if _is_tool_result(content):
        return None
    origin = rec.get("origin")
    if isinstance(origin, dict) and origin.get("kind") != "human":
        return None
    text = _text_of(content).strip()
    if not text or text.startswith(_NOT_HUMAN_PREFIXES):
        return None
    return text


def iter_records(path: Path, skip_heavy: bool = True) -> Iterator[dict]:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if skip_heavy:
                m = _TYPE_PREFIX.match(line)
                if m and m.group(1) in _SKIP_TYPES:
                    continue
                if '"attachment":{' in line[:200]:
                    continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue  # truncated line (session being written)


def parse_session(path: Path) -> SessionSummary:
    st = path.stat()
    s = SessionSummary(session_id=path.stem, path=str(path), project=path.parent.name,
                       size=st.st_size, mtime=st.st_mtime)
    tools: Counter[str] = Counter()
    models: Counter[str] = Counter()
    files: dict[str, None] = {}
    seen_msg: set[str] = set()
    est_cost = 0.0

    for rec in iter_records(path):
        t = rec.get("type")
        ts = rec.get("timestamp")
        if ts:
            s.first_ts = s.first_ts or ts
            s.last_ts = ts
        if rec.get("cwd") and not s.cwd and not rec.get("isSidechain"):
            s.cwd = rec["cwd"]          # startup folder, not the one from later cd commands
        if rec.get("gitBranch"):
            s.git_branch = rec["gitBranch"]
        if rec.get("version"):
            s.version = rec["version"]
        if rec.get("entrypoint"):
            s.entrypoint = rec["entrypoint"]

        if t == "derived-from":
            forks = [x.get("id") for x in rec.get("sessions") or [] if x.get("via") == "fork"]
            if forks:
                s.forked_from = [f for f in forks if f and f != s.session_id]
            for x in rec.get("sessions") or []:
                if x.get("via") == "subprocess" and x.get("started") == s.session_id \
                        and x.get("id") and x.get("id") != s.session_id:
                    s.started_by = x["id"]
        elif t == "custom-title":
            s.custom_title = rec.get("customTitle") or None
        elif t == "ai-title":
            s.ai_title = rec.get("aiTitle") or None
        elif t == "tag":
            s.tag = rec.get("tag") or None
        elif t == "last-prompt":
            s.last_prompt = _clip(rec.get("lastPrompt") or "") or s.last_prompt
        elif t == "cost-state":
            s.cost_usd = max(s.cost_usd, rec.get("totalCostUSD") or 0.0)
            s.lines_added = max(s.lines_added, rec.get("totalLinesAdded") or 0)
            s.lines_removed = max(s.lines_removed, rec.get("totalLinesRemoved") or 0)
        elif t == "system" and rec.get("subtype") == "compact_boundary":
            s.n_compactions += 1
        elif t == "user":
            if rec.get("isCompactSummary"):
                continue
            text = human_prompt(rec)
            if text:
                s.n_prompts += 1
                s.first_prompt = s.first_prompt or _clip(text)
                if len(s.prompts) < MAX_PROMPTS:
                    s.prompts.append(_clip(text, 300))
        elif t == "assistant":
            msg = rec.get("message", {})
            for b in msg.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    name = b.get("name", "?")
                    tools[name] += 1
                    fp = (b.get("input") or {}).get("file_path")
                    if name in _EDIT_TOOLS and fp:
                        files[fp] = None
                elif b.get("type") == "text" and b.get("text", "").strip() \
                        and not rec.get("isSidechain"):
                    s.last_assistant_text = _clip(b["text"])
            # The same API message is split across multiple lines (one per block):
            # count tokens and model only once.
            mid = msg.get("id")
            if mid and mid in seen_msg:
                continue
            if mid:
                seen_msg.add(mid)
            s.n_assistant += 1
            model = msg.get("model")
            if model and not model.startswith("<"):
                models[model] += 1
            u = msg.get("usage") or {}
            ti, tr, tw = (u.get("input_tokens") or 0, u.get("cache_read_input_tokens") or 0,
                          u.get("cache_creation_input_tokens") or 0)
            # In a fork the file also contains the responses of the originating session: they
            # are identified by requestSessionId. The other session already paid for those.
            if is_inherited(rec, s.session_id):
                s.inherited_cost += pricing.cost(model, u) or 0.0
            else:
                s.tokens_in += ti
                s.tokens_out += u.get("output_tokens") or 0
                s.tokens_cache_read += tr
                s.tokens_cache_write += tw
                est_cost += pricing.cost(model, u) or 0.0
            if not rec.get("isSidechain") and (ti + tr + tw):
                s.context_tokens = ti + tr + tw

    s.cost_estimate = est_cost
    if s.cost_usd == 0 and est_cost > 0:   # no cost-state: the session hasn't closed yet
        s.cost_usd, s.cost_estimated = est_cost, True
    s.tools = dict(tools.most_common())
    s.models = dict(models.most_common())
    s.files_edited = list(files)[:500]
    return s


def is_inherited(rec: dict, session_id: str) -> bool:
    """Response copied from another session via a fork (made and paid for by that one)."""
    req = rec.get("requestSessionId")
    return bool(req) and req != session_id


def timeline(path: Path, include_tools: bool = True) -> list[dict]:
    """The conversation in readable form: prompts, responses, tool calls."""
    out: list[dict] = []
    for rec in iter_records(path):
        t = rec.get("type")
        if rec.get("isSidechain"):
            continue
        ts = rec.get("timestamp")
        if t == "user":
            if rec.get("isCompactSummary"):
                out.append({"kind": "compact", "ts": ts,
                            "text": _clip(_text_of(rec["message"].get("content")), 2000)})
                continue
            text = human_prompt(rec)
            if text:
                out.append({"kind": "prompt", "ts": ts, "text": text})
        elif t == "assistant":
            for b in rec.get("message", {}).get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and b.get("text", "").strip():
                    out.append({"kind": "answer", "ts": ts, "text": b["text"]})
                elif include_tools and b.get("type") == "tool_use":
                    out.append({"kind": "tool", "ts": ts, "name": b.get("name"),
                                "text": _tool_hint(b.get("input") or {})})
        elif t in ("custom-title", "tag"):
            out.append({"kind": t, "ts": ts,
                        "text": rec.get("customTitle") or rec.get("tag") or ""})
    return out


def _tool_hint(inp: dict) -> str:
    for k in ("file_path", "command", "pattern", "url", "query", "description", "prompt"):
        if inp.get(k):
            return _clip(str(inp[k]), 160)
    return ""