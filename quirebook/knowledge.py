"""Shared project knowledge: what is shared is knowledge, never transcripts.

  .quirebook/project.json      in the code: stable project id and the team rules
  sessions/<session-id>.json   one "card" per session: title, author, machine, status, goal,
                               summary, outcome, open steps, topics, files touched (relative
                               to the project), cost and tokens if the team allows it
  machines/<machine-id>.json   the machines that use the project: name, folder name (not its
                               path, which holds the system user name), last seen
  board/<card-id>.json         a card of the team board (teamboard.py)

Cards and machine files live on the separate git branch "quirebook" (gitsync.py): never on
the code branch, synced (fetch + push) by Quirebook itself. Projects that are not git
repositories, or whose team chose "folder", keep them in .quirebook/sessions and
.quirebook/machines in the working tree, committed by hand. Both places are always read.

A card never contains: prompts, answers, personal notes, absolute paths outside the
project. Sessions marked private (qb private <id>) are not shared, and their card is removed.
On another machine the cards of the other machines show up in the project, and any of them
can be continued there with a handoff.
"""
from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import threading
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from . import __version__ as QUIREBOOK_VERSION
from . import safe
from .parser import SessionSummary
from .paths import data_dir

CARD_VERSION = 1
SUMMARY_KEYS = ("goal", "summary", "outcome", "topics")


# --- this machine -----------------------------------------------------------------------

def _machine_file() -> Path:
    return data_dir() / "machine.json"


def machine() -> dict:
    """{id, name}: a stable id for this machine, created the first time."""
    p = _machine_file()
    try:
        m = json.loads(p.read_text())
        if m.get("id"):
            return m
    except (OSError, ValueError):
        pass
    m = {"id": str(uuid.uuid4()), "name": socket.gethostname()}
    p.write_text(json.dumps(m, indent=2) + "\n")
    return m


def rename_machine(name: str) -> dict:
    name = name.strip()
    if not name:
        raise ValueError("The machine name cannot be empty")
    m = machine()
    m["name"] = name
    _machine_file().write_text(json.dumps(m, indent=2) + "\n")
    return m


