"""Live meter for a session: tokens, estimated cost, context used.

Reads the .jsonl incrementally (only the new lines on each update), so it
also works on files of hundreds of MB while the session is in progress.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import pricing
from .parser import is_inherited
from .paths import claude_dir, projects_dir


@dataclass
class Meter:
    path: Path
    offset: int = 0
    seen: set = field(default_factory=set)
    turns: int = 0                      # Claude responses (distinct API messages)
    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0
    cost: float = 0.0
    unpriced: int = 0                   # responses from models without a price list
    context: int = 0                    # context of the last response
    model: str | None = None
    last_ts: str | None = None
    recorded_cost: float | None = None  # Claude Code's cost-state, if present
    inherited_cost: float = 0.0         # responses copied from the originating session (fork)

    def update(self) -> "Meter":
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            return self
        if size < self.offset:              # file rewritten: start over
            self.__init__(self.path)
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            data = f.read()
        end = data.rfind(b"\n")             # complete lines only: the last one may be partial
        if end == -1:
            return self
        self.offset += end + 1
        for raw in data[:end].split(b"\n"):
            if b'"assistant"' not in raw[:400] and b'"cost-state"' not in raw[:40]:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if d.get("type") == "cost-state":
                self.recorded_cost = d.get("totalCostUSD")
                continue
            if d.get("type") != "assistant" or d.get("isSidechain"):
                continue
            m = d.get("message") or {}
            mid = m.get("id")
            if mid in self.seen:
                continue
            if mid:
                self.seen.add(mid)
            u = m.get("usage") or {}
            model = m.get("model")
            if model and model.startswith("<"):          # synthetic responses, no cost
                continue
            ctx = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + \
                  (u.get("cache_creation_input_tokens") or 0)
            if ctx:
                self.context = ctx
            self.model = model or self.model
            self.last_ts = d.get("timestamp") or self.last_ts
            if is_inherited(d, self.path.stem):     # already paid for by the originating session
                self.inherited_cost += pricing.cost(model, u) or 0.0
                continue
            self.turns += 1
            self.tokens_in += u.get("input_tokens") or 0
            self.tokens_out += u.get("output_tokens") or 0
            self.cache_read += u.get("cache_read_input_tokens") or 0
            self.cache_write += u.get("cache_creation_input_tokens") or 0
            c = pricing.cost(model, u)
            if c is None:
                self.unpriced += 1
            else:
                self.cost += c
        return self

    def totals(self) -> dict:
        return {"turns": self.turns, "tokens_in": self.tokens_in, "tokens_out": self.tokens_out,
                "cache_read": self.cache_read, "cache_write": self.cache_write, "cost": self.cost}


def find_session_file(session_id: str) -> Path | None:
    hits = list(projects_dir().glob(f"*/{session_id}.jsonl"))
    return hits[0] if hits else None


def compact_threshold(model: str | None) -> int | None:
    """Auto-compact threshold set by the user (modelSettings), if any."""
    try:
        s = json.loads((claude_dir() / "settings.json").read_text())
    except (OSError, ValueError):
        return None
    for name, cfg in (s.get("modelSettings") or {}).items():
        if model and model.startswith(name) and isinstance(cfg, dict) and cfg.get("autoCompactWindow"):
            return int(cfg["autoCompactWindow"])
    return s.get("autoCompactWindow") if isinstance(s.get("autoCompactWindow"), int) else None


def snapshot(m: Meter, baseline: dict | None) -> dict:
    window = pricing.context_window(m.model)
    compact = compact_threshold(m.model)
    limit = min(window, compact) if compact else window
    t = m.totals()
    since = {k: t[k] - (baseline or {}).get(k, 0) for k in t} if baseline else None
    return {
        "model": m.model, "last_ts": m.last_ts,
        "context": m.context, "window": window, "compact_at": compact,
        "context_pct": m.context / limit if limit else None,
        "context_left": max(0, limit - m.context),
        "total": t, "since_open": since,
        "recorded_cost": m.recorded_cost, "unpriced": m.unpriced, "inherited_cost": m.inherited_cost,
        "cache_ratio": (m.cache_read / (m.cache_read + m.cache_write + m.tokens_in)
                        if (m.cache_read + m.cache_write + m.tokens_in) else None),
    }