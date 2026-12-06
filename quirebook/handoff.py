"""Context handoff: a new session that picks up where another one left off.

The first message of the new session contains the summary of the originating session
(only the steps not yet ticked off), your note, the files touched and the path of the
original transcript, which the new session can consult if it needs a detail. The
parent → child link is recorded in state.db.
"""
from __future__ import annotations

from .actions import NewSession
from .parser import SessionSummary
from .tasks import State, items


def build_prompt(s: SessionSummary, state: State, extra: str | None = None) -> str:
    sm = s.ai_summary
    if not sm:
        raise ValueError(f"Session {s.session_id[:8]} has no summary: "
                         f"qb summarize {s.session_id[:8]}")
    st = state.get(s.session_id)
    open_items = [i for i in items(s, state.done_keys(s.session_id)) if not i["done"]]
    steps = [i["text"] for i in open_items if i["kind"] == "step"]
    questions = [i["text"] for i in open_items if i["kind"] == "question"]
    day = (s.last_ts or "")[:10]

    out = [f'I am continuing work started in a previous session: "{s.title}" '
           f"({s.session_id}, last activity {day}).", "",
           f"## Goal\n{sm.get('goal', '')}", "",
           f"## What was done\n{sm.get('summary', '')}", "",
           f"## Outcome\n{sm.get('outcome', '')}"]
    if steps:
        out += ["", "## Next steps still to do", *[f"- {x}" for x in steps]]
    if questions:
        out += ["", "## Open questions", *[f"- {x}" for x in questions]]
    if st.get("note"):
        out += ["", f"## My note\n{st['note']}"]
    if s.files_edited:
        more = f" (and {len(s.files_edited) - 25} more)" if len(s.files_edited) > 25 else ""
        out += ["", "## Files modified in the previous session",
                *[f"- {f}" for f in s.files_edited[:25]]] + ([more] if more else [])
    out += ["", "## If you need details",
            f"The full transcript of the previous session is in `{s.path}` "
            "(JSONL, one message per line): search it with grep instead of reading it all."]
    if sm.get("stale"):
        out += ["", "Warning: the summary may not include the last messages "
                    "of the previous session."]
    if extra:
        out += ["", f"## Instructions\n{extra.strip()}"]
    out += ["", "Before starting, check the current state of the files mentioned (they may have "
                "changed), then briefly tell me where you suggest we pick up."]
    return "\n".join(out)


def prepare(s: SessionSummary, state: State, name: str | None = None, cwd: str | None = None,
            extra: str | None = None, model: str | None = None) -> NewSession:
    base = (s.ai_summary or {}).get("title") or s.title
    return NewSession(cwd=cwd or s.cwd or ".", name=name or f"{base} – follow-up",
                      prompt=build_prompt(s, state, extra), model=model)