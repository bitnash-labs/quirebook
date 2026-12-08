"""The team board: cards of a shared project, synced with the team (T3).

A card of a shared project can be a team card. It is written to board/<card-id>.json next to
the session cards (the git branch "quirebook", or .quirebook/board/ with folder storage) and
everyone in the team sees it on their own board, in the lane of the person who took it.

  title, notes, column, position, assignee, author, who changed it last and when,
  the sessions that worked on it (only those that are themselves shared)

Never: conversations, costs, paths. Notes go through the same secret scrubbing as the cards.

Merging: each card is one file, and the most recent change wins (updated_at, in
milliseconds). Deleting a team card leaves a marker ({"deleted": true}) so that the deletion
reaches everybody. Whether cards are shared follows the project's rule: off = nothing,
review = only the cards you put on the team board, auto = every card of the project.

Work in progress: each person has at most `wip_limit` cards in progress in the project
(team rule, 0 = no limit). Going over it is asked, never blocked.
"""
from __future__ import annotations

import json
import uuid

from . import board, knowledge, safe
from .tasks import State

FILE_VERSION = 1


def shareable(root: str | None) -> bool:
    """Cards of this project may go to the team."""
    return bool(root) and knowledge.project_meta(root) is not None and knowledge.effective_policy(root) != "off"


def default_team(root: str | None) -> bool:
    """A new card of the project is a team card by default only with the "auto" rule."""
    return bool(root) and shareable(root) and knowledge.effective_policy(root) == "auto"


def me(root: str | None) -> dict:
    return knowledge.person(str(root) if root else None)


def _shared_sessions(state: State, root: str, ids: list[str]) -> list[str]:
    """Only sessions whose own card may be seen by the team."""
    policy = knowledge.effective_policy(root)
    private, published = state.private_ids(), state.published_ids()
    return [x for x in ids if x not in private and (policy == "auto" or x in published)]


def to_file(state: State, it: dict, links: list[str]) -> dict:
    if it.get("deleted_at"):
        return {"v": FILE_VERSION, "id": it["id"], "deleted": True, "updated_at": it["updated_at"],
                "updated_by": _who(it, "updated_by")}
    sessions = list(dict.fromkeys(_shared_sessions(state, it["root"], links) + board.team_sessions(it)))
    return safe.scrub({
        "v": FILE_VERSION, "id": it["id"], "title": it["title"], "notes": it["notes"],
        "col": it["col"], "position": it["position"],
        "assignee": _who(it, "assignee"), "author": _who(it, "author"),
        "updated_by": _who(it, "updated_by"),
        "sessions": sessions[:50], "source_session": it["source_session"],
        "created_at": it["created_at"], "updated_at": it["updated_at"], "done_at": it["done_at"],
    })


def _who(it: dict, k: str) -> dict | None:
    return {"id": it[k + "_id"], "name": it[k + "_name"]} if it.get(k + "_id") else None


def _rows(state: State, root: str) -> dict[str, dict]:
    """This project's team cards, deleted ones included."""
    with state._lock:
        return {r["id"]: dict(r) for r in state.db.execute(
            "SELECT * FROM work_items WHERE team = 1 AND root = ?", (root,))}


