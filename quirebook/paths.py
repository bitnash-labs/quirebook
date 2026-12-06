"""Where Claude Code data and Quirebook data live."""
from __future__ import annotations

import os
import re
from pathlib import Path


def claude_dir() -> Path:
    """QUIREBOOK_CLAUDE_DIR only changes where Quirebook reads sessions from (useful for tests on a
    copy); CLAUDE_CONFIG_DIR is Claude Code's own and also moves the login."""
    return Path(os.environ.get("QUIREBOOK_CLAUDE_DIR") or os.environ.get("CBS_CLAUDE_DIR")
                or os.environ.get("CLAUDE_CONFIG_DIR")
                or Path.home() / ".claude")


OLD_COMMANDS = {b"cbs", b"quire", b"qb", b"quirebook"}   # any server may hold the old folders
OLD_NAMES = ("quire", "claudebooksession")      # folders of earlier names, most recent first


def _old_server_running() -> bool:
    """A server of the old version still has the old folders open: moving them now would
    make it recreate empty ones and write there."""
    mine, pid = set(), os.getpid()          # this process and its parents (`uv run cbs …`)
    while pid > 1 and len(mine) < 10:
        mine.add(pid)
        try:
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    for cmd in Path("/proc").glob("[0-9]*/cmdline"):
        if int(cmd.parent.name) in mine:
            continue
        try:
            args = cmd.read_bytes().split(b"\0")
        except OSError:
            continue
        if b"serve" in args and any(a.rsplit(b"/", 1)[-1] in OLD_COMMANDS for a in args[:3]):
            return True
    return False


def _own_dir(base) -> Path:
    """<base>/quirebook; the first time, the folder of an earlier name is renamed to it
    (same disk, nothing is copied). While an old server runs, the old folder is used as is."""
    new = Path(base) / "quirebook"
    old = next((Path(base) / n for n in OLD_NAMES if (Path(base) / n).is_dir()), None)
    if not new.exists() and old is not None:
        if _old_server_running():
            return _private(old)
        try:
            old.rename(new)
        except OSError:
            return _private(old)
    new.mkdir(mode=0o700, parents=True, exist_ok=True)
    return _private(new)


def _private(d: Path) -> Path:
    """Only the owner can enter: the archive holds full copies of conversations, which
    Claude Code itself keeps readable only by you."""
    try:
        if d.stat().st_mode & 0o077:
            d.chmod(0o700)
    except OSError:
        pass
    return d


def projects_dir() -> Path:
    return claude_dir() / "projects"


def cache_dir() -> Path:
    return _own_dir(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))


def config_dir() -> Path:
    return _own_dir(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


def encode_cwd(cwd: str | os.PathLike) -> str:
    """Folder name in ~/.claude/projects for a working directory.

    Claude Code replaces every non-alphanumeric character with '-':
    /home/me/work/app -> -home-me-work-app
    """
    return re.sub(r"[^A-Za-z0-9]", "-", str(Path(cwd).resolve()))


def data_dir() -> Path:
    """User data (task state, notes): not a cache, must not be lost."""
    return _own_dir(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))