"""Project view: sessions grouped by project, shared context, conflicts.

A project is the folder in which Claude Code is started. If the folder is inside a
git repository, the project is the root of the MAIN repository: this way sessions
started in worktrees (including those of `claude -w`) end up in the same group.

What the sessions of a project share (the conversation does not, it belongs to each one):
  - the CLAUDE.md files, loaded at the start of every session
  - the automatic memory ~/.claude/projects/<encoded-folder>/memory/
The memory survives the automatic cleanup of transcripts: there are projects
with memory but no sessions left, and we show them anyway.
"""
from __future__ import annotations

import subprocess
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from .parser import SessionSummary
from .paths import claude_dir, encode_cwd, projects_dir

RECENT_HOURS = 24
WORKTREE_MARK = "/.claude/worktrees/"


# --- project root -----------------------------------------------------------

@lru_cache(maxsize=None)
def git_root(cwd: str) -> str | None:
    """Root of the main repository (even when starting from a worktree)."""
    if not Path(cwd).is_dir():
        return None
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute",
                              "--git-common-dir"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    common = Path(out.stdout.strip())
    return str(common.parent if common.name == ".git" else common)


def project_root(cwd: str) -> str:
    if WORKTREE_MARK in cwd and not Path(cwd).is_dir():   # deleted worktree
        cwd = cwd.split(WORKTREE_MARK)[0]
    probe = Path(cwd)
    while not probe.is_dir() and probe != probe.parent:  # deleted folder: go up
        probe = probe.parent
    root = git_root(str(probe))
    return root or cwd


@lru_cache(maxsize=None)
def decode_dir(encoded: str) -> str | None:
    """Rebuilds the path from a name like -home-me-my-app_v2 by searching for it on disk:
    each '-' can be '/', '-', '_', '.' or ' ', even mixed within the same name.
    None if it no longer exists."""
    parts = encoded.lstrip("-").split("-")

    def walk(base: Path, i: int) -> Path | None:
        if i == len(parts):
            return base if encode_cwd(base) == encoded else None
        names = []
        try:
            for e in base.iterdir():
                try:
                    if e.is_dir():
                        names.append(e.name)
                except OSError:            # e.g. system files on /mnt/c
                    continue
        except OSError:
            return None

        def grow(name: str, j: int) -> Path | None:
            # name covers parts[i:j]; try stopping here or extending it with the next piece
            if name in names:
                found = walk(base / name, j)
                if found:
                    return found
            if j < len(parts):
                for sep in ("-", "_", ".", " "):
                    longer = name + sep + parts[j]
                    if any(n.startswith(longer) for n in names):
                        found = grow(longer, j + 1)
                        if found:
                            return found
            return None

        if parts[i] == "" and i + 1 < len(parts):        # "--x" = hidden folder ".x"
            return grow("." + parts[i + 1], i + 2)
        return grow(parts[i], i + 1)

    found = walk(Path("/"), 0)
    return str(found) if found else None


# --- shared context -------------------------------------------------------------

def _frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    out = {}
    for line in text.split("\n")[1:]:
        if line.startswith("---"):
            break
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[k.strip()] = v
    return out


def _file_info(p: Path, kind: str) -> dict:
    st = p.stat()
    text = p.read_text(errors="replace")
    fm = _frontmatter(text)
    return {"path": str(p), "kind": kind, "size": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
            "name": fm.get("name") or p.name, "description": fm.get("description")}


def shared_context(root: str, cwds: set[str]) -> list[dict]:
    """Project CLAUDE.md and memory files of the project folders."""
    out, seen = [], set()

    def add(p: Path, kind: str):
        if p.is_file() and str(p) not in seen:
            seen.add(str(p))
            out.append(_file_info(p, kind))

    for base in [root, *sorted(cwds)]:
        b = Path(base)
        for rel in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md"):
            add(b / rel, "claude-md")
    add(claude_dir() / "CLAUDE.md", "claude-md-global")
    for base in [root, *sorted(cwds)]:
        mem = projects_dir() / encode_cwd(base) / "memory"
        if mem.is_dir():
            for f in sorted(mem.glob("*.md")):
                add(f, "memory")
    return out


# --- conflicts -----------------------------------------------------------------------

def _ts(s: SessionSummary) -> datetime | None:
    try:
        return datetime.fromisoformat(s.last_ts.replace("Z", "+00:00")) if s.last_ts else None
    except ValueError:
        return None


