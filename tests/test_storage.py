"""Trash, archive and open sessions."""
import json
import subprocess
import time
from pathlib import Path

import pytest

from conftest import SID_A, SID_B
from quirebook import live


@pytest.fixture
def fake_live(env):
    """A process that looks like Claude Code, registered as an open session on SID_A."""
    proc = subprocess.Popen(["bash", "-c", "exec -a fake-claude sleep 60"])
    for _ in range(100):                     # wait for the exec to complete
        if (live._command(proc.pid) or "").startswith("fake-claude"):
            break
        time.sleep(0.01)
    reg = env.claude / "sessions" / f"{proc.pid}.json"
    reg.write_text(json.dumps({"pid": proc.pid, "sessionId": SID_A, "status": "idle",
                               "statusUpdatedAt": 1, "startedAt": 1, "entrypoint": "cli"}))
    yield proc
    proc.kill()
    proc.wait()


def test_trash_roundtrip_keeps_summary_and_state(env, idx):
    from quirebook import trash
    from quirebook.summarizer import SummaryResult
    from quirebook.tasks import State
    st = State()
    idx.save_summary(SID_A, SummaryResult({"status": "in_progress"}, "m", 0.0, 1, 2, "2026-12-01T00:00:00+00:00", False))
    st.set_note(SID_A, "nota")
    fh = env.claude / "file-history" / SID_A
    fh.mkdir(parents=True)
    (fh / "backup").write_text("x")

    trash.move_to_trash(idx.find(SID_A), idx, st)
    assert not env.path_a.exists() and not fh.exists()
    assert [m["session_id"] for m in trash.list_trash()] == [SID_A]
    assert st.get(SID_A) == {} and idx.get_summary(SID_A) is None

    trash.restore(SID_A[:6], idx, st)
    assert env.path_a.exists() and (fh / "backup").exists()
    assert st.get(SID_A)["note"] == "nota" and idx.get_summary(SID_A) is not None
    assert trash.list_trash() == []


def test_trash_blocks_open_sessions(env, idx, fake_live):
    from quirebook import trash
    from quirebook.tasks import State
    assert SID_A in trash.live_session_ids()
    info = trash.check(idx.find(SID_A))
    assert info["blocked"]
    with pytest.raises(PermissionError):
        trash.move_to_trash(idx.find(SID_A), idx, State())
    assert env.path_a.exists()


def test_live_session_details(env, fake_live):
    from quirebook.live import live_sessions, hang_up
    w = live_sessions()[SID_A]
    assert w["status_label"] == "waiting" and w["kind"] == "background"   # no tty
    assert hang_up(w["pid"]) is True
    assert SID_A not in live_sessions()


def test_live_check_without_proc(env, fake_live, monkeypatch):
    """macOS has no /proc: the command line comes from `ps`, and a dead process is gone."""
    class NoProc(type(Path())):
        def read_bytes(self):
            raise FileNotFoundError(self)
    monkeypatch.setattr(live, "Path", NoProc)
    assert live._command(fake_live.pid).startswith("fake-claude")
    assert live._alive(fake_live.pid) is True
    fake_live.kill()
    fake_live.wait()
    assert live._command(fake_live.pid) == "" and live._alive(fake_live.pid) is False


def test_purge_deletes_for_good(env, idx):
    from quirebook import trash
    from quirebook.tasks import State
    trash.move_to_trash(idx.find(SID_B), idx, State())
    assert len(trash.purge()) == 1 and trash.list_trash() == []


def test_archive_survives_deletion_and_restores(env, idx):
    from quirebook import actions, archive
    archive.archive(idx.find(SID_A))
    assert archive.list_archive()[0]["state"] == "synced"

    with open(env.path_a, "a") as f:                     # the session moves on
        f.write(json.dumps({"type": "tag", "tag": "x", "sessionId": SID_A}) + "\n")
    assert archive.list_archive()[0]["state"] == "stale"
    assert archive.sync(idx.all(), set()) == [SID_A]

    env.path_a.unlink()                                  # simulated automatic cleanup
    idx.refresh()
    s = idx.find(SID_A)
    assert s.archive_state == "archive_only" and s.n_prompts == 2
    with pytest.raises(ValueError):
        actions.set_title(s, "no")                       # writes blocked on the copy

    archive.restore(SID_A)
    idx.refresh()
    assert env.path_a.exists() and idx.find(SID_A).archive_state == "synced"


def test_trash_carries_archive_copy(env, idx):
    from quirebook import archive, trash
    from quirebook.tasks import State
    archive.archive(idx.find(SID_A))
    idx.refresh()
    trash.move_to_trash(idx.find(SID_A), idx, State())
    idx.refresh()
    assert archive.list_archive() == []                  # does not "reappear" from the archive
    assert all(s.session_id != SID_A for s in idx.all())
    trash.restore(SID_A, idx, State())
    assert [m["session_id"] for m in archive.list_archive()] == [SID_A]


def test_auto_archive(env, idx):
    from quirebook import archive
    archive.set_auto(True, min_prompts=2)
    res = archive.auto_run(idx.all(), set())
    assert res["archived"] == [SID_A]                    # SID_B has only one prompt