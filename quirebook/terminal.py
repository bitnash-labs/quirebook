"""Opening Claude Code in a new terminal window/tab.

The command never goes through a hand-built shell line: we write a launch script
with every argument quoted (shlex) and ask the terminal to run that.
This way prompts containing quotes, newlines or ';' cannot break or alter the command.

Supported: WSL with Windows Terminal (wt.exe), GNOME Terminal, Konsole,
x-terminal-emulator, macOS Terminal.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .paths import cache_dir


def _launch_dir() -> Path:
    d = cache_dir() / "launch"
    d.mkdir(exist_ok=True)
    for f in d.glob("*.sh"):                 # clean up old scripts
        if time.time() - f.stat().st_mtime > 86400:
            f.unlink(missing_ok=True)
    return d


def detect() -> str | None:
    if os.environ.get("WSL_DISTRO_NAME") and shutil.which("wt.exe"):
        return "windows-terminal"
    if sys.platform == "darwin":
        return "macos-terminal"
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return None
    for name in ("gnome-terminal", "konsole", "x-terminal-emulator"):
        if shutil.which(name):
            return name
    return None


def _script(cwd: str, argv: list[str]) -> Path:
    shell = os.environ.get("SHELL") or "/bin/bash"
    body = (
        "#!/bin/sh\n"
        f"cd {shlex.quote(cwd)} || {{ echo {shlex.quote('Folder not found: ' + cwd)}; sleep 5; exit 1; }}\n"
        f"{shlex.join(argv)}\n"
        f"exec {shlex.quote(shell)} -l\n"     # once Claude exits, a shell stays open in the folder
    )
    p = _launch_dir() / f"{uuid.uuid4()}.sh"
    p.write_text(body)
    p.chmod(0o700)
    return p


def open_terminal(cwd: str, argv: list[str], title: str = "Claude") -> str:
    """Opens a terminal in the cwd folder and runs argv. Returns the terminal name."""
    kind = detect()
    if not kind:
        raise RuntimeError("No graphical terminal available: copy the command and paste it yourself")
    if not Path(cwd).is_dir():
        raise FileNotFoundError(f"The folder {cwd} does not exist")
    script = _script(cwd, argv)
    title = "".join(c for c in title if c not in ";\n\r\"'")[:60] or "Claude"
    if kind == "windows-terminal":
        # ';' separates wt.exe commands: the title and paths don't contain it (filtered above,
        # and the script is in a folder of ours).
        cmd = ["wt.exe", "-w", "0", "nt", "--title", title,
               "wsl.exe", "-d", os.environ["WSL_DISTRO_NAME"], "-e", "sh", str(script)]
    elif kind == "macos-terminal":
        cmd = ["open", "-a", "Terminal", str(script)]
    elif kind == "gnome-terminal":
        cmd = ["gnome-terminal", "--title", title, "--", "sh", str(script)]
    elif kind == "konsole":
        cmd = ["konsole", "-e", "sh", str(script)]
    else:
        cmd = ["x-terminal-emulator", "-e", "sh", str(script)]
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return kind