def _apply(state: State, root: str, c: dict, exists: bool) -> None:
    """Takes the team's version of a card."""
    a, au, ub = c.get("assignee") or {}, c.get("author") or {}, c.get("updated_by") or {}
    vals = {"title": c.get("title") or "(untitled)", "notes": c.get("notes"), "col": c["col"],
            "position": c.get("position") or 0, "root": root, "team": 1,
            "assignee_id": a.get("id"), "assignee_name": a.get("name"),
            "author_id": au.get("id"), "author_name": au.get("name"),
            "updated_by_id": ub.get("id"), "updated_by_name": ub.get("name"),
            "team_sessions": json.dumps(c.get("sessions") or []),
            "source_session": c.get("source_session"),
            "created_at": c.get("created_at") or c["updated_at"], "updated_at": c["updated_at"],
            "done_at": c.get("done_at"), "deleted_at": c["updated_at"] if c.get("deleted") else None}
    with state._lock:
        if exists:
            if c.get("deleted"):
                state.db.execute("UPDATE work_items SET deleted_at = ?, updated_at = ?, updated_by_id = ?, "
                                 "updated_by_name = ? WHERE id = ?",
                                 (c["updated_at"], c["updated_at"], ub.get("id"), ub.get("name"), c["id"]))
            else:
                vals.pop("source_session")              # keep the local step it came from, if any
                state.db.execute(f"UPDATE work_items SET {', '.join(k + ' = ?' for k in vals)} WHERE id = ?",
                                 (*vals.values(), c["id"]))
        elif not c.get("deleted"):
            vals["id"] = c["id"]
            state.db.execute(f"INSERT INTO work_items ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                             tuple(vals.values()))
        state.db.commit()


def sync(state: State, root: str, existing: dict[str, bytes]) -> dict:
    """Merges the team's cards (existing: the files as they are on the branch/folder) into the
    local board and returns the files of the cards changed here since: {path: bytes}."""
    out = {"files": {}, "received": 0, "sent": 0}
    if not shareable(root):
        return out
    board.ready(state)
    theirs = {}
    for path, raw in existing.items():
        if path.startswith("board/"):
            c = safe.board_card(knowledge._load(raw))
            if c and path == f"board/{c['id']}.json":
                theirs[c["id"]] = c
    mine = _rows(state, root)
    with state._lock:
        elsewhere = {r[0] for r in state.db.execute(
            "SELECT id FROM work_items WHERE team = 0 OR root IS NOT ?", (root,))}
    for cid, c in theirs.items():
        local = mine.get(cid)
        if cid in elsewhere and not local:
            continue                                    # same id used by a personal card: ignore
        if local is None or (c["updated_at"] or "") > (local["updated_at"] or ""):
            _apply(state, root, c, exists=local is not None)
            out["received"] += 1
    links = board.links(state)
    for cid, it in _rows(state, root).items():
        c = theirs.get(cid)
        if c is None or (it["updated_at"] or "") > (c["updated_at"] or ""):
            if c is None and it["deleted_at"]:
                continue                                # never shared: nothing to tell
            out["files"][f"board/{cid}.json"] = knowledge._dump(to_file(state, it, links.get(cid, [])))
            out["sent"] += 1
    return out


# --- actions --------------------------------------------------------------------------------

def set_team(state: State, item_id: str, on: bool) -> dict:
    """Puts a card on the team board of its project, or takes it off (deleted for the others)."""
    it = board.get(state, item_id)
    if on == bool(it["team"]):
        return it
    who = me(it["root"])
    if on:
        if not it["root"]:
            raise ValueError("Choose the card's project first: team cards belong to a project")
        if not shareable(it["root"]):
            raise ValueError("Sharing is off for this project (team rules)")
        return board.touch(state, it["id"], who, team=1, author_id=it["author_id"] or who["id"],
                           author_name=it["author_name"] or who["name"])
    # off the team board: the others get a deletion marker, you keep the card as a personal one
    with state._lock:
        row = dict(state.db.execute("SELECT * FROM work_items WHERE id = ?", (it["id"],)).fetchone())
        new_id = uuid.uuid4().hex[:10]
        row.update(id=new_id, team=0, deleted_at=None, assignee_id=None, assignee_name=None,
                   team_sessions=None, updated_at=board._now())
        state.db.execute(f"INSERT INTO work_items ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                         tuple(row.values()))
        state.db.execute("UPDATE work_links SET item_id = ? WHERE item_id = ?", (new_id, it["id"]))
        state.db.commit()
    board.remove(state, it["id"], by=who)
    return board.get(state, new_id)


def assign(state: State, item_id: str, person: dict | None, force: bool = False) -> dict:
    """person=None: nobody. Taking a card someone else has needs force (they are asked first)."""
    it = board.get(state, item_id)
    if not it["team"]:
        raise ValueError("Only team cards have an assignee: put it on the team board first")
    who = me(it["root"])
    if person and it["assignee_id"] and it["assignee_id"] not in (person["id"],) and not force:
        raise Taken(it["assignee_name"] or "someone else")
    return board.touch(state, it["id"], who, assignee_id=(person or {}).get("id"),
                       assignee_name=(person or {}).get("name"))


class Taken(ValueError):
    def __init__(self, name: str):
        super().__init__(f"{name} has already taken this card")
        self.name = name


def wip(state: State, root: str | None, person_id: str) -> dict:
    """In progress cards of a person in a project, and the team's limit (0 = none)."""
    limit = knowledge.team_settings(root)["wip_limit"] if root and knowledge.project_meta(root) else 0
    n = sum(1 for it in board.all_items(state)
            if it["team"] and it["root"] == root and it["col"] == "doing" and it["assignee_id"] == person_id)
    return {"count": n, "limit": limit}


def wip_warning(state: State, item_id: str, col: str | None = None, person: dict | None = None) -> str | None:
    """Would the card going to `col` / to `person` take someone over the limit?"""
    it = board.get(state, item_id)
    if not it["team"]:
        return None
    col = col or it["col"]
    owner = person or ({"id": it["assignee_id"], "name": it["assignee_name"]} if it["assignee_id"] else None)
    if col != "doing" or not owner:
        return None
    if it["col"] == "doing" and it["assignee_id"] == owner["id"]:
        return None                                     # already counted
    w = wip(state, it["root"], owner["id"])
    if w["limit"] and w["count"] >= w["limit"]:
        you = owner["id"] == me(it["root"])["id"]
        return (f"{'You already have' if you else (owner.get('name') or 'They') + ' already has'} "
                f"{w['count']} cards in progress in this project (team limit: {w['limit']}). "
                "Finish or park one first?")
    return None


# --- the view -------------------------------------------------------------------------------

def decorate(v: dict, state: State) -> dict:
    """Adds who you are, the people, the limits and the team's sessions to board.view()."""
    roots = {c["root"] for col in v["columns"] for c in col["cards"] if c["root"]}
    roots |= set(v.get("projects") or [])
    mine_ids, people, limits, shared_titles = set(), {}, {}, {}
    team_roots = {}
    for root in roots:
        ok = shareable(root)
        team_roots[root] = {"shareable": ok, "default_team": ok and knowledge.effective_policy(root) == "auto"}
        if knowledge.project_meta(root) is not None:
            p = me(root)
            mine_ids.add(p["id"])
            limits[root] = knowledge.team_settings(root)["wip_limit"]
            try:
                for c in knowledge.cards(root):
                    shared_titles[c["session_id"]] = {"title": c.get("title"), "author": c.get("author")}
            except OSError:
                pass
    me_global = me(None)
    mine_ids.add(me_global["id"])
    names = [me(r)["name"] for r in roots if knowledge.project_meta(r) is not None]
    machine_name = knowledge.machine()["name"]
    if me_global["name"] == machine_name and any(n != machine_name for n in names):
        me_global = {**me_global, "name": next(n for n in names if n != machine_name)}
    for col in v["columns"]:
        for c in col["cards"]:
            for k in ("assignee", "author", "updated_by"):
                if c.get(k) and c[k]["id"] not in mine_ids:
                    people.setdefault(c[k]["id"], c[k]["name"])
            c["mine"] = not c["team"] or bool(c["assignee"] and c["assignee"]["id"] in mine_ids)
            c["taken_by_other"] = bool(c["team"] and c["assignee"] and c["assignee"]["id"] not in mine_ids)
            c["team_sessions"] = [{"session_id": x, **shared_titles.get(x, {"title": None, "author": None})}
                                  for x in c.get("team_sessions") or []]
            if c["team"] and c["updated_by"] and c["updated_by"]["id"] not in mine_ids:
                c["changed_by_other"] = c["updated_by"]["name"]
    v["me"] = {"ids": sorted(mine_ids), "name": me_global["name"]}
    v["people"] = [{"id": k, "name": n} for k, n in sorted(people.items(), key=lambda x: (x[1] or "").lower())]
    v["team_limits"] = limits
    v["team_projects"] = team_roots
    return v
