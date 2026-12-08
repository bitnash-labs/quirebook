"""Would a handoff have saved money? An estimate on your real sessions, not a promise.

For every session whose context grew past a threshold (default: costs.BIG_CONTEXT, where
Quirebook suggests a handoff), the answers that came after that point are priced again as
if a handoff had happened there:

  - the new session starts from what a new session really costs here: the median context of
    the first answer of your sessions that are not forks (system prompt, tools, CLAUDE.md,
    first message) plus the handoff message Quirebook builds from the session's summary;
  - the rule is "hand off whenever the context passes the threshold": every later answer
    carries the same growth it really had, minus the old context it no longer drags along,
    and when that grows past the threshold again there is another handoff (and summary). Those tokens are taken off what the answer paid for them: first from
    the cache reads, then from the cache writes (after a pause the whole context is
    rewritten to the cache, which is where a handoff saves most), at the model's prices;
  - the summary is paid for (its recorded cost, or an estimate with haiku);
  - at a compaction Claude Code restarted from a summary by itself: the simulated session
    starts again from there too.

What it cannot see: whether the work would have gone as well. The new session knows only the
summary, and may spend tokens reading files again; `rereading_breakeven` says how many
tokens each new session could read again (written to the cache once, then carried in every
later answer) before the saving is gone. Measured handoffs (sessions continued with
Quirebook) are listed apart, with what the new session actually cost.
"""
from __future__ import annotations

from pathlib import Path

from . import costs, pricing
from .parser import SessionSummary, _d, _n, _str, is_inherited, iter_records

CHARS_PER_TOKEN = 3.5          # rough size of a message in tokens
SUMMARY_PRICE_PER_KCHAR = 0.0003   # haiku reading ~1k characters of transcript, when no cost was recorded


def answers(path: Path, session_id: str) -> list[dict]:
    """The session's own main-thread answers, in order: context, usage, model, and whether a
    compaction came just before."""
    out, seen, compacted = [], set(), False
    for rec in iter_records(path):
        t = rec.get("type")
        if t == "system" and rec.get("subtype") == "compact_boundary":
            compacted = True
            continue
        if t != "assistant" or rec.get("isSidechain") or is_inherited(rec, session_id):
            continue
        m = _d(rec.get("message"))
        mid = _str(m.get("id"))
        if mid in seen:
            continue
        if mid:
            seen.add(mid)
        model = _str(m.get("model"))
        if not model or model.startswith("<"):
            continue
        u = _d(m.get("usage"))
        use = {k: int(_n(u.get(k))) for k in ("input_tokens", "cache_read_input_tokens",
                                              "cache_creation_input_tokens", "output_tokens")}
        ctx = use["input_tokens"] + use["cache_read_input_tokens"] + use["cache_creation_input_tokens"]
        if not ctx:
            continue
        out.append({"model": model, "usage": use, "ctx": ctx, "after_compaction": compacted,
                    "ts": _str(rec.get("timestamp"))})
        compacted = False
    return out


def _lighter(usage: dict, drop: int) -> dict:
    """The same answer with `drop` fewer context tokens: off the cache reads first, then the
    cache writes, then the uncached input."""
    u = dict(usage)
    for k in ("cache_read_input_tokens", "cache_creation_input_tokens", "input_tokens"):
        take = min(u[k], drop)
        u[k] -= take
        drop -= take
    return u


