"""Context and cost optimisation.

Dollar costs are the ones Claude Code itself records for each session (cost-state):
Quirebook uses no price lists of its own. For context we reason in tokens, which are measured:

- fixed weight: CLAUDE.md and the memory index (MEMORY.md) go into EVERY request;
- cache efficiency: share of input tokens read from the cache (they cost far less
  than those written to the cache or sent without cache);
- resume cost: when resuming a session after a long pause, the cache has expired and all
  the context must be rewritten; a handoff restarts from a few kB.

Token estimates from text use ~3.5 characters per token: they are indicative.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .identity import display_name
from .parser import SessionSummary
from .paths import projects_dir

CHARS_PER_TOKEN = 3.5
BIG_CONTEXT = 200_000          # above this, resuming is quite expensive
HEAVY_CLAUDE_MD = 2_500        # tokens: above this, CLAUDE.md needs trimming
LOW_CACHE = 0.70               # below this cache share, something is wasting
HANDOFF_TOKENS = 3_000         # order of magnitude of a handoff message


def est_tokens(chars: int) -> int:
    return int(chars / CHARS_PER_TOKEN)


def cache_ratio(s: SessionSummary) -> float | None:
    total = s.tokens_in + s.tokens_cache_read + s.tokens_cache_write
    return s.tokens_cache_read / total if total >= 50_000 else None


def fixed_weight(root: str, cwds: set[str]) -> dict:
    """Tokens that every request of this project carries along."""
    from .projects import shared_context
    files = []
    for c in shared_context(root, cwds):
        # of the memory files only the MEMORY.md index is loaded automatically, the others on request
        if c["kind"] == "memory" and Path(c["path"]).name != "MEMORY.md":
            continue
        files.append({"path": c["path"], "kind": c["kind"], "tokens": est_tokens(c["size"])})
    return {"tokens": sum(f["tokens"] for f in files), "files": files}


def _ts(s: SessionSummary) -> datetime | None:
    try:
        return datetime.fromisoformat(s.last_ts.replace("Z", "+00:00")) if s.last_ts else None
    except ValueError:
        return None


def overview(sessions: list[SessionSummary], groups: dict[str, list[SessionSummary]]) -> dict:
    now = datetime.now(timezone.utc)
    real = [s for s in sessions if s.n_prompts > 0 or s.cost_usd > 0]
    by_month: dict[str, float] = defaultdict(float)
    for s in real:
        t = _ts(s)
        by_month[t.strftime("%Y-%m") if t else "?"] += s.cost_usd

    def within(days):
        return sum(s.cost_usd for s in real if (t := _ts(s)) and now - t <= timedelta(days=days))

    projects = []
    for root, ss in groups.items():
        if not ss:
            continue
        cwds = {s.cwd for s in ss if s.cwd}
        projects.append({"root": root, "name": display_name(root), "sessions": len(ss),
                         "cost_usd": sum(s.cost_usd for s in ss),
                         "fixed": fixed_weight(root, cwds)})
    projects.sort(key=lambda p: -p["cost_usd"])

    cache_read = sum(s.tokens_cache_read for s in real)
    cache_all = cache_read + sum(s.tokens_in + s.tokens_cache_write for s in real)
    return {
        "total_usd": sum(s.cost_usd for s in real),
        "last_7_usd": within(7), "last_30_usd": within(30),
        "sessions": len(real),
        "avg_usd": (sum(s.cost_usd for s in real) / len(real)) if real else 0,
        "cache_ratio": cache_read / cache_all if cache_all else None,
        "by_month": dict(sorted(by_month.items())),
        "projects": projects,
        "top_sessions": [session_costs(s) for s in sorted(real, key=lambda s: -s.cost_usd)[:12]],
    }


def session_costs(s: SessionSummary) -> dict:
    return {"session_id": s.session_id, "title": s.title, "cwd": s.cwd, "cost_usd": s.cost_usd,
            "cost_estimated": s.cost_estimated,
            "context_tokens": s.context_tokens, "cache_ratio": cache_ratio(s),
            "n_compactions": s.n_compactions, "n_prompts": s.n_prompts, "last_ts": s.last_ts,
            "status": (s.ai_summary or {}).get("status")}


def advice(sessions: list[SessionSummary], groups: dict[str, list[SessionSummary]],
           statuses: dict[str, str | None]) -> list[dict]:
    """Concrete advice, most useful first. statuses: session_id -> effective activity status."""
    out: list[dict] = []
    home = str(Path.home())

    # 1. huge sessions still to be carried forward: a handoff is better than resuming them
    for s in sessions:
        st = statuses.get(s.session_id)
        if s.context_tokens >= BIG_CONTEXT and st in ("in_progress", "blocked"):
            out.append({"kind": "handoff", "weight": s.context_tokens, "session_id": s.session_id,
                        "title": f"«{s.title}» has a context of {s.context_tokens // 1000}k tokens",
                        "detail": f"Resuming it after a pause means rewriting ~{s.context_tokens // 1000}k tokens to the cache "
                                  f"on every resume. A handoff restarts like a new session (system prompt, tools, CLAUDE.md) "
                                  f"plus ~{HANDOFF_TOKENS // 1000}k tokens of summary, open steps and notes, and the transcript "
                                  "stays available for reference (qb costs --handoff: what it would have saved).",
                        "action": "Continue in new session"})

    # 2. heavy CLAUDE.md / memory: paid for on every request
    for root, ss in groups.items():
        if not ss:
            continue
        fw = fixed_weight(root, {s.cwd for s in ss if s.cwd})
        if fw["tokens"] >= HEAVY_CLAUDE_MD:
            out.append({"kind": "claude-md", "weight": fw["tokens"] * 50, "root": root,
                        "title": f"{display_name(root)}: ~{fw['tokens'] // 100 / 10:.1f}k fixed tokens in every request",
                        "detail": "CLAUDE.md and the memory index go into every request of the project. "
                                  "Move the details into project files that Claude reads only when needed, "
                                  "and keep only the essential rules in CLAUDE.md.",
                        "files": fw["files"], "action": "Open the project"})

    # 3. sessions started in the home: no CLAUDE.md or project memory
    for s in sessions:
        if s.cwd == home and s.cost_usd >= 5:
            out.append({"kind": "home", "weight": int(s.cost_usd * 1000), "session_id": s.session_id,
                        "title": f"«{s.title}» was started in the home ({s.cost_usd:.0f} $)",
                        "detail": "Outside a project folder Claude finds neither CLAUDE.md nor the project "
                                  "memory, and every session starts from scratch. Initialise a project for that work "
                                  "and continue there with a handoff.",
                        "action": "New project"})

    # 4. cache underused on important sessions
    for s in sessions:
        r = cache_ratio(s)
        if r is not None and r < LOW_CACHE and s.cost_usd >= 2:
            out.append({"kind": "cache", "weight": int(s.cost_usd * 300), "session_id": s.session_id,
                        "title": f"«{s.title}»: only {r * 100:.0f}% of input from the cache",
                        "detail": "A lot of context was rewritten instead of being reread from the cache: this happens with "
                                  "long pauses between messages (the cache expires), model changes or "
                                  "frequent compactions. Group the work into continuous blocks.",
                        "action": "Open the session"})

    out.sort(key=lambda a: -a["weight"])
    return out