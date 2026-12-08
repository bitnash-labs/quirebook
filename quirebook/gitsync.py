"""Session cards on a separate git branch ("quirebook"), never on the code branch.

The branch only holds sessions/<id>.json, machines/<id>.json and board/<id>.json. It is written with git
plumbing and a temporary index: no checkout, the working tree, the index and the current
branch are never touched, and the code history and pull requests stay clean.

Sync = fetch the team's branch, put this machine's files on top of it (each file belongs to
one session or machine, so there is nothing to merge), push. Network calls never prompt for
credentials (they fail with a clear message instead) and have a timeout.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

BRANCH = "quirebook"
REF = f"refs/heads/{BRANCH}"
MAX_FILES = 5000
MAX_BYTES = 200_000            # per card: anything bigger is not a card
_NO_PROMPT = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "SSH_ASKPASS": "",
              "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND") or "ssh -o BatchMode=yes"}


class GitError(RuntimeError):
    pass


def _git(root, *args, input: bytes | None = None, env: dict | None = None, timeout: float = 20,
         check: bool = True) -> subprocess.CompletedProcess:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], input=input, capture_output=True,
                           env={**os.environ, **(env or {})}, timeout=timeout)
    except FileNotFoundError:
        raise GitError("git is not installed")
    except subprocess.TimeoutExpired:
        raise GitError(f"git {args[0]} took too long (network?)")
    if check and r.returncode != 0:
        msg = (r.stderr or r.stdout).decode(errors="replace").strip().splitlines()
        raise GitError(msg[-1] if msg else f"git {args[0]} failed ({r.returncode})")
    return r


def _out(root, *args, **kw) -> str:
    return _git(root, *args, **kw).stdout.decode().strip()


def is_repo(root) -> bool:
    try:
        return _out(root, "rev-parse", "--is-inside-work-tree", timeout=5) == "true"
    except GitError:
        return False


def _tip(root, ref: str) -> str | None:
    r = _git(root, "rev-parse", "--verify", "-q", ref + "^{commit}", check=False, timeout=5)
    return r.stdout.decode().strip() or None if r.returncode == 0 else None


def remote_name(root) -> str | None:
    r = _git(root, "remote", check=False, timeout=5)
    if r.returncode != 0:
        return None                       # not a git repository
    names = r.stdout.decode().split()
    return "origin" if "origin" in names else (names[0] if names else None)


def remote_url(root, remote: str | None = None) -> str | None:
    """The remote's address without any credentials in it (https://user:token@host → https://host)."""
    remote = remote or remote_name(root)
    if not remote:
        return None
    r = _git(root, "remote", "get-url", "--push", remote, check=False, timeout=5)
    url = r.stdout.decode().strip() if r.returncode == 0 else ""
    return re.sub(r"^(\w+://)[^/@]*@", r"\1", url) or None


def local_tip(root) -> str | None:
    return _tip(root, REF)


def remote_tip(root, remote: str | None = None) -> str | None:
    remote = remote or remote_name(root)
    return _tip(root, f"refs/remotes/{remote}/{BRANCH}") if remote else None


def _is_ancestor(root, a: str, b: str) -> bool:
    return _git(root, "merge-base", "--is-ancestor", a, b, check=False, timeout=5).returncode == 0


def base_tip(root) -> str | None:
    """The newest known state of the branch: the local tip, or the fetched one when the local
    one is behind it or diverged from it (this machine's files are always rewritten on top)."""
    local, remote = local_tip(root), remote_tip(root)
    if local and remote and local != remote:
        return local if _is_ancestor(root, remote, local) else remote
    return local or remote


def read_files(root, ref: str | None = None) -> dict[str, bytes]:
    """Path → content of the cards and machine files on the branch (its newest known state)."""
    ref = ref or base_tip(root)
    if not ref:
        return {}
    names = [n for n in _out(root, "ls-tree", "-r", "--name-only", ref, timeout=10).splitlines()
             if n.endswith(".json") and n.count("/") == 1 and n.split("/")[0] in ("sessions", "machines", "board")]
    if not names:
        return {}
    names = names[:MAX_FILES]
    batch = "".join(f"{ref}:{n}\n" for n in names).encode()
    raw = _git(root, "cat-file", "--batch", input=batch, timeout=20).stdout
    out, pos = {}, 0
    for n in names:
        nl = raw.index(b"\n", pos)
        header = raw[pos:nl].split()
        pos = nl + 1
        if len(header) < 3 or header[1] != b"blob":
            continue
        size = int(header[2])
        if size <= MAX_BYTES:
            out[n] = raw[pos:pos + size]
        pos += size + 1                     # content + trailing newline
    return out


def _identity(root) -> dict:
    """Commit author: git's own config; a neutral fallback when the repo has none."""
    env = {}
    if not _git(root, "config", "user.name", check=False, timeout=5).stdout.strip():
        env.update(GIT_AUTHOR_NAME="Quirebook", GIT_COMMITTER_NAME="Quirebook")
    if not _git(root, "config", "user.email", check=False, timeout=5).stdout.strip():
        env.update(GIT_AUTHOR_EMAIL="quirebook@users.noreply.invalid",
                   GIT_COMMITTER_EMAIL="quirebook@users.noreply.invalid")
    return env


