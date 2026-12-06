"""Session tree: how sessions descend from one another.

Edges come from three sources:
  fork        Claude Code's derived-from record (claude --resume X --fork-session)
  subprocess  a session launched by another session (derived-from, via "subprocess")
  handoff     links created by Quirebook (a new session that continues an older one)
Subagents are not separate sessions: they live in <project>/<id>/subagents/ and are
counted on their parent session.
"""
from __future__ import annotations

from pathlib import Path

from .parser import SessionSummary

KIND_ORDER = {"fork": 0, "handoff": 1, "subprocess": 2}


def subagents(s: SessionSummary) -> list[dict]:
    d = Path(s.path).with_suffix("") / "subagents"
    out = []
    if d.is_dir():
        for f in sorted(d.glob("*.jsonl")):
            try:
                st = f.stat()
            except OSError:
                continue
            out.append({"name": f.stem, "size": st.st_size, "mtime": st.st_mtime})
    return out


def edges(sessions: list[SessionSummary], links: list[dict]) -> list[dict]:
    """[{child, parent, kind}] between sessions that exist; one parent per child (strongest wins)."""
    ids = {s.session_id for s in sessions}
    found: dict[str, dict] = {}

    def add(child, parent, kind):
        if child == parent or child not in ids or parent not in ids:
            return
        old = found.get(child)
        if old is None or KIND_ORDER[kind] < KIND_ORDER[old["kind"]]:
            found[child] = {"child": child, "parent": parent, "kind": kind}

    for s in sessions:
        if s.forked_from:
            add(s.session_id, s.forked_from[-1], "fork")
        if s.started_by:
            add(s.session_id, s.started_by, "subprocess")
    for l in links:
        add(l["child_id"], l["parent_id"], l.get("kind") or "handoff")
    # break any cycle (defensive: data written by different tools)
    for child in list(found):
        seen, cur = set(), child
        while cur in found:
            if cur in seen:
                del found[child]
                break
            seen.add(cur)
            cur = found[cur]["parent"]
    return list(found.values())


def build(sessions: list[SessionSummary], links: list[dict], only_families: bool = True) -> list[dict]:
    """Forest of nodes {session_id, title, kind, children, ...}, newest roots first.

    only_families: keep only trees with at least one edge or one subagent."""
    by_id = {s.session_id: s for s in sessions}
    es = edges(sessions, links)
    children: dict[str, list[dict]] = {}
    for e in es:
        children.setdefault(e["parent"], []).append(e)
    has_parent = {e["child"]: e["kind"] for e in es}

    def node(sid: str, kind: str | None) -> dict:
        s = by_id[sid]
        subs = subagents(s)
        kids = sorted(children.get(sid, []), key=lambda e: by_id[e["child"]].first_ts or "")
        return {"session_id": sid, "title": s.title, "kind": kind, "project": s.project, "cwd": s.cwd,
                "first_ts": s.first_ts, "last_ts": s.last_ts, "n_prompts": s.n_prompts,
                "cost_usd": s.cost_usd, "subagents": subs,
                "children": [node(e["child"], e["kind"]) for e in kids]}

    def size(n: dict) -> int:
        return 1 + sum(size(c) for c in n["children"])

    roots = [node(s.session_id, None) for s in sessions if s.session_id not in has_parent]
    if only_families:
        roots = [r for r in roots if r["children"] or r["subagents"]]
    roots.sort(key=lambda n: max_ts(n), reverse=True)
    for r in roots:
        r["size"] = size(r)
    return roots


def max_ts(n: dict) -> str:
    return max([n["last_ts"] or ""] + [max_ts(c) for c in n["children"]])


def lineage(session_id: str, sessions: list[SessionSummary], links: list[dict]) -> dict:
    """Ancestors (oldest first) and the subtree of one session."""
    by_id = {s.session_id: s for s in sessions}
    parent = {e["child"]: e for e in edges(sessions, links)}
    chain, cur = [], session_id
    while cur in parent:
        e = parent[cur]
        chain.insert(0, {"session_id": e["parent"], "title": by_id[e["parent"]].title, "kind": e["kind"]})
        cur = e["parent"]
    root = cur
    forest = {n["session_id"]: n for n in build(sessions, links, only_families=False)}
    return {"ancestors": chain, "tree": forest.get(root)}