def simulate(s: SessionSummary, handoff_tokens: int, at: int = costs.BIG_CONTEXT,
             turns: list[dict] | None = None, base: int | None = None) -> dict | None:
    """The estimate for one session with the rule "hand off whenever the context passes `at`",
    or None if its context never reached `at`."""
    turns = turns if turns is not None else answers(Path(s.path), s.session_id)
    if not turns or not any(t["ctx"] >= at for t in turns):
        return None
    base = base or turns[0]["ctx"]               # what a new session starts from, here
    start = base + handoff_tokens
    recorded = (s.ai_summary or {}).get("cost_usd")
    offset = 0                                   # context the simulated session no longer carries
    actual = counter = summaries = writes = 0.0
    handoffs = n = 0
    first_at = None
    carried = False
    reread_weight = 0.0      # $ per token read again at each handoff and then carried along
    for i, t in enumerate(turns):
        if t["after_compaction"]:
            offset = 0                           # Claude Code restarted from a summary by itself
            carried = False
        p = pricing.PRICES.get(pricing._base(t["model"]) or "", {"in": 0})
        if t["ctx"] - offset >= at:              # the rule: hand off here
            offset = t["ctx"] - start
            handoffs += 1
            first_at = first_at if first_at is not None else i
            # the summary: its recorded cost, else an estimate from the size of the context
            summaries += recorded if recorded is not None else t["ctx"] * CHARS_PER_TOKEN / 1000 * SUMMARY_PRICE_PER_KCHAR
            writes += start * p["in"] * 1.25 / 1e6       # the new session writes its start to the cache
            reread_weight += p["in"] * 1.25 / 1e6         # files read again: written to the cache once…
            carried = True
            continue                             # this answer happens in the new session, priced below
        if first_at is None:
            continue                             # before the first handoff nothing changes
        if carried:                              # …and read back with every later answer
            reread_weight += p.get("read", 0) / 1e6
        drop = max(0, min(offset, t["ctx"] - start))
        actual += pricing.cost(t["model"], t["usage"]) or 0.0
        counter += pricing.cost(t["model"], _lighter(t["usage"], drop)) or 0.0
        n += 1
    if not n:
        return None
    model = turns[first_at]["model"]
    saving = actual - counter - summaries - writes
    reread = max(0.0, saving) / reread_weight if reread_weight else 0       # tokens per handoff
    return {"session_id": s.session_id, "title": s.title, "model": model,
            "context_at_handoff": turns[first_at]["ctx"], "new_session_context": start,
            "handoffs": handoffs, "answers_after": n,
            "actual_usd": round(actual, 4), "with_handoff_usd": round(counter + summaries + writes, 4),
            "summary_usd": round(summaries, 4), "summary_estimated": recorded is None,
            "saving_usd": round(saving, 4), "saving_pct": round(saving / actual * 100, 1) if actual else 0.0,
            "rereading_breakeven": int(reread)}


def measured(sessions: list[SessionSummary], links: list[dict]) -> list[dict]:
    """Handoffs that really happened (sessions continued with Quirebook): the parent's
    context when it was handed off, and what the new session's context really was."""
    by = {s.session_id: s for s in sessions}
    out = []
    for l in links:
        if (l.get("kind") or "handoff") != "handoff":
            continue
        parent, child = by.get(l["parent_id"]), by.get(l["child_id"])
        if not parent or not child:
            continue
        first = answers(Path(child.path), child.session_id)
        out.append({"parent": parent.session_id, "child": child.session_id, "title": child.title,
                    "parent_context": parent.context_tokens,
                    "child_first_context": first[0]["ctx"] if first else None,
                    "child_cost_usd": round(child.cost_usd, 4),
                    "summary_usd": (parent.ai_summary or {}).get("cost_usd")})
    return out


def report(sessions: list[SessionSummary], state, at: int = costs.BIG_CONTEXT) -> dict:
    from statistics import median
    from . import handoff
    rows, read = [], {}
    for s in sessions:
        if s.context_tokens < at // 4 and s.tokens_cache_read < at:      # never came near: skip reading it
            continue
        try:
            read[s.session_id] = answers(Path(s.path), s.session_id)
        except OSError:
            continue
    firsts = [t[0]["ctx"] for sid, t in read.items() if t
              and not next(x for x in sessions if x.session_id == sid).forked_from]
    base = int(median(firsts)) if firsts else None
    for s in sessions:
        if s.session_id not in read:
            continue
        try:
            prompt = handoff.build_prompt(s, state) if s.ai_summary else ""
        except Exception:                                    # noqa: BLE001  (an estimate: fall back)
            prompt = ""
        tokens = int(len(prompt) / CHARS_PER_TOKEN) if prompt else costs.HANDOFF_TOKENS
        r = simulate(s, tokens, at, read[s.session_id], base)
        if r:
            r["handoff_tokens"] = tokens
            rows.append(r)
    rows.sort(key=lambda r: -r["saving_usd"])
    actual = sum(r["actual_usd"] for r in rows)
    saving = sum(r["saving_usd"] for r in rows)
    return {"at": at, "new_session_base": base, "sessions": rows, "actual_usd": round(actual, 2), "saving_usd": round(saving, 2),
            "saving_pct": round(saving / actual * 100, 1) if actual else 0.0,
            "losing": sum(1 for r in rows if r["saving_usd"] < 0),
            "measured": measured(sessions, state.all_links())}
