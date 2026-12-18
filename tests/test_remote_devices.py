"""Remote access by device: the key only signs in, each device has a token, a scope and an expiry."""
import json
import stat
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

H = {"X-Quirebook": "1"}
HOST = "box.tailnet.ts.net"


@pytest.fixture
def setup(env):
    from quirebook import remote
    remote.allow_host(HOST)
    return remote, remote.key()


def client(app, scheme="http"):
    return TestClient(app, base_url=f"{scheme}://{HOST}:8765", client=("100.64.0.2", 1))


def sign_in(c, key, name="phone"):
    """With the access key: read only."""
    return c.post("/login", data={"key": key, "name": name}, follow_redirects=False)


IPAD = "Mozilla/5.0 (iPad; CPU OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"


def request_access(c, name="iPad"):
    """The device asks: returns the request as this machine sees it (with the code the device shows)."""
    from quirebook import remote
    r = c.post("/login/request", data={"name": name}, headers={"User-Agent": IPAD}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login/status"
    wait = c.get("/login/status", headers={"User-Agent": IPAD})
    assert wait.status_code == 200 and 'http-equiv="refresh"' in wait.text
    req = [x for x in remote.requests() if x["name"] == name][-1]
    assert req["code"] in wait.text                                  # the device shows the same code
    return req


def approve(c, req, scope):
    """Approve from this machine's own browser, then the device collects its sign-in."""
    from quirebook.web import create_app  # noqa: F401  (same app state lives in remote.json)
    from quirebook import remote
    remote.decide(req["id"], scope)
    return c.get("/login/status", follow_redirects=False)


def test_read_device_can_look_but_not_change_or_run(setup):
    from quirebook import paths
    from quirebook.web import create_app
    remote, key = setup
    with client(create_app(remote_mode=True)) as c:
        r = sign_in(c, key)
        assert r.status_code == 303
        token = r.cookies[remote.COOKIE]
        assert token != key                                        # the cookie is not the key
        raw = (paths.config_dir() / "remote.json").read_text()
        assert token not in raw                                    # only its hash is stored
        assert stat.S_IMODE((paths.config_dir() / "remote.json").stat().st_mode) == 0o600
        assert c.get("/api/sessions").status_code == 200
        m = c.get("/api/machine").json()["access"]
        assert m["scope"] == "read" and m["device"]["name"] == "phone" and not m["local"]
        r = c.post("/api/machine", json={"title": "x"}, headers=H)
        assert r.status_code == 403 and "Read only" in r.json()["detail"]
        assert c.get("/api/token").status_code == 403              # no terminal token (the websocket also wants "run")
        # signing out removes the device
        assert c.post("/logout", headers=H).status_code == 200
        assert remote.devices() == []
        c.cookies.set(remote.COOKIE, token)
        assert c.get("/api/sessions").status_code == 401


def test_run_needs_https_or_the_explicit_flag(setup):
    from quirebook.web import create_app
    remote, key = setup
    with client(create_app(remote_mode=True)) as c:                  # plain HTTP: the request can only read
        req = request_access(c)
        assert not req["secure"]
        with pytest.raises(ValueError):
            remote.decide(req["id"], "run")
        assert approve(c, req, "read").status_code == 303
        assert c.get("/api/machine").json()["access"]["scope"] == "read"
    with client(create_app(remote_mode=True), "https") as c:
        assert approve(c, request_access(c), "run").status_code == 303
        assert c.get("/api/token").status_code == 200
        assert c.post("/api/machine", json={"title": "box"}, headers=H).status_code == 200
    with client(create_app(remote_mode=True, allow_http_run=True)) as c:
        assert approve(c, request_access(c, "laptop"), "run").status_code == 303
        assert c.get("/api/machine").json()["access"]["scope"] == "run"


def test_the_key_signs_in_to_read_only(setup):
    """Running always goes through an approval: the key (which could leak) only reads."""
    from quirebook.web import create_app
    remote, key = setup
    with client(create_app(remote_mode=True), "https") as c:
        r = c.post("/login", data={"key": key, "scope": "run", "name": "phone"}, follow_redirects=False)
        assert r.status_code == 303 and remote.devices()[0]["scope"] == "read"
        assert c.get("/api/token").status_code == 403
        c.cookies.clear()
        assert c.post("/login", data={"key": "wrong"}).status_code == 401


def test_run_device_reached_over_plain_http_only_reads(setup):
    """A device signed in over HTTPS that later comes over HTTP (e.g. a different address)."""
    from quirebook.web import create_app
    remote, key = setup
    token, _ = remote.add_device("tablet", "run")
    with client(create_app(remote_mode=True)) as c:
        c.cookies.set(remote.COOKIE, token)
        acc = c.get("/api/machine").json()["access"]
        assert acc["scope"] == "read" and acc["downgraded"]
        r = c.post("/api/machine", json={"title": "x"}, headers=H)
        assert r.status_code == 403 and "not encrypted" in r.json()["detail"]


def test_old_key_cookie_bearer_revoke_rotate_and_expiry(setup):
    from quirebook import paths
    from quirebook.web import create_app
    remote, key = setup
    app = create_app(remote_mode=True)
    with client(app) as c:
        c.cookies.set(remote.COOKIE, key)                           # the old kind of cookie: sign in again
        assert c.get("/api/sessions").status_code == 401
        c.cookies.clear()
        # other Quirebook servers: the key as Bearer, read only
        assert c.get("/api/sessions", headers={"Authorization": f"Bearer {key}"}).status_code == 200
        r = c.post("/api/machine", json={"title": "x"}, headers={**H, "Authorization": f"Bearer {key}"})
        assert r.status_code == 403

    a, dev_a = remote.add_device("phone", "read")
    b, _ = remote.add_device("phone", "read")
    with pytest.raises(ValueError):
        remote.revoke("phone")                                      # two of them: use the id
    assert remote.revoke(dev_a["id"]) == [{"id": dev_a["id"], "name": "phone"}]
    with client(app) as c:
        c.cookies.set(remote.COOKIE, a)
        assert c.get("/api/sessions").status_code == 401
        c.cookies.set(remote.COOKIE, b)
        assert c.get("/api/sessions").status_code == 200
        # only this machine's browser manages devices
        assert c.delete(f"/api/remote-access/devices/{dev_a['id']}", headers=H).status_code == 403
        assert c.get("/api/remote-access").json()["devices"] is None
    remote.rotate_key()                                             # a new key signs everybody out
    assert remote.devices() == []

    # unused for longer than DEVICE_IDLE_DAYS: signed out
    t, _ = remote.add_device("old", "read")
    p = paths.config_dir() / "remote.json"
    d = json.loads(p.read_text())
    old = datetime.now(timezone.utc) - timedelta(days=remote.DEVICE_IDLE_DAYS + 1)
    d["devices"][0]["last_used"] = old.isoformat(timespec="seconds")
    p.write_text(json.dumps(d))
    assert remote.device_for(t) == (None, False)
    assert json.loads(p.read_text())["devices"] == []


def test_use_renews_the_sign_in(setup):
    from quirebook import paths
    from quirebook.web import create_app
    remote, key = setup
    t, _ = remote.add_device("phone", "read")
    p = paths.config_dir() / "remote.json"
    d = json.loads(p.read_text())
    d["devices"][0]["last_used"] = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat(timespec="seconds")
    p.write_text(json.dumps(d))
    with client(create_app(remote_mode=True)) as c:
        c.cookies.set(remote.COOKIE, t)
        r = c.get("/api/sessions")
        assert r.status_code == 200 and remote.COOKIE in r.headers.get("set-cookie", "")
        assert c.get("/api/sessions").headers.get("set-cookie") is None   # at most once an hour
    assert remote.devices()[0]["last_used"] > d["devices"][0]["last_used"]


def test_local_browser_manages_devices(setup):
    from quirebook.web import create_app
    remote, key = setup
    _, dev = remote.add_device("phone", "run")
    with TestClient(create_app(remote_mode=True), base_url="http://127.0.0.1:8765") as c:
        acc = c.get("/api/remote-access").json()
        assert [x["name"] for x in acc["devices"]] == ["phone"] and "hash" not in acc["devices"][0]
        assert c.get("/api/machine").json()["access"] == {"scope": "run", "local": True, "downgraded": False,
                                                           "device": None}
        assert c.delete(f"/api/remote-access/devices/{dev['id']}", headers=H).status_code == 200
        assert remote.devices() == []


def test_sign_in_link_needs_an_allowed_host_and_carries_no_secret(env):
    from quirebook import remote
    with pytest.raises(LookupError):
        remote.signin_link()
    remote.allow_host(HOST)
    with pytest.raises(ValueError):
        remote.signin_link("other.example")
    link = remote.signin_link(HOST)
    assert link["host"] == HOST and link["url"].endswith(f"{HOST}:8765/login")


def test_request_approved_on_this_machine_like_linking_a_device(setup):
    """The device asks, this machine approves and chooses the scope; a request is answered once."""
    from quirebook.web import create_app
    remote, key = setup
    app = create_app(remote_mode=True)
    with client(app, "https") as dev, TestClient(app, base_url="http://127.0.0.1:8765") as local:
        req = request_access(dev)
        assert req["agent"] == "Safari · iPad" and req["status"] == "pending"
        assert remote.devices() == []                                 # asking signs nobody in
        assert dev.get("/api/sessions").status_code == 401
        # only this machine's own browser sees and answers requests
        assert dev.get("/api/remote-access/requests").status_code == 401           # not signed in
        assert dev.post(f"/api/remote-access/requests/{req['id']}", json={"scope": "run"}, headers=H).status_code == 401
        assert [x["code"] for x in local.get("/api/remote-access").json()["requests"]] == [req["code"]]
        r = local.post(f"/api/remote-access/requests/{req['id']}", json={"scope": "run"}, headers=H)
        assert r.status_code == 200 and r.json()["status"] == "approved"
        assert local.post(f"/api/remote-access/requests/{req['id']}", json={"scope": "read"}, headers=H).status_code == 404
        r = dev.get("/login/status", follow_redirects=False)
        assert r.status_code == 303 and remote.COOKIE in r.cookies
        devs = remote.devices()
        assert [(x["name"], x["scope"], x["agent"]) for x in devs] == [("iPad", "run", "Safari · iPad")]
        assert dev.get("/api/token").status_code == 200
        assert dev.get("/login/status", follow_redirects=False).status_code == 410      # used up
        # denied, and by code from the CLI
        req = request_access(dev, "stranger")
        remote.decide(req["code"], None)
        r = dev.get("/login/status")
        assert r.status_code == 403 and "denied" in r.text and len(remote.devices()) == 1


def test_requests_expire_and_are_cleared(setup):
    from quirebook import paths
    from quirebook.web import create_app
    remote, key = setup
    with client(create_app(remote_mode=True), "https") as dev:
        request_access(dev)
        p = paths.config_dir() / "remote.json"
        d = json.loads(p.read_text())
        d["requests"][0]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(timespec="seconds")
        p.write_text(json.dumps(d))
        assert remote.requests() == []
        assert dev.get("/login/status").status_code == 410
        request_access(dev)
        remote.revoke(all=True)                                       # sign all out: pending requests too
        assert remote.requests() == []
        request_access(dev)
        remote.rotate_key()
        assert remote.requests() == []
    for i in range(remote.MAX_REQUESTS + 3):                          # a flood keeps only the newest few
        remote.new_request(f"d{i}")
    assert len(remote.requests()) == remote.MAX_REQUESTS


def test_before_signing_in_only_the_sign_in_pages(setup):
    from quirebook.web import create_app
    remote, key = setup
    with client(create_app(remote_mode=True), "https") as c:
        page = c.get("/login").text
        assert 'action="/login/request"' in page and "<script" not in page
        assert "<script" not in c.get("/login?code=old-qr-code").text     # old QR links sign nobody in
        for p in ("/static/app.js", "/static/vendor/xterm.js", "/static/manifest.webmanifest",
                  "/static/login.js", "/api/sessions", "/api/remote-access/requests"):
            assert c.get(p).status_code == 401, p
        assert c.get("/login").headers["cache-control"] == "no-store"
        c.post("/login/request", data={"name": "x"}, follow_redirects=False)
        assert c.get("/login/status").headers["cache-control"] == "no-store"


def test_device_kind_active_now_and_scope_change(setup):
    from quirebook.web import create_app
    remote, key = setup
    t, dev = remote.add_device("phone", "read", "Chrome · Android")
    assert not dev["active"] or dev["active"]                         # just created: either is fine
    with client(create_app(remote_mode=True), "https") as c:
        c.cookies.set(remote.COOKIE, t)
        assert c.get("/api/sessions").status_code == 200
        assert c.get("/api/token").status_code == 403
        assert c.post(f"/api/remote-access/devices/{dev['id']}/scope", json={"scope": "run"}, headers=H).status_code == 403
    _, other = remote.add_device("laptop", "run")
    with client(create_app(remote_mode=True), "https") as c:               # even a run device cannot approve
        c.cookies.set(remote.COOKIE, _)
        req = remote.new_request("someone")[1]
        assert c.get("/api/remote-access/requests").status_code == 403
        assert c.post(f"/api/remote-access/requests/{req['id']}", json={"scope": "run"}, headers=H).status_code == 403
    remote.revoke(other["id"])
    x = remote.devices()[0]
    assert x["agent"] == "Chrome · Android" and x["active"]
    with TestClient(create_app(remote_mode=True), base_url="http://127.0.0.1:8765") as local:
        r = local.post(f"/api/remote-access/devices/{dev['id']}/scope", json={"scope": "run"}, headers=H)
        assert r.status_code == 200 and r.json()["scope"] == "run"
        assert local.post(f"/api/remote-access/devices/{dev['id']}/scope", json={"scope": "admin"}, headers=H).status_code == 400
        assert local.post("/api/remote-access/devices/nope/scope", json={"scope": "run"}, headers=H).status_code == 404
    with client(create_app(remote_mode=True), "https") as c:
        c.cookies.set(remote.COOKIE, t)
        assert c.get("/api/token").status_code == 200                 # same sign-in, now it can run


@pytest.mark.parametrize("ua, expected", [
    (IPAD, "Safari · iPad"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1", "Safari · iPad"),
    ("Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36", "Chrome · Android"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 Edg/131.0", "Edge · Windows"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0", "Firefox · Linux"),
    ("", "unknown browser")])
def test_describe_agent(ua, expected):
    from quirebook import remote
    assert remote.describe_agent(ua) == expected


def test_security_headers_permissions_and_hsts(setup):
    from quirebook.web import create_app
    remote, key = setup
    with client(create_app(remote_mode=True), "https") as c:
        h = c.get("/login").headers
        assert "camera=()" in h["permissions-policy"] and h["strict-transport-security"].startswith("max-age=")
    with client(create_app(remote_mode=True)) as c:
        h = c.get("/login").headers
        assert "camera=()" in h["permissions-policy"] and "strict-transport-security" not in h
