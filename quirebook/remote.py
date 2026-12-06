"""Remote management: reaching Quirebook from other machines, and seeing other machines' Quirebook.

Serving (qb serve --remote):
  By default Quirebook only answers on 127.0.0.1. With --remote it also accepts the host names
  listed in remote.json ("hosts") and requires an access key on every request that does
  not come from this machine's own browser (Host 127.0.0.1/localhost from a loopback
  address). The key travels as:
    - the quirebook_key cookie (set by /login, HttpOnly, SameSite=Strict), or
    - the header Authorization: Bearer <key> (used by other Quirebook servers).
  The key gives full control of Claude Code on this machine, browser terminal included:
  only expose Quirebook on a private network (Tailscale, WireGuard, SSH tunnel), with HTTPS
  when the network is not already encrypted.

Other servers (qb remote add <name> <url> <key>):
  The Machines page shows their open sessions and pending tasks, read server-side
  with the key: the browser never talks to the other server for this view.
"""
from __future__ import annotations

import hmac
import json
import secrets
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .paths import config_dir

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
LOOPBACK_CLIENTS = {"127.0.0.1", "::1", "testclient"}
COOKIE = "quirebook_key"


def _path() -> Path:
    return config_dir() / "remote.json"


def load() -> dict:
    try:
        d = json.loads(_path().read_text())
    except (OSError, ValueError):
        d = {}
    d.setdefault("hosts", [])
    d.setdefault("remotes", [])
    return d


def _save(d: dict) -> None:
    p = _path()
    p.write_text(json.dumps(d, indent=2) + "\n")
    p.chmod(0o600)                       # contains keys


def key(create: bool = True) -> str | None:
    d = load()
    if not d.get("key") and create:
        d["key"] = secrets.token_urlsafe(32)
        _save(d)
    return d.get("key")


def rotate_key() -> str:
    d = load()
    d["key"] = secrets.token_urlsafe(32)
    _save(d)
    return d["key"]


def allow_host(host: str) -> list[str]:
    host = host.strip().lower()
    if not host or "/" in host:
        raise ValueError("Give a host name, e.g. myserver.tailnet.ts.net")
    d = load()
    if host not in d["hosts"]:
        d["hosts"].append(host)
        _save(d)
    return d["hosts"]


def disallow_host(host: str) -> list[str]:
    d = load()
    d["hosts"] = [h for h in d["hosts"] if h != host.strip().lower()]
    _save(d)
    return d["hosts"]


def host_name(host_header: str | None) -> str:
    h = (host_header or "").strip().lower()
    if h.startswith("["):
        return h.split("]")[0] + "]"
    return h.rsplit(":", 1)[0]


def host_ok(host_header: str | None, remote_mode: bool) -> bool:
    h = host_name(host_header)
    return h in LOCAL_HOSTS or (remote_mode and h in load()["hosts"])


def is_local(host_header: str | None, client_host: str | None) -> bool:
    """This machine's own browser: local Host and loopback address. A reverse proxy
    (tailscale serve, nginx) forwards the public Host, so it is NOT treated as local."""
    return host_name(host_header) in LOCAL_HOSTS and (client_host or "") in LOOPBACK_CLIENTS


def key_ok(given: str | None) -> bool:
    k = key(create=False)
    return bool(k and given and hmac.compare_digest(k, given))


def request_key(headers, cookies) -> str | None:
    auth = headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return cookies.get(COOKIE) or cookies.get("quire_key") or cookies.get("cbs_key")   # earlier names


# --- other servers ------------------------------------------------------------------------

def _check_url(url: str) -> str:
    u = urlsplit(url.strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ValueError("The URL must be like https://server.example:8765")
    return f"{u.scheme}://{u.netloc}{u.path.rstrip('/')}"


def add_remote(name: str, url: str, rkey: str) -> dict:
    name = name.strip()
    if not name or "/" in name:
        raise ValueError("Give a short name, e.g. office")
    d = load()
    r = {"name": name, "url": _check_url(url), "key": rkey.strip()}
    d["remotes"] = [x for x in d["remotes"] if x["name"] != name] + [r]
    _save(d)
    return public(r)


def remove_remote(name: str) -> None:
    d = load()
    before = len(d["remotes"])
    d["remotes"] = [x for x in d["remotes"] if x["name"] != name]
    if len(d["remotes"]) == before:
        raise LookupError(f"No remote server '{name}'")
    _save(d)


def public(r: dict) -> dict:
    return {"name": r["name"], "url": r["url"]}


def remotes() -> list[dict]:
    return load()["remotes"]


def get_remote(name: str) -> dict:
    for r in remotes():
        if r["name"] == name:
            return r
    raise LookupError(f"No remote server '{name}'")


def fetch(r: dict, path: str, timeout: float = 8.0):
    """GET <url><path> on another Quirebook, with its key. Raises ConnectionError with a clear message."""
    req = urllib.request.Request(r["url"] + path, headers={
        "Authorization": f"Bearer {r['key']}", "Host": urlsplit(r["url"]).netloc,
        "Accept": "application/json", "User-Agent": "quirebook"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ConnectionError(f"{r['name']}: key refused or host not allowed there "
                                  f"(on {r['name']}: qb remote allow-host {urlsplit(r['url']).hostname})")
        raise ConnectionError(f"{r['name']}: HTTP {e.code}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ConnectionError(f"{r['name']}: not reachable ({getattr(e, 'reason', e)})")


def overview(r: dict) -> dict:
    """What another machine is doing: open sessions, recent ones, pending tasks."""
    out = {**public(r), "ok": False}
    try:
        info = fetch(r, "/api/machine")
        sessions = fetch(r, "/api/sessions")
        tasks = fetch(r, "/api/tasks")
    except ConnectionError as e:
        out["error"] = str(e)
        return out
    # Another machine's answer is untrusted: only well-formed fields go on to the page.
    from . import safe
    sessions = sessions if isinstance(sessions, list) else []
    pending = tasks.get("pending") if isinstance(tasks, dict) else None
    clean = lambda xs: [x for x in (safe.remote_session(s) for s in xs) if x]
    info = info if isinstance(info, dict) else {}
    out.update(ok=True, machine={"id": safe.text(info.get("id"), 80), "name": safe.text(info.get("name"), 120)},
               live=clean([s for s in sessions if isinstance(s, dict) and s.get("live")]),
               recent=clean(sessions[:15]),
               pending=clean(pending if isinstance(pending, list) else [])[:20])
    return out
