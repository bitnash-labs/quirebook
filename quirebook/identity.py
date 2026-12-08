"""Project identity: who a project is, independently of where its folder is.

By default a project is its folder (the root of the main git repository), and its name is
the folder's name: nothing to configure. A project initialised with Quirebook also has
.quirebook/project.json, with a stable id and a display name, and travels with git. That id
is its real identity on this machine too:

- the display name is the one in project.json ("Quirebook" instead of "claudebooksession"),
  and it can be changed (qb project NAME --rename …, or from the project page);
- if the folder is moved or renamed, the project is recognised by its id in the new place:
  the sessions started in the old folder join it, and the board cards, the sessions moved by
  hand and the personal sharing settings are carried over to the new path.

A folder counts as moved only when the old one no longer exists and the id is found in
exactly one existing folder: two copies of the same project are left alone.

Locally the stored key stays the folder (paths are what Claude Code records); this module
keeps those keys pointing at the project's current place.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .tasks import State

MAX_NAME = 80


def meta(root: str | Path) -> dict | None:
    from .knowledge import project_meta
    return project_meta(root) if root and Path(root).is_dir() else None


def display_name(root: str | None) -> str | None:
    """The project's name: the one in project.json, otherwise the folder's."""
    if not root:
        return None
    name = ((meta(root) or {}).get("name") or "").strip()
    return name or Path(root).name or root


def rename(root: str, name: str) -> str:
    """Changes the display name in .quirebook/project.json (shared with the team through git)."""
    from .knowledge import _write_meta
    name = " ".join((name or "").split())
    if not name:
        raise ValueError("The name cannot be empty")
    if len(name) > MAX_NAME:
        raise ValueError(f"The name is too long (at most {MAX_NAME} characters)")
    m = meta(root)
    if m is None:
        raise LookupError("Only an initialised project has a name of its own: run qb init in its folder first "
                          "(it adds .quirebook/project.json and touches nothing else that exists)")
    m["name"] = name
    _write_meta(root, m)
    return name


def alias(root: str, moves: dict[str, str]) -> str:
    """The current root of `root`, following a moved project (subfolders included)."""
    for old, new in moves.items():
        if root == old:
            return new
        if root.startswith(old.rstrip("/") + "/"):
            return new + root[len(old.rstrip("/")):]
    return root


def resolve(state: State, roots) -> dict[str, str]:
    """Learns the ids of the initialised projects among `roots` and finds the moved ones.
    Returns {old root: current root}; the first time a move is seen, the local data that
    named the old folder is carried over to the new one."""
    rows = state.registered_projects()
    known = {(r["root"], r["project_id"]) for r in rows}
    where: dict[str, set[str]] = defaultdict(set)
    for root in set(roots) | {r["root"] for r in rows}:
        m = meta(root)
        pid = (m or {}).get("id")
        if not pid:
            continue
        where[pid].add(root)
        if (root, pid) not in known:              # a project cloned or moved here: remember it
            state.register_project(root, pid, (m.get("name") or "").strip() or Path(root).name)
    moves: dict[str, str] = {}
    for r in rows:
        old, pid = r["root"], r["project_id"]
        if not pid or Path(old).is_dir() or len(where.get(pid, ())) != 1:
            continue
        new = next(iter(where[pid]))
        if new == old:
            continue
        moves[old] = new
        if r.get("moved_to") != new:
            carry_over(state, old, new)
            state.set_moved(old, new)
    return moves


def carry_over(state: State, old: str, new: str) -> None:
    """Points what this machine stored under the old folder at the new one."""
    from . import board
    board.init(state)
    with state._lock:
        for table in ("work_items", "assigned_project"):
            state.db.execute(f"UPDATE {table} SET root = ? || substr(root, ?) WHERE root = ? OR root LIKE ?",
                             (new, len(old) + 1, old, old.rstrip("/") + "/%"))
        state.db.commit()
    from .archive import _settings_path, settings
    s, changed = settings(), False
    for key in ("share_personal", "share_push_ok"):
        d = s.get(key)
        if isinstance(d, dict) and old in d:
            d.setdefault(new, d.pop(old))
            changed = True
    if changed:
        _settings_path().write_text(json.dumps(s, indent=2))
