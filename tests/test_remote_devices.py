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


def sign_in(c, key, scope="read", name="phone"):
    return c.post("/login", data={"key": key, "scope": scope, "name": name}, follow_redirects=False)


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
    with client(create_app(remote_mode=True)) as c:
        r = sign_in(c, key, "run")
        assert r.status_code == 400 and "HTTPS" in r.text
        assert "disabled" in c.get(f"/login?key={key}").text         # the run choice is greyed out
        assert remote.devices() == []
    with client(create_app(remote_mode=True), "https") as c:
        assert sign_in(c, key, "run").status_code == 303
        assert c.get("/api/token").status_code == 200
        assert c.post("/api/machine", json={"title": "box"}, headers=H).status_code == 200
    with client(create_app(remote_mode=True, allow_http_run=True)) as c:
        assert sign_in(c, key, "run", "laptop").status_code == 303
        assert c.get("/api/machine").json()["access"]["scope"] == "run"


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
