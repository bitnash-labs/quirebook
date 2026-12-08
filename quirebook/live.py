"""Open sessions: which process holds them, where it runs and what it is doing.

Claude Code registers every interactive process in ~/.claude/sessions/<pid>.json with
the session id, the status ("busy" = working, "idle" = waiting) and since when.
We derive the "where" from the process: environment variables (WT_SESSION for Windows
Terminal, TMUX, TERM_PROGRAM=vscode, SSH_TTY) and the attached terminal.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .paths import claude_dir

STATUS_LABEL = {"busy": "working", "idle": "waiting"}


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    cmd = _command(pid)                 # pid reused by another program? (a zombie has none)
    return True if cmd is None else "claude" in cmd


def _command(pid: int) -> str | None:
    """The process's command line: /proc on Linux, `ps` elsewhere (macOS); None if unknown."""
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        pass
    try:
        r = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:               # no such process
        return ""
    out = r.stdout.strip()
    return "" if out.startswith(("<defunct>", "(")) else out   # a zombie


def _environ(pid: int) -> dict[str, str]:
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return {}
    out = {}
    for item in raw.split(b"\0"):
        k, _, v = item.partition(b"=")
        if k in (b"WT_SESSION", b"TMUX", b"TERM_PROGRAM", b"SSH_TTY", b"SSH_CONNECTION",
                 b"QUIREBOOK_WEBTERM", b"TERMINAL_EMULATOR"):
            out[k.decode()] = v.decode(errors="replace")
    return out


def _tty(pid: int) -> str | None:
    try:
        t = os.readlink(f"/proc/{pid}/fd/0")
    except OSError:
        return None
    return t.removeprefix("/dev/") if t.startswith("/dev/pts") or t.startswith("/dev/tty") else None


def _ancestors(pid: int, depth: int = 6) -> list[str]:
    out = []
    for _ in range(depth):
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat.rsplit(")", 1)[1].split()[1])
            if pid <= 1:
                break
            out.append(Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace"))
        except (OSError, ValueError, IndexError):
            break
    return out


def _place(pid: int, entrypoint: str | None) -> dict:
    env, tty = _environ(pid), _tty(pid)
    # In the browser = DIRECT child of `qb serve` (it is what starts claude in the PTY). Neither
    # QUIREBOOK_WEBTERM nor any ancestor is enough: processes launched from inside inherit them too.
    if re.search(r"\b(qb|quirebook|quire|cbs) serve\b", (_ancestors(pid, depth=1) or [""])[0]):
        kind, label = "browser", "in the browser (Quirebook)"
    elif env.get("TMUX"):
        kind, label = "tmux", "in tmux"
    elif env.get("TERM_PROGRAM") == "vscode":
        kind, label = "vscode", "in the VS Code terminal"
    elif "JetBrains" in env.get("TERMINAL_EMULATOR", ""):
        kind, label = "jetbrains", "in a JetBrains IDE terminal"
    elif env.get("SSH_TTY") or env.get("SSH_CONNECTION"):
        kind, label = "ssh", "in an SSH connection"
    elif not tty:
        kind, label = "background", "in the background"
    elif env.get("WT_SESSION"):
        kind, label = "windows-terminal", "in Windows Terminal"
    elif env.get("TERM_PROGRAM"):
        kind, label = "terminal", f"in {env['TERM_PROGRAM']}"
    else:
        kind, label = "terminal", "in a terminal"
    if entrypoint and entrypoint not in ("cli",) and kind != "browser":
        label += f" ({entrypoint})"
    return {"kind": kind, "label": label, "tty": tty}


def _iso(ms) -> str | None:
    try:
        return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError, OSError):
        return None


# Sessions seen open in the registry and then gone: when we noticed (this process only).
# Closing writes the session file one last time, which would otherwise look like activity.
_seen: set[str] = set()
_closed_at: dict[str, float] = {}
CLOSED_MEMORY = 600     # seconds


def _track(current: set[str]) -> None:
    now = time.time()
    for sid in _seen - current:
        _closed_at[sid] = now
    for sid in list(_closed_at):
        if sid in current or now - _closed_at[sid] > CLOSED_MEMORY:
            del _closed_at[sid]
    _seen.clear()
    _seen.update(current)


def closed_since(session_id: str) -> float | None:
    """When the registry stopped listing this session, if it did so recently."""
    return _closed_at.get(session_id)


def live_sessions() -> dict[str, dict]:
    """session_id -> information about the process holding it open."""
    out: dict[str, dict] = {}
    for f in (claude_dir() / "sessions").glob("*.json"):
        try:
            d = json.loads(f.read_text())
            pid, sid = int(d["pid"]), d.get("sessionId")
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not sid or not _alive(pid):
            continue
        status = d.get("status")
        out[sid] = {
            "pid": pid, "status": status, "status_label": STATUS_LABEL.get(status, status or "?"),
            "status_since": _iso(d.get("statusUpdatedAt")), "started": _iso(d.get("startedAt")),
            "version": d.get("version"), "name": d.get("name"), "kind": d.get("kind"),
            **_place(pid, d.get("entrypoint")),
        }
    _track(set(out))
    return out


def live_session_ids() -> set[str]:
    return set(live_sessions())


def hang_up(pid: int, timeout: float = 6.0) -> bool:
    """Closes Claude like someone closing the terminal window (SIGHUP) and waits for it to exit."""
    try:
        os.kill(pid, signal.SIGHUP)
    except ProcessLookupError:
        return True
    end = time.time() + timeout
    while time.time() < end:
        if not _alive(pid):
            return True
        time.sleep(0.2)
    return False