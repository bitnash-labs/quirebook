"""Terminals in the browser: Claude Code in a pseudo-terminal, shown with xterm.js.

Each terminal is a `claude` process attached to a PTY. The server reads the output and
sends it over WebSocket to all connected tabs; what you type in the browser goes
into the PTY. If you close the tab the process keeps running: reopening it you find the
session again (the last ~512 KB of output are sent back). The process ends when you exit
Claude, when you press "Close" or when the server stops.

Security: only `claude` commands built by the server are started (never arbitrary commands
from the browser); the WebSocket only accepts connections from the Quirebook page (Origin
check) and with the token generated each time the server starts.
"""
from __future__ import annotations

import asyncio
import codecs
import fcntl
import os
import secrets
import signal
import struct
import subprocess
import termios
import time
import uuid
from dataclasses import dataclass, field

MAX_BUFFER = 512 * 1024


@dataclass
class Term:
    tid: str
    argv: list[str]
    cwd: str
    title: str
    session_id: str | None
    proc: subprocess.Popen
    fd: int
    started: float = field(default_factory=time.time)
    buffer: str = ""
    exit_code: int | None = None
    baseline: dict | None = None        # session totals at the time of opening
    # One entry per connected tab: {"name", "q" (its asyncio.Queue), "size" (cols, rows)}. Every tab
    # sees the output; only the writer types, and the terminal takes the writer's size.
    viewers: dict = field(default_factory=dict)
    writer: str | None = None
    decoder: codecs.IncrementalDecoder = field(
        default_factory=lambda: codecs.getincrementaldecoder("utf-8")(errors="replace"))

    def info(self) -> dict:
        return {"tid": self.tid, "title": self.title, "session_id": self.session_id,
                "cwd": self.cwd, "started": self.started, "running": self.exit_code is None,
                "exit_code": self.exit_code, "clients": len(self.viewers)}


class TermManager:
    def __init__(self):
        self.terms: dict[str, Term] = {}
        self.token = secrets.token_urlsafe(24)
        self.loop: asyncio.AbstractEventLoop | None = None   # set when the server starts

    # --- lifecycle -----------------------------------------------------------------
    def spawn(self, argv: list[str], cwd: str, title: str, session_id: str | None,
              cols: int = 120, rows: int = 32) -> Term:
        master, slave = os.openpty()
        _set_size(master, cols, rows)
        env = {**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor",
               "QUIREBOOK_WEBTERM": "1"}           # so live.py recognises browser terminals
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=slave, stdout=slave, stderr=slave,
                                start_new_session=True, close_fds=True)
        os.close(slave)
        os.set_blocking(master, False)
        t = Term(tid=uuid.uuid4().hex, argv=argv, cwd=cwd, title=title,
                 session_id=session_id, proc=proc, fd=master)
        self.terms[t.tid] = t
        # Synchronous endpoints run in a thread: the reader must be registered on the main loop.
        self.loop.call_soon_threadsafe(self.loop.add_reader, master, self._on_output, t)
        return t

    def _on_output(self, t: Term) -> None:
        try:
            data = os.read(t.fd, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:                        # the process closed the terminal
            self._finish(t)
            return
        text = t.decoder.decode(data)
        if text:
            t.buffer = _trim(t.buffer + text)
            self._broadcast(t, {"t": "o", "d": text})

    def _finish(self, t: Term) -> None:
        try:
            self.loop.remove_reader(t.fd)
        except (ValueError, OSError):
            pass
        try:
            os.close(t.fd)
        except OSError:
            pass
        try:
            t.exit_code = t.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            t.exit_code = -1
        self._broadcast(t, {"t": "x", "code": t.exit_code})

    def _broadcast(self, t: Term, msg: dict) -> None:
        for v in list(t.viewers.values()):
            v["q"].put_nowait(msg)           # ordering is guaranteed by each tab's queue

    # --- several tabs on one terminal: one writes, the others watch ----------------------
    # Two devices typing into the same prompt would mix their keys, and two screen sizes would
    # make Claude redraw for whichever resized last. The tab opened last writes; another one
    # takes over with "take", and when the writer leaves, the most recent of the others writes.
    def attach(self, t: Term, name: str) -> tuple[str, asyncio.Queue]:
        cid = uuid.uuid4().hex[:8]
        q: asyncio.Queue = asyncio.Queue()
        t.viewers[cid] = {"name": name, "q": q, "size": None}
        t.writer = cid
        self._presence(t)
        return cid, q

    def detach(self, t: Term, cid: str) -> None:
        if t.viewers.pop(cid, None) is None:
            return
        if t.writer == cid:
            t.writer = next(reversed(t.viewers), None)          # the most recent of the others
            size = t.viewers[t.writer]["size"] if t.writer else None
            if size:
                self.resize(t, *size)
        self._presence(t)

    def take(self, t: Term, cid: str) -> tuple[int, int] | None:
        """This tab writes from now on: returns its size, for the redraw."""
        if cid not in t.viewers:
            return None
        t.writer = cid
        self._presence(t)
        return t.viewers[cid]["size"]

    def set_size(self, t: Term, cid: str, cols: int, rows: int) -> bool:
        """Remembers a tab's size; only the writer's is applied. True if applied."""
        if cid in t.viewers:
            t.viewers[cid]["size"] = (cols, rows)
        if t.writer == cid:
            self.resize(t, cols, rows)
            return True
        return False

    def input(self, t: Term, cid: str, data: str) -> bool:
        if t.writer != cid:
            return False                     # watching only: the keys are dropped
        self.write(t, data)
        return True

    def _presence(self, t: Term) -> None:
        self._broadcast(t, {"t": "p", "writer": t.writer,
                            "tabs": [{"id": k, "name": v["name"]} for k, v in t.viewers.items()]})

    def write(self, t: Term, data: str) -> None:
        if t.exit_code is None:
            try:
                os.write(t.fd, data.encode())
            except OSError:
                pass

    def resize(self, t: Term, cols: int, rows: int) -> None:
        if t.exit_code is None and 10 <= cols <= 500 and 5 <= rows <= 300:
            _set_size(t.fd, cols, rows)

    async def redraw(self, t: Term, cols: int, rows: int) -> None:
        """When returning to a page Claude doesn't know it needs to redraw (the size is the
        same): we change the height for a moment, so it receives two SIGWINCH and redraws."""
        if t.exit_code is None and 10 <= cols <= 500 and 6 <= rows <= 300:
            _set_size(t.fd, cols, rows - 1)
            await asyncio.sleep(0.15)
            if t.exit_code is None:
                _set_size(t.fd, cols, rows)

    def close(self, t: Term) -> None:
        """Closes Claude as if someone closed the terminal window (SIGHUP)."""
        if t.exit_code is None:
            try:
                os.killpg(t.proc.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass

    def forget(self, tid: str) -> None:
        t = self.terms.get(tid)
        if t and t.exit_code is not None:
            del self.terms[tid]

    def shutdown(self) -> None:
        for t in self.terms.values():
            self.close(t)

    def for_session(self, session_id: str) -> Term | None:
        for t in self.terms.values():
            if t.session_id == session_id and t.exit_code is None:
                return t
        return None


def _trim(buf: str) -> str:
    """Keeps the last MAX_BUFFER characters, cutting at the start of a line, so the
    replay doesn't begin in the middle of a control sequence."""
    if len(buf) <= MAX_BUFFER:
        return buf
    cut = len(buf) - MAX_BUFFER
    nl = buf.find("\n", cut)
    return buf[nl + 1:] if nl != -1 else buf[cut:]


def _set_size(fd: int, cols: int, rows: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))