def conflicts(sessions: list[SessionSummary], live: set[str]) -> list[dict]:
    """Files modified by multiple sessions of the same project.
    level 'high': at least two sessions open now; 'medium': active in the last 24 hours.
    Only sees changes made with Edit/Write, not those made via Bash (sed, scripts…)."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=RECENT_HOURS)
    active = [s for s in sessions if s.session_id in live or ((_ts(s) or cutoff) > cutoff)]
    by_file: dict[str, list[SessionSummary]] = defaultdict(list)
    for s in active:
        for f in s.files_edited:
            by_file[f].append(s)
    out = []
    for f, ss in by_file.items():
        if len(ss) < 2:
            continue
        n_live = sum(s.session_id in live for s in ss)
        out.append({"file": f, "level": "high" if n_live >= 2 else "medium",
                    "sessions": [{"session_id": s.session_id, "title": s.title,
                                  "live": s.session_id in live} for s in ss]})
    out.sort(key=lambda c: (c["level"] != "high", c["file"]))
    return out


# --- grouping -----------------------------------------------------------------------

def group(sessions: list[SessionSummary], registered: list[str] = (),
          assigned: dict[str, str] | None = None) -> dict[str, list[SessionSummary]]:
    """assigned: session_id -> project root chosen by hand (qb assign), wins over the folder."""
    groups: dict[str, list[SessionSummary]] = defaultdict(list)
    assigned = assigned or {}
    for s in sessions:
        if s.session_id in assigned:
            groups[assigned[s.session_id]].append(s)
            continue
        cwd = s.cwd or decode_dir(s.project) or s.project
        groups[project_root(cwd)].append(s)
    for root in registered:                   # initialised with Quirebook, possibly without sessions
        if Path(root).is_dir():
            groups.setdefault(project_root(root), [])
    # projects that only have memory (sessions deleted by the automatic cleanup)
    if projects_dir().exists():
        for d in projects_dir().iterdir():
            if (d / "memory").is_dir() and any((d / "memory").glob("*.md")):
                cwd = decode_dir(d.name)
                root = project_root(cwd) if cwd else d.name
                groups.setdefault(root, [])
    return groups


def grouped(sessions: list[SessionSummary], state) -> dict[str, list[SessionSummary]]:
    """group() with what this machine knows: the projects initialised, the sessions moved by
    hand, and the projects whose folder was moved (recognised by their id, see identity.py)."""
    from .identity import alias, resolve
    registered = [p["root"] for p in state.registered_projects()]
    groups = group(sessions, registered, state.assigned())
    moves = resolve(state, list(groups))
    if not moves:
        return groups
    out: dict[str, list[SessionSummary]] = defaultdict(list)
    for root, ss in groups.items():
        out[alias(root, moves)].extend(ss)
    return out


def summary_row(root: str, ss: list[SessionSummary], live: set[str], pending_ids: set[str]) -> dict:
    last = max((s.last_ts for s in ss if s.last_ts), default=None)
    from .identity import display_name, meta as read_meta
    meta = read_meta(root) or {}
    return {
        "root": root, "name": display_name(root), "folder": Path(root).name or root, "exists": Path(root).is_dir(),
        "project_id": meta.get("id"),
        "is_git": git_root(root) is not None if Path(root).is_dir() else False,
        "sessions": len(ss), "live": sum(s.session_id in live for s in ss),
        "pending": sum(s.session_id in pending_ids for s in ss),
        "cost_usd": sum(s.cost_usd for s in ss), "last_ts": last,
    }


def worktrees(root: str) -> list[dict]:
    if not git_root(root):
        return []
    out = subprocess.run(["git", "-C", root, "worktree", "list", "--porcelain"],
                         capture_output=True, text=True, timeout=5).stdout
    wts, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                wts.append(cur)
            cur = {}
        elif line.startswith("worktree "):
            cur["path"] = line[9:]
        elif line.startswith("branch "):
            cur["branch"] = line[7:].removeprefix("refs/heads/")
        elif line == "detached":
            cur["branch"] = "(detached)"
    return wts


def detail(root: str, ss: list[SessionSummary], live: set[str], task_views: dict) -> dict:
    cwds = {s.cwd for s in ss if s.cwd}
    by_cwd: dict[str, list[dict]] = defaultdict(list)
    for s in sorted(ss, key=lambda s: s.last_ts or "", reverse=True):
        tv = task_views.get(s.session_id) or {}
        by_cwd[s.cwd or root].append({
            "session_id": s.session_id, "title": s.title, "last_ts": s.last_ts,
            "n_prompts": s.n_prompts, "cost_usd": s.cost_usd, "git_branch": s.git_branch,
            "live": s.session_id in live, "status": tv.get("status"),
            "open_items": tv.get("open_items", 0), "files_edited": len(s.files_edited)})
    branch = None
    if git_root(root):
        branch = subprocess.run(["git", "-C", root, "branch", "--show-current"],
                                capture_output=True, text=True, timeout=5).stdout.strip() or None
    from .identity import display_name, meta as read_meta
    meta = read_meta(root) or {}
    return {
        "root": root, "name": display_name(root), "folder": Path(root).name or root, "exists": Path(root).is_dir(),
        "project_id": meta.get("id"), "description": meta.get("description"),
        "template": meta.get("template"),
        "branch": branch, "worktrees": worktrees(root),
        "groups": [{"cwd": c, "sessions": v}
                   for c, v in sorted(by_cwd.items(), key=lambda kv: kv[0] != root)],
        "context": shared_context(root, cwds),
        "conflicts": conflicts(ss, live),
    }