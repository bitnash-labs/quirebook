"""Web API: main functions and protections (host, X-Quirebook header, files, WebSocket)."""
import pytest
from fastapi.testclient import TestClient

from conftest import SID_A

H = {"X-Quirebook": "1"}


@pytest.fixture
def client(env):
    from quirebook.web import create_app
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        yield c


def test_sessions_list_and_detail(client):
    ss = client.get("/api/sessions").json()
    assert {s["session_id"] for s in ss} >= {SID_A}
    d = client.get(f"/api/sessions/{SID_A[:6]}").json()
    assert d["n_prompts"] == 2 and "resume_command" in d and d["where"] is None


def test_foreign_host_is_rejected(env):
    from quirebook.web import create_app
    with TestClient(create_app(), base_url="http://evil.example") as c:
        assert c.get("/api/sessions").status_code == 403


def test_changes_require_x_quire_header(client):
    assert client.post(f"/api/sessions/{SID_A}/title", json={"title": "x"}).status_code == 403
    assert client.post(f"/api/sessions/{SID_A}/title", json={"title": "x"}, headers=H).status_code == 200


def test_project_file_endpoint_only_serves_context_files(env, client):
    (env.proj_a / "CLAUDE.md").write_text("# instructions")
    root = str(env.proj_a)
    ok = client.get("/api/project/file", params={"root": root, "path": str(env.proj_a / "CLAUDE.md")})
    assert ok.status_code == 200 and ok.json()["content"] == "# instructions"
    for bad in ("/etc/passwd", str(env.proj_a / ".." / ".." / "etc" / "passwd")):
        assert client.get("/api/project/file", params={"root": root, "path": bad}).status_code == 403


def test_resume_in_browser_blocked_on_copied_data(client, env):
    r = client.post("/api/terminals", json={"session_id": SID_A}, headers=H)
    assert r.status_code == 409 and "QUIREBOOK_CLAUDE_DIR" in r.json()["detail"]
    assert env.claude_calls() == []                     # no claude launched


def test_websocket_rejects_foreign_origin_and_bad_token(client):
    from starlette.websockets import WebSocketDisconnect
    token = client.get("/api/token").json()["token"]
    for origin, tok in (("http://evil.example", token), ("http://127.0.0.1:8765", "wrong")):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/term/missing?token={tok}", headers={"origin": origin}) as ws:
                ws.receive_json()


def test_new_session_command_mode_records_handoff_link(client, env):
    r = client.post("/api/new", headers=H, json={"cwd": str(env.proj_a), "name": "follow-up",
                                                 "prompt": "continue", "mode": "command",
                                                 "parent_id": SID_A})
    assert r.status_code == 200 and "--session-id" in r.json()["command"]
    links = client.get(f"/api/sessions/{SID_A}").json()["links"]["children"]
    assert links and links[0]["id"] == r.json()["session_id"]


def test_summary_endpoint_with_fake_claude(client):
    r = client.post(f"/api/sessions/{SID_A}/summary", json={"model": "haiku"}, headers=H)
    assert r.status_code == 200 and r.json()["ai_summary"]["goal"] == "Fake goal"
    tasks = client.get("/api/tasks").json()
    assert any(t["session_id"] == SID_A for t in tasks["pending"])


def test_webterm_buffer_trim_starts_at_line():
    from quirebook import webterm
    buf = "\x1b[2K" + "a" * (webterm.MAX_BUFFER - 10) + "\nwhole line\n" + "b" * 100
    out = webterm._trim(buf)
    assert len(out) <= webterm.MAX_BUFFER and out.startswith("whole line")

def test_webterm_one_tab_types_the_others_watch():
    """Phone and tablet on one terminal: the tab opened last types and sets the size; the other
    only watches until it takes control; when the writer leaves, the other one types again."""
    import fcntl
    import os
    import struct
    import termios
    import tty
    from quirebook.webterm import Term, TermManager
    master, slave = os.openpty()
    tty.setraw(slave)                       # so a single key can be read back without a newline
    try:
        m = TermManager()
        t = Term(tid="x", argv=[], cwd="/", title="t", session_id=None, proc=None, fd=master)
        size = lambda: struct.unpack("HHHH", fcntl.ioctl(master, termios.TIOCGWINSZ, b"\0" * 8))[:2]
        drain = lambda q: [q.get_nowait() for _ in range(q.qsize())]

        phone, qp = m.attach(t, "phone")
        assert m.set_size(t, phone, 50, 30) and size() == (30, 50)
        tablet, qt = m.attach(t, "tablet")
        assert t.writer == tablet
        assert m.set_size(t, tablet, 120, 40) and size() == (40, 120)
        assert not m.set_size(t, phone, 51, 30) and size() == (40, 120)     # watchers don't resize
        assert drain(qp)[-1] == {"t": "p", "writer": tablet,
                                 "tabs": [{"id": phone, "name": "phone"}, {"id": tablet, "name": "tablet"}]}
        assert not m.input(t, phone, "x") and m.input(t, tablet, "y")       # the phone's keys are dropped
        assert os.read(slave, 10) == b"y"

        assert m.take(t, phone) == (51, 30) and t.writer == phone
        assert drain(qt)[-1]["writer"] == phone
        m.detach(t, phone)                                  # the writer leaves: the tablet types again
        assert t.writer == tablet and size() == (40, 120)
        assert drain(qt)[-1]["tabs"] == [{"id": tablet, "name": "tablet"}]
        m.detach(t, tablet)
        assert t.writer is None and t.viewers == {}
    finally:
        os.close(master)
        os.close(slave)


def test_web_app_manifest(client):
    """Issue #3: the page can be installed as an app (own window and icon) from Chrome/Edge."""
    page = client.get("/").text
    assert 'rel="manifest" href="/static/manifest.webmanifest" crossorigin="use-credentials"' in page
    r = client.get("/static/manifest.webmanifest")
    assert r.status_code == 200
    m = r.json()
    assert m["display"] == "standalone" and m["start_url"] == "/"
    sizes = {i["sizes"] for i in m["icons"]}
    assert {"192x192", "512x512"} <= sizes                    # what Chrome needs to offer "Install"
    for i in m["icons"]:
        assert client.get(i["src"]).status_code == 200


def test_terminal_list_carries_claude_status(env, monkeypatch):
    """The tab bar shows which Claude is working and which is waiting: the list of terminals
    carries the status of the claude process each one runs (none once it has ended)."""
    from types import SimpleNamespace
    from quirebook import live, webterm
    from quirebook.web import create_app
    made, base = [], webterm.TermManager
    monkeypatch.setattr(webterm, "TermManager", type("Recording", (base,), {
        "__init__": lambda self: (base.__init__(self), made.append(self))[0]}))
    monkeypatch.setattr(live, "live_sessions", lambda: {
        "s1": {"pid": 4242, "status": "idle", "status_label": "waiting"}})
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        m = made[0]
        for tid, pid, code in (("a", 4242, None), ("b", 4343, None), ("c", 4242, 0)):
            m.terms[tid] = webterm.Term(tid=tid, argv=[], cwd="/", title=tid, session_id=None,
                                        proc=SimpleNamespace(pid=pid), fd=-1, exit_code=code)
        try:
            got = {t["tid"]: (t["status"], t["status_label"], t["running"]) for t in c.get("/api/terminals").json()}
        finally:
            m.terms.clear()             # fake processes: the server must not signal them on stopping
    assert got == {"a": ("idle", "waiting", True), "b": (None, None, True), "c": (None, None, False)}