def write(root, files: dict[str, bytes | None], message: str = "Quirebook: update session cards") -> dict:
    """Puts these files (None = remove) on the branch, on top of the newest known tip.

    The base is the remote tip when the local one is behind it or diverged from it: this
    machine's files are rewritten from its own state every time, so no local change is lost.
    """
    local, base = local_tip(root), base_tip(root)
    if not files:                         # nothing of ours changed: at most follow the fetched tip
        if base and local != base:
            _git(root, "update-ref", REF, base, *([local] if local else ["0" * 40]))
        return {"commit": base, "changed": False}
    with tempfile.TemporaryDirectory(prefix="quirebook-idx-") as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        if base:
            _git(root, "read-tree", base, env=env)
        else:
            _git(root, "read-tree", "--empty", env=env)
        changed = False
        for path, data in files.items():
            if data is None:
                r = _git(root, "update-index", "--force-remove", path, env=env, check=False)
                changed |= r.returncode == 0
                continue
            blob = _out(root, "hash-object", "-w", "--stdin", input=data)
            _git(root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
            changed = True
        tree = _out(root, "write-tree", env=env)
    old_tree = _out(root, "rev-parse", f"{base}^{{tree}}") if base else None
    if base and tree == old_tree:
        if local != base:
            _git(root, "update-ref", REF, base, *([local] if local else []))
        return {"commit": base, "changed": False}
    commit = _out(root, "commit-tree", tree, *(["-p", base] if base else []), "-m", message,
                  env=_identity(root))
    _git(root, "update-ref", REF, commit, *([local] if local else ["0" * 40]))
    return {"commit": commit, "changed": True}


def fetch(root) -> bool:
    """Updates refs/remotes/<remote>/quirebook. False when there is no remote or no such branch yet."""
    remote = remote_name(root)
    if not remote:
        return False
    r = _git(root, "fetch", "--no-tags", "--quiet", remote,
             f"+{REF}:refs/remotes/{remote}/{BRANCH}", env=_NO_PROMPT, timeout=45, check=False)
    if r.returncode == 0:
        return True
    err = (r.stderr or b"").decode(errors="replace")
    if "couldn't find remote ref" in err or "could not find remote ref" in err.lower():
        return False                        # nobody has shared anything yet
    raise GitError(_short(err) or "git fetch failed")


def push(root) -> bool:
    remote = remote_name(root)
    if not remote or not local_tip(root):
        return False
    r = _git(root, "push", "--quiet", remote, f"{REF}:{REF}", env=_NO_PROMPT, timeout=60, check=False)
    if r.returncode != 0:
        err = (r.stderr or b"").decode(errors="replace")
        if "non-fast-forward" in err or "fetch first" in err or "rejected" in err:
            raise GitError("rejected: someone pushed in the meantime (sync again)")
        raise GitError(_short(err) or "git push failed")
    _git(root, "update-ref", f"refs/remotes/{remote}/{BRANCH}", local_tip(root), check=False)
    return True


def _short(err: str) -> str:
    lines = [l.strip() for l in err.strip().splitlines() if l.strip() and not l.startswith("hint:")]
    msg = lines[-1] if lines else ""
    if "Authentication failed" in err or "could not read Username" in err or "Permission denied" in err:
        return "authentication needed: run `git fetch` once in a terminal (or set up an SSH key / credential helper)"
    if "Could not resolve host" in err:
        return "the remote is not reachable (offline?)"
    return msg


def status(root) -> dict:
    remote = remote_name(root)
    local, rem = local_tip(root), remote_tip(root, remote)
    ahead = behind = 0
    if local and rem and local != rem:
        counts = _out(root, "rev-list", "--left-right", "--count", f"{local}...{rem}").split()
        ahead, behind = int(counts[0]), int(counts[1])
    elif local and not rem:
        ahead = int(_out(root, "rev-list", "--count", local))
    return {"remote": remote, "local": local, "remote_tip": rem, "ahead": ahead, "behind": behind}


def history_size(root) -> int:
    """Commits in the branch's history (its newest known state)."""
    tip = base_tip(root)
    return int(_out(root, "rev-list", "--count", tip)) if tip else 0


def purge(root, fixes: dict[str, bytes | None] | None = None,
          message: str = "Quirebook: cards without their history (qb share purge)") -> dict:
    """Replaces the branch with a single commit holding its current files (plus `fixes`): the
    old versions are no longer reachable from it, here or on the remote.

    The remote is replaced only if it is still where the last fetch saw it (--force-with-lease):
    if someone pushed meanwhile nothing changes and GitError says to run it again. The local
    branch moves only after the remote did, so a failure leaves everything as it was."""
    remote = remote_name(root)
    base = base_tip(root)
    if not base:
        return {"purged": False, "commits_removed": 0}
    before = history_size(root)
    with tempfile.TemporaryDirectory(prefix="quirebook-idx-") as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        _git(root, "read-tree", base, env=env)
        for path, data in (fixes or {}).items():
            if data is None:
                _git(root, "update-index", "--force-remove", path, env=env, check=False)
            else:
                blob = _out(root, "hash-object", "-w", "--stdin", input=data)
                _git(root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
        tree = _out(root, "write-tree", env=env)
    commit = _out(root, "commit-tree", tree, "-m", message, env=_identity(root))
    rtip = remote_tip(root, remote) if remote else None
    pushed = False
    if remote and rtip:
        r = _git(root, "push", "--quiet", f"--force-with-lease={REF}:{rtip}", remote, f"{commit}:{REF}",
                 env=_NO_PROMPT, timeout=60, check=False)
        if r.returncode != 0:
            err = (r.stderr or b"").decode(errors="replace")
            if "stale info" in err or "rejected" in err or "fetch first" in err:
                raise GitError("someone sent cards in the meantime: nothing was changed, run it again")
            raise GitError(_short(err) or "git push failed")
        _git(root, "update-ref", f"refs/remotes/{remote}/{BRANCH}", commit)
        pushed = True
    local = local_tip(root)
    _git(root, "update-ref", REF, commit, *([local] if local else ["0" * 40]))
    return {"purged": True, "commit": commit, "commits_removed": max(before - 1, 0), "pushed": pushed,
            "remote": remote if pushed else None}
