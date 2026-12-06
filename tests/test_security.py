"""Hardening: untrusted cards, secrets in shared text, headers, local-only settings, permissions."""
import json
import stat

from fastapi.testclient import TestClient

from quirebook import knowledge, safe

H = {"X-Quirebook": "1"}


def test_cards_from_a_repository_are_sanitised(tmp_path):
    d = tmp_path / ".quirebook" / "sessions"
    d.mkdir(parents=True)
    (d / "evil.json").write_text(json.dumps({"session_id": 'x" onclick="alert(1)', "title": "a"}))
    (d / "ok.json").write_text(json.dumps({
        "session_id": "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0", "status": "<script>",
        "title": {"nested": 1}, "open_steps": ["step", {"x": 1}], "cost_usd": "abc",
        "machine": {"id": "m1", "name": "<b>box</b>"}, "parent": {"session_id": "../../etc", "kind": "fork"}}))
    (d / "junk.json").write_text("[1, 2]")
    cs = knowledge.cards(tmp_path)
    assert [c["session_id"] for c in cs] == ["0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"]
    c = cs[0]
    assert c["status"] is None and c["title"] is None and c["open_steps"] == ["step"]
    assert c["cost_usd"] is None and c["parent"] is None
    assert c["machine"]["name"] == "<b>box</b>"          # plain text: the page escapes it


def test_secrets_are_scrubbed():
    s = ("use sk-ant-api03-" + "a" * 40 + " and ghp_" + "b" * 36 + " key AKIAABCDEFGHIJKLMNOP; "
         "password=hunter22 token: 'abcd1234' -----BEGIN OPENSSH PRIVATE KEY-----\nxyz\n-----END OPENSSH PRIVATE KEY-----")
    out = safe.scrub({"summary": s, "open_steps": [s], "n": 3})
    for secret in ("sk-ant", "ghp_", "AKIA", "hunter22", "abcd1234", "xyz"):
        assert secret not in json.dumps(out), secret
    assert "password=[redacted]" in out["summary"] and out["n"] == 3
    assert safe.scrub("a normal sentence about tokens and keys") == "a normal sentence about tokens and keys"


def test_security_headers_and_local_only_templates(env):
    from quirebook.web import create_app
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        for path in ("/", "/api/sessions", "/static/icon.svg"):
            h = c.get(path).headers
            assert h["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in h["content-security-policy"]
            assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer"
        assert c.get("/api/sessions").headers["cache-control"] == "no-store"
        assert c.get("/api/sessions", headers={"host": "evil.example"}).headers["x-frame-options"] == "DENY"
    from quirebook import remote
    remote.allow_host("box.test")
    key = remote.key()
    with TestClient(create_app(remote_mode=True), base_url="http://box.test:8765", client=("10.0.0.5", 5000)) as c:
        r = c.post("/api/team-templates", json={"dirs": []}, headers={**H, "Authorization": f"Bearer {key}"})
        assert r.status_code == 403


def test_data_folders_are_private(tmp_path, monkeypatch):
    from quirebook import paths
    old = tmp_path / "claudebooksession"
    old.mkdir(mode=0o755)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(paths, "_old_server_running", lambda: False)
    d = paths.data_dir()
    assert stat.S_IMODE(d.stat().st_mode) == 0o700
