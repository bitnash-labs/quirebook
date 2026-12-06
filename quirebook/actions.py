"""Session actions: title, tag, creation, resume, templates.

The title and tag are changed by APPENDING a line to the end of the .jsonl file, exactly
as Claude Code does with /rename: the file is never rewritten and Claude reads the most
recent title from the tail of the file.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .parser import SessionSummary
from .paths import config_dir

LIVE_SECONDS = 120


def is_probably_live(s: SessionSummary, live: set[str] | None = None) -> bool:
    """Open according to Claude Code's process registry, or file written in the last
    two minutes (sessions started in ways the registry does not see). A session the
    registry has just stopped listing is closed: its last write was the closing one."""
    from .live import closed_since
    from .trash import live_session_ids
    if s.session_id in (live_session_ids() if live is None else live):
        return True
    try:
        mtime = Path(s.path).stat().st_mtime
    except FileNotFoundError:
        return False
    closed = closed_since(s.session_id)
    if closed is not None and mtime <= closed:
        return False
    return time.time() - mtime < LIVE_SECONDS


ONLY_ARCHIVED = ("This session exists only in the archive (the original has been deleted): "
                 "restore it with 'qb archive restore <id>'.")


def require_real_data() -> None:
    """With QUIREBOOK_CLAUDE_DIR, Quirebook reads a copy of the data, but `claude` always uses ~/.claude:
    resuming a session would act on the real one. In that case we don't do it."""
    if os.environ.get("QUIREBOOK_CLAUDE_DIR") or os.environ.get("CBS_CLAUDE_DIR"):
        raise RuntimeError("QUIREBOOK_CLAUDE_DIR is set: Quirebook is reading a copy of the data, but Claude "
                           "Code would resume the real session in ~/.claude. Operation blocked.")


def require_original(s: SessionSummary) -> None:
    if s.archive_state == "archive_only":
        raise ValueError(ONLY_ARCHIVED)


def _append_record(path: str, record: dict) -> None:
    p = Path(path)
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    with open(p, "rb+") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":   # the last line is not terminated
                line = "\n" + line
    with open(p, "a", encoding="utf-8") as f:
        f.write(line)


def set_title(s: SessionSummary, title: str) -> None:
    require_original(s)
    title = title.strip()
    if not title:
        raise ValueError("The title cannot be empty")
    _append_record(s.path, {"type": "custom-title", "customTitle": title,
                            "sessionId": s.session_id})


def set_tag(s: SessionSummary, tag: str) -> None:
    """Set the session's tag ('' removes it)."""
    require_original(s)
    _append_record(s.path, {"type": "tag", "tag": tag.strip(), "sessionId": s.session_id})


# --- creation and resume ------------------------------------------------------

@dataclass
class NewSession:
    cwd: str
    name: str | None = None
    prompt: str | None = None
    append_system_prompt: str | None = None
    model: str | None = None
    permission_mode: str | None = None
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def args(self, mode: str) -> list[str]:
        cmd = ["claude", "--session-id", self.session_id]
        if self.name:
            cmd += ["-n", self.name]
        if self.model:
            cmd += ["--model", self.model]
        if self.permission_mode:
            cmd += ["--permission-mode", self.permission_mode]
        if self.append_system_prompt:
            cmd += ["--append-system-prompt", self.append_system_prompt]
        if mode == "bg":
            cmd.append("--bg")
        elif mode == "print":
            cmd.append("-p")
        if self.prompt:
            cmd.append(self.prompt)
        return cmd

    def shell_command(self, mode: str = "interactive") -> str:
        return f"cd {shlex.quote(self.cwd)} && {shlex.join(self.args(mode))}"


def claude_bin() -> str:
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("The 'claude' command is not in PATH")
    return exe


def start_session(ns: NewSession, mode: str) -> subprocess.CompletedProcess | None:
    """mode: 'interactive' (opens Claude here), 'bg' (in the background), 'print' (-p, waits)."""
    cwd = Path(ns.cwd).expanduser().resolve()
    if not cwd.is_dir():
        raise FileNotFoundError(f"The folder {cwd} does not exist")
    ns.cwd = str(cwd)
    if mode in ("bg", "print") and not ns.prompt:
        raise ValueError(f"The '{mode}' mode requires an initial prompt")
    args = ns.args(mode)
    args[0] = claude_bin()
    if mode == "interactive":
        os.chdir(cwd)
        os.execv(args[0], args)       # replaces the process: does not return
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                          timeout=None if mode == "print" else 120)


def resume_args(s: SessionSummary, fork: bool = False, remote: bool = False) -> list[str]:
    """remote: also reachable from claude.ai/code and the Claude app (Remote Control)."""
    args = ["claude", "--resume", s.session_id]
    if fork:
        args.append("--fork-session")
    if remote:
        args += ["--remote-control", (s.title or s.session_id[:8])[:60]]
    return args


def resume_command(s: SessionSummary, fork: bool = False, remote: bool = False) -> str:
    cd = f"cd {shlex.quote(s.cwd)} && " if s.cwd else ""
    return cd + shlex.join(resume_args(s, fork, remote))


def resume(s: SessionSummary, fork: bool = False, remote: bool = False) -> None:
    require_original(s)
    require_real_data()
    if s.cwd and Path(s.cwd).is_dir():
        os.chdir(s.cwd)
    args = resume_args(s, fork, remote)
    args[0] = claude_bin()
    os.execv(args[0], args)


# --- templates ----------------------------------------------------------------

def templates_path() -> Path:
    return config_dir() / "templates.json"


def load_templates() -> dict[str, dict]:
    p = templates_path()
    return json.loads(p.read_text()) if p.exists() else {}


def save_template(key: str, tpl: dict) -> None:
    data = load_templates()
    data[key] = {k: v for k, v in tpl.items() if v}
    templates_path().write_text(json.dumps(data, indent=2, ensure_ascii=False))


def delete_template(key: str) -> None:
    data = load_templates()
    data.pop(key, None)
    templates_path().write_text(json.dumps(data, indent=2, ensure_ascii=False))


def from_template(key: str, **overrides) -> NewSession:
    """Create a NewSession from a template. In the name and prompt, {date} and {time}
    are replaced with the current date and time."""
    tpl = load_templates().get(key)
    if tpl is None:
        raise LookupError(f"Template '{key}' not found")
    now = datetime.now()
    fill = {"date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M")}
    vals = {**tpl, **{k: v for k, v in overrides.items() if v}}
    for k in ("name", "prompt"):
        if vals.get(k):
            vals[k] = vals[k].format_map(_Default(fill))
    vals.setdefault("cwd", os.getcwd())
    return NewSession(**{k: v for k, v in vals.items()
                         if k in NewSession.__dataclass_fields__})


class _Default(dict):
    def __missing__(self, key):  # leave unknown placeholders unchanged
        return "{" + key + "}"