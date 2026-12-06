"""What Claude Code's /status, /usage and /stats show, read from its local files.

  ~/.claude.json            cachedUsageUtilization: plan limits (5-hour session, week),
                            as last fetched by Claude Code; oauthAccount: the plan type
  ~/.claude/stats-cache.json  daily activity, tokens per model, longest session (what /stats uses)
  ~/.claude/settings.json   user settings

These are Claude Code's internal caches, not a documented format: everything is read
defensively and a missing or changed field just leaves that part empty. Nothing is written.
Never exposed: email, names, account ids, and settings values that may hold secrets.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .paths import claude_dir

LIMIT_LABELS = {"five_hour": "Current session (5 hours)", "seven_day": "Current week (all models)",
                "seven_day_opus": "Current week (Opus)", "seven_day_sonnet": "Current week (Sonnet)"}
PLAN_LABELS = {"claude_pro": "Claude Pro", "claude_max": "Claude Max", "claude_team": "Claude Team",
               "claude_enterprise": "Claude Enterprise"}
SECRET_KEYS = re.compile(r"env|key|token|secret|helper|password|auth|credential", re.I)


def _read(p: Path) -> dict:
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _app_config() -> dict:
    # ~/.claude.json sits next to ~/.claude (in a copy used for tests: inside it)
    base = claude_dir()
    for p in (base.parent / ".claude.json", base / ".claude.json"):
        if p.exists():
            return _read(p)
    return {}


def plan_usage(cfg: dict | None = None) -> dict:
    cfg = _app_config() if cfg is None else cfg
    cache = cfg.get("cachedUsageUtilization") or {}
    util = cache.get("utilization") or {}
    limits = []
    for key, label in LIMIT_LABELS.items():
        v = util.get(key)
        if isinstance(v, dict) and isinstance(v.get("utilization"), (int, float)):
            limits.append({"key": key, "label": label,
                           "used_pct": v.get("utilization_precise", v["utilization"]),
                           "resets_at": v.get("resets_at")})
    fetched = cache.get("fetchedAtMs")
    acct = cfg.get("oauthAccount") or {}
    org = acct.get("organizationType")
    return {
        "limits": limits,
        "as_of": datetime.fromtimestamp(fetched / 1000, timezone.utc).isoformat(timespec="seconds")
                 if isinstance(fetched, (int, float)) else None,
        "plan": PLAN_LABELS.get(org, org.replace("_", " ").title() if isinstance(org, str) else None),
        "extra_usage": acct.get("hasExtraUsageEnabled"),
    }


def _streaks(days: list[date], today: date) -> tuple[int, int]:
    longest = run = 0
    prev = None
    for d in days:
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        longest, prev = max(longest, run), d
    current = 0
    if days and today - days[-1] <= timedelta(days=1):
        current, d = 1, days[-1]
        s = set(days)
        while d - timedelta(days=1) in s:
            current, d = current + 1, d - timedelta(days=1)
    return longest, current


def activity(stats: dict | None = None, today: date | None = None) -> dict:
    s = _read(claude_dir() / "stats-cache.json") if stats is None else stats
    today = today or date.today()
    daily = []
    for x in s.get("dailyActivity") or []:
        try:
            daily.append({"date": x["date"], "messages": int(x.get("messageCount") or 0),
                          "sessions": int(x.get("sessionCount") or 0), "tools": int(x.get("toolCallCount") or 0)})
        except (KeyError, TypeError, ValueError):
            continue
    daily.sort(key=lambda x: x["date"])
    days = []
    for x in daily:
        try:
            days.append(date.fromisoformat(x["date"]))
        except ValueError:
            pass
    longest, current = _streaks(days, today)
    tok = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    per_model = {}
    for m, u in (s.get("modelUsage") or {}).items():
        if not isinstance(u, dict):
            continue
        parts = {"input": u.get("inputTokens"), "output": u.get("outputTokens"),
                 "cache_read": u.get("cacheReadInputTokens"), "cache_write": u.get("cacheCreationInputTokens")}
        parts = {k: int(v) if isinstance(v, (int, float)) else 0 for k, v in parts.items()}
        for k, v in parts.items():
            tok[k] += v
        per_model[m] = sum(parts.values())
    first = s.get("firstSessionDate")
    try:
        span = (today - date.fromisoformat(first[:10])).days + 1
    except (TypeError, ValueError):
        span = None
    ls = s.get("longestSession") or {}
    busiest = max(daily, key=lambda x: x["messages"], default=None)
    return {
        "daily": daily,
        "computed_on": s.get("lastComputedDate"),
        "sessions": s.get("totalSessions"),
        "messages": s.get("totalMessages"),
        "first_day": first[:10] if isinstance(first, str) else None,
        "active_days": len(days), "span_days": span,
        "longest_streak": longest, "current_streak": current,
        "busiest_day": busiest and busiest["date"],
        "tokens": tok, "total_tokens": sum(tok.values()),
        "models": dict(sorted(per_model.items(), key=lambda kv: -kv[1])),
        "favorite_model": max(per_model, key=per_model.get) if per_model else None,
        "longest_session": {"session_id": ls.get("sessionId"), "duration_ms": ls.get("duration"),
                            "messages": ls.get("messageCount"), "started": ls.get("timestamp")} if ls else None,
        "hours": {int(h): n for h, n in (s.get("hourCounts") or {}).items() if str(h).isdigit()},
    }


def _version() -> str | None:
    best = (0, None)
    for f in (claude_dir() / "sessions").glob("*.json"):
        d = _read(f)
        if d.get("version") and f.stat().st_mtime > best[0]:
            best = (f.stat().st_mtime, d["version"])
    return best[1]


def environment(cfg: dict | None = None) -> dict:
    cfg = _app_config() if cfg is None else cfg
    settings = _read(claude_dir() / "settings.json")
    shown = {}
    for k, v in settings.items():
        if SECRET_KEYS.search(k):
            shown[k] = "(hidden)"
        elif isinstance(v, (dict, list)):
            shown[k] = f"{len(v)} {'entries' if isinstance(v, dict) else 'items'}"
        else:
            shown[k] = v
    return {"version": _version(), "install": cfg.get("installMethod"),
            "model": settings.get("model"), "settings": shown,
            "settings_file": str(claude_dir() / "settings.json")}


def overview() -> dict:
    cfg = _app_config()
    return {"plan": plan_usage(cfg), "activity": activity(), "environment": environment(cfg)}
