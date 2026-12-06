"""Isolated test environment: fake Claude data, temporary folders, no real `claude`.

Each test has:
  - a fake ~/.claude folder (QUIREBOOK_CLAUDE_DIR) with synthetic sessions;
  - qb cache, configuration and data in temporary folders (XDG_*);
  - a FAKE `claude` executable at the head of PATH: it records its arguments in claude-calls.log
    and, with -p, replies with a JSON summary. The real Claude Code cannot start.
  - no graphical terminal (terminal.detect → None).
"""
from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

FAKE_CLAUDE = r"""#!/usr/bin/env python3
import json, os, sys
with open(os.environ["QUIREBOOK_TEST_CALLS"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
if "-p" in sys.argv:
    sys.stdin.read()
    print(json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.001,
        "modelUsage": {"claude-haiku-test": {}},
        "structured_output": {"title": "Fake title", "goal": "Fake goal",
            "summary": "Fake summary.", "status": "in_progress", "outcome": "Fake outcome",
            "next_steps": ["First step", "Second step"], "open_questions": ["Question?"],
            "topics": ["test"]}}))
"""

SID_A = "aaaaaaaa-1111-2222-3333-444444444444"
SID_B = "bbbbbbbb-1111-2222-3333-444444444444"


def ts(minutes_ago: float = 0) -> str:
    t = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def session_lines(sid: str, cwd: str, prompts: list[str], minutes_ago: float = 60,
                  edits: list[str] = (), extra: list[dict] = ()) -> list[str]:
    """A plausible session: human prompts, replies with usage, tools, metadata records."""
    lines = [{"type": "mode", "mode": "normal", "sessionId": sid},
             {"type": "api-request-blob", "sessionId": sid, "message": {"content": "x" * 5000}}]
    for i, p in enumerate(prompts):
        t = ts(minutes_ago - i)
        lines.append({"type": "user", "message": {"role": "user", "content": p}, "origin": {"kind": "human"},
                      "cwd": cwd, "timestamp": t, "sessionId": sid, "gitBranch": "main", "version": "9.9.9"})
        lines.append({"type": "user", "message": {"role": "user", "content": "<system-reminder>x</system-reminder>"},
                      "isMeta": True, "cwd": cwd, "timestamp": t, "sessionId": sid})
        content = [{"type": "text", "text": f"Reply {i}"}]
        content += [{"type": "tool_use", "name": "Edit", "input": {"file_path": f}} for f in edits]
        usage = {"input_tokens": 10, "output_tokens": 100, "cache_read_input_tokens": 1000,
                 "cache_creation_input_tokens": 500}
        # the same API message split across two lines: it must be counted once
        lines.append({"type": "assistant", "message": {"id": f"msg_{sid[:4]}_{i}", "model": "claude-test",
                      "content": content[:1], "usage": usage}, "cwd": cwd, "timestamp": t, "sessionId": sid})
        lines.append({"type": "assistant", "message": {"id": f"msg_{sid[:4]}_{i}", "model": "claude-test",
                      "content": content[1:], "usage": usage}, "cwd": cwd, "timestamp": t, "sessionId": sid})
    lines.append({"type": "ai-title", "aiTitle": f"AI title {sid[:4]}", "sessionId": sid})
    lines.append({"type": "cost-state", "sessionId": sid, "totalCostUSD": 1.25, "totalLinesAdded": 3})
    lines.extend(extra)
    return [json.dumps(x) for x in lines]


@pytest.fixture
def env(tmp_path, monkeypatch):
    claude = tmp_path / "claude-home"
    work = tmp_path / "work"
    proj_a = work / "app"
    proj_b = work / "lib"
    for d in (claude / "projects", claude / "sessions", proj_a, proj_b):
        d.mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "claude"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    calls = tmp_path / "claude-calls.log"

    monkeypatch.setenv("QUIREBOOK_CLAUDE_DIR", str(claude))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("QUIREBOOK_TEST_CALLS", str(calls))
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("HOME", str(tmp_path))             # the test projects live "in the home"

    from quirebook import terminal
    monkeypatch.setattr(terminal, "detect", lambda: None)

    from quirebook.paths import encode_cwd
    def add_session(sid, cwd, prompts, **kw):
        d = claude / "projects" / encode_cwd(cwd)
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{sid}.jsonl"
        p.write_text("\n".join(session_lines(sid, str(cwd), prompts, **kw)) + "\n")
        return p

    path_a = add_session(SID_A, proj_a, ["Fix the login", "Add the tests"],
                         edits=[str(proj_a / "auth.py")])
    path_b = add_session(SID_B, proj_b, ["Publish the library"], minutes_ago=3 * 24 * 60)

    class Env:
        pass
    e = Env()
    e.tmp, e.claude, e.work, e.proj_a, e.proj_b = tmp_path, claude, work, proj_a, proj_b
    e.path_a, e.path_b, e.calls, e.add_session = path_a, path_b, calls, add_session
    e.claude_calls = lambda: [json.loads(l) for l in calls.read_text().splitlines()] if calls.exists() else []
    return e


@pytest.fixture
def idx(env):
    from quirebook.index import Index
    i = Index()
    i.refresh()
    return i