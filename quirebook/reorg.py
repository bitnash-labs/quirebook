"""Reorganising: suggestions to tidy up sessions and projects.

Each suggestion has a kind, the sessions involved, a reason and the action that fixes it
(Quirebook never applies them by itself: deletion still goes through the trash and its warnings).

  empty        sessions with no prompts (opened and closed)            → trash
  duplicate    same first prompt in the same project, tiny sessions    → trash the older ones
  stalled      "in progress"/"blocked" but untouched for a month       → close it or hand it off
  misplaced    started in the home folder but working inside a project → assign to that project
  orphan       the project folder no longer exists                     → archive
  unsummarized long sessions without a summary                         → summarize
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .parser import SessionSummary

STALLED_DAYS = 30
EMPTY_AGE_HOURS = 2           # an empty session younger than this may be about to start
LONG_SESSION = 8              # prompts


def _dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _age_days(s: SessionSummary, now: datetime) -> float:
    t = _dt(s.last_ts)
    if t is None:
        t = datetime.fromtimestamp(s.mtime, timezone.utc) if s.mtime else now
    return (now - t).total_seconds() / 86400


def _norm(text: str | None) -> str:
    return " ".join((text or "").lower().split())[:200]


def _owner_root(files: list[str], roots: list[str]) -> str | None:
    """The project that contains most of the edited files (at least 60%)."""
    if not files:
        return None
    hits = Counter()
    for f in files:
        best = max((r for r in roots if f.startswith(r.rstrip("/") + "/")), key=len, default=None)
        if best:
            hits[best] += 1
    if not hits:
        return None
    root, n = hits.most_common(1)[0]
    return root if n / len(files) >= 0.6 else None


def suggestions(sessions: list[SessionSummary], groups: dict[str, list[SessionSummary]],
                statuses: dict[str, str | None], live: set[str],
                assigned: dict[str, str] | None = None) -> list[dict]:
    now = datetime.now(timezone.utc)
    home = str(Path.home())
    out: list[dict] = []
    assigned = assigned or {}
    root_of = {s.session_id: root for root, ss in groups.items() for s in ss}

    def add(kind, ss, reason, action, **extra):
        out.append({"kind": kind, "sessions": [{"session_id": s.session_id, "title": s.title,
                                                "last_ts": s.last_ts, "n_prompts": s.n_prompts}
                                               for s in ss],
                    "reason": reason, "action": action, **extra})

    usable = [s for s in sessions if s.session_id not in live and s.archive_state != "archive_only"]

    empty = [s for s in usable if s.n_prompts == 0 and _age_days(s, now) * 24 > EMPTY_AGE_HOURS]
    if empty:
        add("empty", empty, (f"{len(empty)} sessions were" if len(empty) > 1 else "1 session was")
            + " opened and closed without any prompt.", "trash")

    by_key = defaultdict(list)
    for s in usable:
        if 0 < s.n_prompts <= 2 and s.first_prompt:
            by_key[(root_of.get(s.session_id), _norm(s.first_prompt))].append(s)
    for (_, text), ss in by_key.items():
        if len(ss) > 1:
            ss.sort(key=lambda s: s.last_ts or "")
            add("duplicate", ss[:-1], f"Same first prompt as a newer session: “{ss[-1].first_prompt[:80]}”.",
                "trash", keep=ss[-1].session_id)

    for s in usable:
        st = statuses.get(s.session_id)
        age = _age_days(s, now)
        if st in ("in_progress", "blocked") and age > STALLED_DAYS:
            add("stalled", [s], f"Marked “{st.replace('_', ' ')}” but untouched for {int(age)} days.",
                "close_or_handoff")

    roots = [r for r in groups if r != home and Path(r).is_dir()]
    for s in usable:
        if s.session_id in assigned or (s.cwd or "") != home:
            continue
        target = _owner_root(s.files_edited, roots)
        if target:
            add("misplaced", [s], f"Started in the home folder, but it edited files of {Path(target).name}.",
                "assign", target=target)

    for root, ss in groups.items():
        alive = [s for s in ss if s.session_id not in live]
        if alive and root.startswith("/") and not Path(root).exists():
            not_archived = [s for s in alive if not s.archive_state]
            if not_archived:
                add("orphan", not_archived, f"The folder {root} no longer exists.", "archive", root=root)

    long = sorted((s for s in usable if s.n_prompts >= LONG_SESSION and not s.ai_summary),
                  key=lambda s: s.n_prompts, reverse=True)
    if long:
        add("unsummarized", long, f"{len(long)} long session{'s have' if len(long) > 1 else ' has'} no summary yet: without one they "
            "don't show up among the pending tasks and can't be handed off or shared.", "summarize")

    order = {"empty": 0, "duplicate": 1, "stalled": 2, "misplaced": 3, "orphan": 4, "unsummarized": 5}
    out.sort(key=lambda x: order[x["kind"]])
    return out