@lru_cache(maxsize=64)
def git_author(root: str) -> str | None:
    """git user.name configured for the project (never the e-mail)."""
    try:
        out = subprocess.run(["git", "-C", root, "config", "user.name"], capture_output=True,
                             text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None


@lru_cache(maxsize=64)
def person(root: str | None = None) -> dict:
    """{id, name}: who you are for the team, the same on all your machines.

    The name is git's user.name; the id is derived from git's user.email (a hash: the
    address itself is never written), else from this machine's id.
    """
    def cfg(key):
        try:
            r = subprocess.run(["git", "-C", root or str(Path.home()), "config", key],
                               capture_output=True, text=True, timeout=5)
            return r.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return ""
    email, name = cfg("user.email").lower(), cfg("user.name")
    pid = ("p-" + hashlib.sha256(email.encode()).hexdigest()[:16]) if email \
        else "m-" + machine()["id"].replace("-", "")[:16]
    return {"id": pid, "name": name or machine()["name"]}


# --- project settings ---------------------------------------------------------------------

def _project_json(root: str | Path) -> Path:
    return Path(root) / ".quirebook" / "project.json"


def project_meta(root: str | Path) -> dict | None:
    try:
        return json.loads(_project_json(root).read_text())
    except (OSError, ValueError):
        return None


# Team rules, versioned with the project in .quirebook/project.json under "team": the team
# decides them and can change them at any time. Each person can be stricter for themselves
# (personal setting, never shared), never looser.
#   share_policy       off: nothing is shared · review: only the sessions you publish, after
#                      seeing the card · auto: every session (as before policies existed)
#   show_costs         cost and tokens on the cards and per person
#   allow_transcripts  whole conversations may be shared on explicit request (not available yet)
#   storage            branch: cards on the git branch "quirebook", synced automatically ·
#                      folder: .quirebook/ in the working tree, committed by hand
#   wip_limit          team board: cards "in progress" per person (0 = no limit). A warning
#                      asks before going over it, nothing is blocked
POLICIES = ("off", "review", "auto")
TEAM_DEFAULTS = {"share_policy": "review", "show_costs": False, "allow_transcripts": False,
                 "storage": "branch", "wip_limit": 3}
MAX_WIP = 50
STORAGES = ("branch", "folder")       # git branch "quirebook" (synced by Quirebook) | .quirebook/ in the code


def _write_meta(root: str | Path, meta: dict) -> None:
    _project_json(root).write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")


def _require_meta(root: str | Path) -> dict:
    meta = project_meta(root)
    if meta is None:
        raise ValueError(f"{root} is not initialised: run `qb init {root}` first "
                         "(it gives the project a stable id)")
    return meta


def team_settings(root: str | Path) -> dict:
    meta = project_meta(root) or {}
    team = meta.get("team") if isinstance(meta.get("team"), dict) else {}
    out = dict(TEAM_DEFAULTS)
    if "share_policy" not in team:
        # before policies existed: "share": true meant every session, absent meant nothing yet
        out["share_policy"] = "auto" if meta.get("share") else ("review" if "share" not in meta else "off")
    for k, v in team.items():
        if k == "share_policy" and v in POLICIES or k == "storage" and v in STORAGES \
                or k in ("show_costs", "allow_transcripts") and isinstance(v, bool) \
                or k == "wip_limit" and type(v) is int and 0 <= v <= MAX_WIP:
            out[k] = v
    if out["storage"] == "branch" and not _is_repo(str(root)):
        out["storage"] = "folder"             # not a git repository: only the folder is possible
    return out


@lru_cache(maxsize=128)
def _is_repo(root: str) -> bool:
    from . import gitsync
    return gitsync.is_repo(root)


def set_team_settings(root: str | Path, **changes) -> dict:
    meta = _require_meta(root)
    team = dict(team_settings(root))
    for k, v in changes.items():
        if v is None:
            continue
        if k == "share_policy":
            if v not in POLICIES:
                raise ValueError(f"share_policy must be one of {', '.join(POLICIES)}")
        elif k == "storage":
            if v not in STORAGES:
                raise ValueError(f"storage must be one of {', '.join(STORAGES)}")
            if v == "branch" and not _is_repo(str(root)):
                raise ValueError("The project is not a git repository: cards can only be kept in .quirebook/")
        elif k in ("show_costs", "allow_transcripts"):
            v = bool(v)
        elif k == "wip_limit":
            if type(v) is not int or not 0 <= v <= MAX_WIP:
                raise ValueError(f"wip_limit must be a number from 0 (no limit) to {MAX_WIP}")
        else:
            raise ValueError(f"Unknown team setting '{k}'")
        team[k] = v
    meta["team"] = team
    meta.pop("share", None)                       # replaced by team.share_policy
    _write_meta(root, meta)
    return team


def _personal() -> dict:
    from .archive import settings
    p = settings().get("share_personal")
    return p if isinstance(p, dict) else {}


def personal_policy(root: str | Path) -> str | None:
    """Your own limit for this project (None = follow the project's rule)."""
    v = _personal().get(str(root))
    return v if v in POLICIES else None


def set_personal_policy(root: str | Path, policy: str | None) -> None:
    from .archive import _settings_path, settings
    if policy is not None and policy not in POLICIES:
        raise ValueError(f"policy must be one of {', '.join(POLICIES)}")
    s = settings()
    p = s.get("share_personal") if isinstance(s.get("share_personal"), dict) else {}
    if policy is None:
        p.pop(str(root), None)
    else:
        p[str(root)] = policy
    s["share_personal"] = p
    _settings_path().write_text(json.dumps(s, indent=2))


def sync_mode() -> str:
    """auto: Quirebook fetches and pushes the cards branch by itself · manual: only on request."""
    from .archive import settings
    return "manual" if settings().get("share_sync") == "manual" else "auto"


def set_sync_mode(mode: str) -> None:
    from .archive import _settings_path, settings
    if mode not in ("auto", "manual"):
        raise ValueError("sync mode must be auto or manual")
    s = settings()
    s["share_sync"] = mode
    _settings_path().write_text(json.dumps(s, indent=2))


# --- consent before the first push ---------------------------------------------------------------
# The cards branch goes to the project's own remote. The first time for a project (and again
# whenever its remote address changes) you confirm it, seeing the address and, for GitHub,
# whether the repository is public. Kept on this machine only.

def _approvals() -> dict:
    from .archive import settings
    a = settings().get("share_push_ok")
    return a if isinstance(a, dict) else {}


def push_approved(root: str | Path, url: str | None = None) -> bool:
    from . import gitsync
    url = url if url is not None else gitsync.remote_url(root)
    return bool(url) and _approvals().get(str(root)) == url


def approve_push(root: str | Path, approved: bool = True) -> str | None:
    from . import gitsync
    from .archive import _settings_path, settings
    url = gitsync.remote_url(root)
    if approved and not url:
        raise ValueError("The project has no git remote: there is nowhere to send the cards")
    s = settings()
    a = s.get("share_push_ok") if isinstance(s.get("share_push_ok"), dict) else {}
    if approved:
        a[str(root)] = url
    else:
        a.pop(str(root), None)
    s["share_push_ok"] = a
    _settings_path().write_text(json.dumps(s, indent=2))
    return url


_visibility: dict[str, str] = {}


def remote_visibility(url: str | None) -> str:
    """public | private | unknown. Only GitHub can be checked (with gh if it is set up,
    else GitHub's public API: a repository it cannot see is private or not reachable)."""
    import re as _re
    import shutil
    if not url:
        return "unknown"
    if url in _visibility:
        return _visibility[url]
    m = _re.match(r"^(?:https?://|ssh://)?(?:git@)?github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    vis = "unknown"
    if m:
        owner, repo = m.groups()
        try:
            if shutil.which("gh"):
                r = subprocess.run(["gh", "api", f"repos/{owner}/{repo}", "--jq", ".private"],
                                   capture_output=True, text=True, timeout=8)
                if r.returncode == 0 and r.stdout.strip() in ("true", "false"):
                    vis = "private" if r.stdout.strip() == "true" else "public"
            if vis == "unknown":
                import urllib.error
                import urllib.request
                req = urllib.request.Request(f"https://api.github.com/repos/{owner}/{repo}",
                                             headers={"User-Agent": "quirebook", "Accept": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=6) as resp:
                        vis = "private" if json.loads(resp.read()).get("private") else "public"
                except urllib.error.HTTPError as e:
                    vis = "private" if e.code == 404 else "unknown"
        except (OSError, subprocess.TimeoutExpired, ValueError):
            vis = "unknown"
    _visibility[url] = vis
    return vis


def push_target(root: str | Path, check_visibility: bool = True) -> dict:
    from . import gitsync
    url = gitsync.remote_url(root)
    return {"url": url, "approved": push_approved(root, url),
            "visibility": remote_visibility(url) if (url and check_visibility) else "unknown"}


def effective_policy(root: str | Path) -> str:
    """The stricter of the project's rule and your own."""
    if project_meta(root) is None:
        return "off"
    team = team_settings(root)["share_policy"]
    mine = personal_policy(root)
    return min(team, mine, key=POLICIES.index) if mine else team


def is_shared(root: str | Path) -> bool:
    """Something of this machine may be shared from this project."""
    return effective_policy(root) != "off"


def set_shared(root: str | Path, on: bool, policy: str | None = None) -> dict:
    """on: the given policy (default review); off: nothing is shared."""
    _require_meta(root)
    return set_team_settings(root, share_policy=(policy or "review") if on else "off")


# --- cards -----------------------------------------------------------------------------------

def _rel(path: str, root: str) -> str | None:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except (ValueError, OSError):
        return None                       # outside the project: not shared


def card(s: SessionSummary, root: str, status: str | None, open_items: list[dict],
         parent: dict | None = None) -> dict:
    """The shareable view of a session. Only knowledge, nothing from the transcript."""
    sm = s.ai_summary or {}
    files = sorted({r for r in (_rel(f, root) for f in s.files_edited) if r})
    m = machine()
    return safe.scrub({                   # well-known secret formats never leave the machine
        "v": CARD_VERSION,
        "session_id": s.session_id,
        "title": s.title if (s.custom_title or s.ai_title) else (sm.get("title") or s.title),
        "author": git_author(root),
        "machine": {"id": m["id"], "name": m["name"]},
        "branch": s.git_branch,
        "first_ts": s.first_ts,
        "last_ts": s.last_ts,
        "n_prompts": s.n_prompts,
        "cost_usd": round(max(s.cost_usd, s.cost_estimate), 4),
        "tokens": {"in": s.tokens_in + s.tokens_cache_read + s.tokens_cache_write,
                   "out": s.tokens_out},
        "status": status,
        **{k: sm.get(k) for k in SUMMARY_KEYS if sm.get(k)},
        "open_steps": [i["text"] for i in open_items if i["kind"] == "step"],
        "open_questions": [i["text"] for i in open_items if i["kind"] == "question"],
        "files": files[:200],
        "parent": parent,                 # {"session_id", "kind"}: fork/handoff lineage
    })


def _same(a: dict, b: dict) -> bool:
    strip = lambda d: {k: v for k, v in d.items() if k not in ("updated_at", "last_seen")}
    return strip(a) == strip(b)


def sessions_dir(root: str | Path) -> Path:
    """The working-tree folder (storage "folder", and cards written before the branch)."""
    return Path(root) / ".quirebook" / "sessions"


def _dump(d: dict) -> bytes:
    return (json.dumps(d, indent=2, ensure_ascii=False) + "\n").encode()


def _load(raw) -> dict | None:
    try:
        d = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return d if isinstance(d, dict) else None


class _Folder:
    """.quirebook/sessions and .quirebook/machines in the working tree."""
    def __init__(self, root):
        self.base = Path(root) / ".quirebook"

    def read(self) -> dict[str, bytes]:
        out = {}
        for sub in ("sessions", "machines", "board"):
            d = self.base / sub
            for p in d.glob("*.json") if d.is_dir() else []:
                try:
                    if p.stat().st_size <= 200_000:
                        out[f"{sub}/{p.name}"] = p.read_bytes()
                except OSError:
                    continue
        return out

    def apply(self, files: dict[str, bytes | None]) -> None:
        for rel, data in files.items():
            p = self.base / rel
            if data is None:
                p.unlink(missing_ok=True)
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)


class _Branch:
    """The git branch "quirebook" (see gitsync.py)."""
    def __init__(self, root):
        self.root = root

    def read(self) -> dict[str, bytes]:
        from . import gitsync
        try:
            return gitsync.read_files(self.root)
        except gitsync.GitError:
            return {}

    def apply(self, files: dict[str, bytes | None]) -> None:
        from . import gitsync
        gitsync.write(self.root, files)


def _store(root):
    return _Branch(root) if team_settings(root)["storage"] == "branch" else _Folder(root)


def _plan(root: str, sessions: list[SessionSummary], state, links, existing: dict[str, bytes]) -> tuple[dict, list, list]:
    """The files this machine wants changed: {path: bytes | None}, written ids, removed ids."""
    from .tasks import effective_status, items
    private = state.private_ids()
    policy = effective_policy(root)
    published = state.published_ids()
    show_costs = team_settings(root)["show_costs"]
    parents = {l["child_id"]: {"session_id": l["parent_id"], "kind": l["kind"]} for l in links or []}
    changes, written, removed = {}, [], []
    for s in sessions:
        if s.n_prompts == 0 or s.archive_state == "archive_only":
            continue
        path = f"sessions/{s.session_id}.json"
        if s.session_id in private or policy == "off" or (policy == "review" and s.session_id not in published):
            if path in existing:
                changes[path] = None
                removed.append(s.session_id)
            continue
        status, _ = effective_status(s, state.get(s.session_id))
        open_items = [i for i in items(s, state.done_keys(s.session_id)) if not i["done"]]
        parent = parents.get(s.session_id)
        if not parent and s.forked_from:
            parent = {"session_id": s.forked_from[-1], "kind": "fork"}
        c = card(s, root, status, open_items, parent)
        if not show_costs:
            c.pop("cost_usd", None); c.pop("tokens", None)
        old = _load(existing.get(path))
        if old is not None and _same(old, c):
            continue
        changes[path] = _dump({**c, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        written.append(s.session_id)
    # this machine uses the project: once something of ours is shared, at most daily
    m = machine()
    mine = [p for p, raw in existing.items() if p.startswith("sessions/") and p not in changes
            and ((_load(raw) or {}).get("machine") or {}).get("id") == m["id"]]
    if written or mine:
        mpath = f"machines/{m['id']}.json"
        old = _load(existing.get(mpath)) or {}
        today = datetime.now(timezone.utc).date().isoformat()
        folder = Path(root).name
        if ("root" in old or old.get("folder") != folder or old.get("name") != m["name"]
                or (old.get("last_seen") or "")[:10] != today):        # "root": written by older versions
            changes[mpath] = _dump({"id": m["id"], "name": m["name"], "folder": folder,
                                    "last_seen": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                    "quirebook_version": QUIREBOOK_VERSION})
    return changes, written, removed


_locks: dict[str, threading.RLock] = defaultdict(threading.RLock)


def _lock(root) -> threading.RLock:
    """One writer at a time per project (a page request and the background sync)."""
    return _locks[str(Path(root))]


def sync_project(root: str, sessions: list[SessionSummary], state, links: list[dict] | None = None,
                 wait: bool = True) -> dict | None:
    """Writes/updates/removes this machine's cards of the project (no network).
    wait=False: None at once if a sync of the project is running (it will do this too)."""
    lock = _lock(root)
    if not lock.acquire(blocking=wait):
        return None
    try:
        return _sync_project(root, sessions, state, links)
    finally:
        lock.release()


def _sync_project(root: str, sessions: list[SessionSummary], state, links: list[dict] | None = None) -> dict:
    from . import teamboard
    store = _store(root)
    existing = store.read()
    changes, written, removed = _plan(root, sessions, state, links, existing)
    board = teamboard.sync(state, root, existing)        # team board: theirs in, ours out
    changes.update(board["files"])
    if changes or isinstance(store, _Branch):
        store.apply(changes)              # branch: also moves the local tip onto the fetched one
    return {"written": written, "removed": removed, "storage": team_settings(root)["storage"],
            "board": {"received": board["received"], "sent": board["sent"]}}


# Network sync of the branch: fetch, put this machine's cards on top, push. In memory per
# project: when it last happened and the last error, for the page.
_net: dict[str, dict] = {}


def sync_network(root: str, sessions: list[SessionSummary], state, links: list[dict] | None = None) -> dict:
    with _lock(root):
        return _sync_network(root, sessions, state, links)


def _sync_network(root: str, sessions: list[SessionSummary], state, links: list[dict] | None = None) -> dict:
    from . import gitsync
    info = _net.setdefault(str(root), {})
    if team_settings(root)["storage"] != "branch":
        return {"ok": False, "error": "cards are kept in .quirebook/ (folder): commit and push them with git"}
    try:
        first = sync_project(root, sessions, state, links)      # saved locally even when offline
        got = gitsync.fetch(root)
        res = sync_project(root, sessions, state, links)        # again, on top of what was fetched
        res["written"] = sorted(set(first["written"]) | set(res["written"]))
        res["removed"] = sorted(set(first["removed"]) | set(res["removed"]))
        res["board"] = {k: first["board"][k] + res["board"][k] for k in ("received", "sent")}
        url = gitsync.remote_url(root)
        if url and gitsync.local_tip(root) and not push_approved(root, url) \
                and gitsync.status(root)["ahead"]:
            info.update(needs_approval=True, remote_url=url, error=None)
            return {"ok": True, "fetched": got, "pushed": False, "needs_approval": True,
                    "remote_url": url, **res, "remote": gitsync.remote_name(root)}
        info.pop("needs_approval", None)
        pushed = gitsync.push(root) if gitsync.local_tip(root) else False
        if not pushed and gitsync.remote_name(root) and gitsync.local_tip(root):
            raise gitsync.GitError("push failed")
        info.update(at=datetime.now(timezone.utc).isoformat(timespec="seconds"), error=None)
        return {"ok": True, "fetched": got, "pushed": pushed, **res,
                "remote": gitsync.remote_name(root)}
    except gitsync.GitError as e:
        if "rejected" in str(e):                  # someone pushed in between: once more
            try:
                gitsync.fetch(root)
                res = sync_project(root, sessions, state, links)
                gitsync.push(root)
                info.update(at=datetime.now(timezone.utc).isoformat(timespec="seconds"), error=None)
                return {"ok": True, "fetched": True, "pushed": True, **res}
            except gitsync.GitError as e2:
                e = e2
        info.update(error=str(e), error_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        return {"ok": False, "error": str(e)}


def purge_plan(root: str) -> dict:
    """What `qb share purge` would do: for the confirmation."""
    from . import gitsync
    if team_settings(root)["storage"] != "branch":
        raise ValueError("Cards are kept in .quirebook/ in the code (storage: folder): their history is the "
                         "code's own history, which Quirebook does not rewrite")
    if not gitsync.is_repo(root):
        raise ValueError(f"{root} is not a git repository")
    url = gitsync.remote_url(root)
    return {"commits": gitsync.history_size(root), "files": len(gitsync.read_files(root)),
            "remote": gitsync.remote_name(root), "remote_url": url,
            "visibility": remote_visibility(url) if url else None}


def purge_history(root: str, sessions: list[SessionSummary], state, links: list[dict] | None = None) -> dict:
    """Rewrites the branch "quirebook" as one commit with its current files: earlier versions
    (cards later changed, unpublished or deleted) are no longer reachable from it. First a
    normal sync, so that the newest cards of everybody are kept; machine files written by
    older versions also lose the project's path (root) on the way."""
    from . import gitsync
    purge_plan(root)
    with _lock(root):
        res = _sync_network(root, sessions, state, links)
        if not res.get("ok"):
            raise ValueError(f"Sync failed, nothing was removed: {res.get('error')}")
        if res.get("needs_approval"):
            raise ValueError("Sending to this remote is not confirmed yet: run `qb share sync` first")
        fixes = {}
        for path, raw in gitsync.read_files(root).items():
            m = _load(raw) if path.startswith("machines/") else None
            if isinstance(m, dict) and "root" in m:
                m["folder"] = m.get("folder") or Path(str(m["root"])).name
                del m["root"]
                fixes[path] = _dump(m)
        out = gitsync.purge(root, fixes)
        out["paths_removed"] = len(fixes)
        _net.setdefault(str(root), {}).update(at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                               error=None)
        return out


def sync_status(root: str) -> dict:
    from . import gitsync
    st = team_settings(root)["storage"]
    out = {"storage": st, **_net.get(str(root), {})}
    if st == "branch":
        try:
            out.update(gitsync.status(root))
        except gitsync.GitError as e:
            out["error"] = str(e)
    return out


def to_review(root: str | Path, sessions: list[SessionSummary], state) -> list[SessionSummary]:
    """With the review policy: sessions with a summary not yet published nor kept private."""
    if effective_policy(root) != "review":
        return []
    done = state.published_ids() | state.private_ids()
    return [s for s in sessions if s.ai_summary and s.n_prompts and s.session_id not in done
            and s.archive_state != "archive_only"]


_local_at: dict[str, float] = {}
LOCAL_EVERY = 60          # seconds: on the branch, a local check costs a few git calls


def auto_sync(groups: dict[str, list[SessionSummary]], state, links: list[dict]) -> dict:
    """For every project with sharing turned on (local only: no network)."""
    import time
    out = {}
    for root, ss in groups.items():
        if Path(root).is_dir() and is_shared(root):
            if team_settings(root)["storage"] == "branch":
                if time.time() - _local_at.get(root, 0) < LOCAL_EVERY:
                    continue
                _local_at[root] = time.time()
            try:
                res = sync_project(root, ss, state, links, wait=False)
            except OSError:
                continue
            if res and (res["written"] or res["removed"]):
                out[root] = res
    return out


# --- reading ---------------------------------------------------------------------------------

def _all_files(root) -> dict[str, bytes]:
    """Both places: the branch (local, else as fetched) and the working-tree folder.
    The same session in both: the most recently updated card wins."""
    files = _Folder(root).read()
    if _is_repo(str(root)):
        for path, raw in _Branch(root).read().items():
            old = _load(files.get(path)) or {}
            new = _load(raw) or {}
            if path not in files or (new.get("updated_at") or new.get("last_seen") or "") >= \
                    (old.get("updated_at") or old.get("last_seen") or ""):
                files[path] = raw
    return files


def cards(root: str | Path) -> list[dict]:
    out = []
    for path, raw in _all_files(root).items():
        if path.startswith("sessions/"):
            c = safe.card(_load(raw))             # written by anyone with repo access
            if c:
                out.append(c)
    out.sort(key=lambda c: c.get("last_ts") or "", reverse=True)
    return out


def machines(root: str | Path) -> list[dict]:
    out = []
    me = machine()["id"]
    for path, raw in sorted(_all_files(root).items()):
        if not path.startswith("machines/"):
            continue
        m = safe.machine_entry(_load(raw))
        if not m:
            continue
        m["this"] = m.get("id") == me
        out.append(m)
    return out


def other_cards(root: str | Path, local_ids: set[str] = frozenset()) -> list[dict]:
    """Cards written by other machines (or by sessions no longer present here)."""
    me = machine()["id"]
    return [c for c in cards(root)
            if (c.get("machine") or {}).get("id") != me and c["session_id"] not in local_ids]


def team(root: str | Path) -> list[dict]:
    """Per author: sessions, cost, open steps, last activity, machines."""
    rows: dict[str, dict] = defaultdict(lambda: {"sessions": 0, "cost_usd": 0.0, "open_steps": 0,
                                                 "in_progress": 0, "last_ts": "", "machines": set()})
    for c in cards(root):
        r = rows[c.get("author") or "(unknown)"]
        r["sessions"] += 1
        r["cost_usd"] += c.get("cost_usd") or 0.0
        r["open_steps"] += len(c.get("open_steps") or [])
        r["in_progress"] += c.get("status") == "in_progress"
        r["last_ts"] = max(r["last_ts"], c.get("last_ts") or "")
        r["machines"].add((c.get("machine") or {}).get("name") or "?")
    out = [{"author": a, **{**r, "cost_usd": round(r["cost_usd"], 2),
                            "machines": sorted(r["machines"])}} for a, r in rows.items()]
    out.sort(key=lambda r: r["last_ts"], reverse=True)
    return out


def find_card(root: str | Path, ref: str) -> dict:
    found = [c for c in cards(root) if c["session_id"].startswith(ref)]
    if not found:
        raise LookupError(f"No shared session '{ref}' in {root}")
    if len(found) > 1:
        raise LookupError(f"'{ref}' is ambiguous: {', '.join(c['session_id'][:8] for c in found)}")
    return found[0]


def handoff_prompt(c: dict, extra: str | None = None) -> str:
    """First message for continuing, here, a session that ran on another machine."""
    who = " by " + c["author"] if c.get("author") else ""
    where = (c.get("machine") or {}).get("name") or "another machine"
    out = [f'I am continuing work started in a session on {where}{who}: "{c.get("title")}" '
           f"({c['session_id']}, last activity {(c.get('last_ts') or '')[:10]}).",
           "The transcript is not available here: only this summary."]
    for key, label in (("goal", "Goal"), ("summary", "What was done"), ("outcome", "Outcome")):
        if c.get(key):
            out += ["", f"## {label}\n{c[key]}"]
    if c.get("open_steps"):
        out += ["", "## Next steps still to do", *[f"- {x}" for x in c["open_steps"]]]
    if c.get("open_questions"):
        out += ["", "## Open questions", *[f"- {x}" for x in c["open_questions"]]]
    if c.get("files"):
        out += ["", "## Files touched (relative to the project)", *[f"- {f}" for f in c["files"][:25]]]
    if c.get("branch"):
        out += ["", f"The work was on the git branch `{c['branch']}`."]
    if extra:
        out += ["", f"## Instructions\n{extra.strip()}"]
    out += ["", "Before starting, check the current state of the files (pull first if needed), "
                "then briefly tell me where you suggest we pick up."]
    return "\n".join(out)
