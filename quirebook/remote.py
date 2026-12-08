"""Remote management: reaching Quirebook from other machines, and seeing other machines' Quirebook.

Serving (qb serve --remote):
  By default Quirebook only answers on 127.0.0.1. With --remote it also accepts the host names
  listed in remote.json ("hosts") and requires a sign-in on every request that does not
  come from this machine's own browser (Host 127.0.0.1/localhost from a loopback address).

  The access key is only used to sign in. Signing in creates a device: a random token kept
  in the quirebook_key cookie (HttpOnly, SameSite=Strict), stored here only as a hash, with
  a name and a scope:
    - read: sessions, board, costs; nothing can be changed or run;
    - run:  everything, browser terminal and starting Claude included. Over plain HTTP it
            needs `qb serve --allow-http-run` (the network must already be encrypted:
            Tailscale, WireGuard, SSH tunnel), otherwise HTTPS (`--tls-cert/--tls-key`).
  A device unused for DEVICE_IDLE_DAYS days is signed out; `qb remote revoke` signs one out,
  a new key signs them all out. Other Quirebook servers send the key itself as
  Authorization: Bearer <key> and get the read scope (the Machines page only reads).

Other servers (qb remote add <name> <url> <key>):
  The Machines page shows their open sessions and pending tasks, read server-side
  with the key: the browser never talks to the other server for this view.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .paths import config_dir

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
LOOPBACK_CLIENTS = {"127.0.0.1", "::1", "testclient"}
COOKIE = "quirebook_key"
SCOPES = ("read", "run")
DEVICE_IDLE_DAYS = 14
PAIRING_MINUTES = 10                     # a QR sign-in code is valid this long, and only once
MAX_PAIRINGS = 20
MAX_DEVICES = 50
_TOUCH_EVERY = timedelta(hours=1)        # last use is written at most this often
_lock = threading.RLock()


def _path() -> Path:
    return config_dir() / "remote.json"


def load() -> dict:
    try:
        d = json.loads(_path().read_text())
    except (OSError, ValueError):
        d = {}
    d.setdefault("hosts", [])
    d.setdefault("remotes", [])
    d.setdefault("devices", [])
    d.setdefault("pairings", [])
    return d


def _save(d: dict) -> None:
    p = _path()
    tmp = p.with_name(p.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)     # contains keys
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(d, indent=2) + "\n")
    os.replace(tmp, p)
    p.chmod(0o600)


def key(create: bool = True) -> str | None:
    d = load()
    if not d.get("key") and create:
        d["key"] = secrets.token_urlsafe(32)
        _save(d)
    return d.get("key")


def rotate_key() -> str:
    """A new key: the old one stops working and every device is signed out."""
    with _lock:
        d = load()
        d["key"] = secrets.token_urlsafe(32)
        d["devices"] = []
        d["pairings"] = []
        _save(d)
        return d["key"]


# --- one-time sign-in codes (the QR code) -------------------------------------------------
# Scanning a QR is easier than typing the key, and safer than putting the key in it: the code
# signs in one device, once, within PAIRING_MINUTES. Only its hash is stored.

def new_pairing() -> tuple[str, str]:
    """A one-time sign-in code: returns (code, expiry as ISO time)."""
    code = secrets.token_urlsafe(24)
    now = _now()
    exp = _iso(now + timedelta(minutes=PAIRING_MINUTES))
    with _lock:
        d = load()
        live = [x for x in d["pairings"] if x.get("expires_at", "") > _iso(now)]
        d["pairings"] = (live + [{"hash": _hash(code), "expires_at": exp}])[-MAX_PAIRINGS:]
        _save(d)
    return code, exp


def pairing_ok(code: str | None, use: bool = False) -> bool:
    """Is the code valid? With use=True it is also spent: it cannot sign in a second device."""
    if not code:
        return False
    h, now = _hash(code), _iso(_now())
    with _lock:
        d = load()
        live = [x for x in d["pairings"] if x.get("expires_at", "") > now]
        found = any(hmac.compare_digest(x["hash"], h) for x in live)
        if use or len(live) != len(d["pairings"]):
            d["pairings"] = [x for x in live if not (use and hmac.compare_digest(x["hash"], h))]
            _save(d)
    return found


def set_serving(scheme: str, port: int) -> None:
    """Remembered by `qb serve --remote`, so that QR codes shown elsewhere point to it."""
    with _lock:
        d = load()
        d["serving"] = {"scheme": scheme, "port": port}
        _save(d)


def pairing_link(host: str | None = None) -> dict:
    """A new one-time code and the sign-in link that carries it, for an allowed host name
    (the first one by default: names before bare addresses)."""
    d = load()
    hosts = sorted(d["hosts"], key=lambda h: h.replace(".", "").isdigit())
    if host:
        host = host.strip().lower()
        if host not in hosts:
            raise ValueError(f"'{host}' is not an allowed host name (qb remote allow-host {host})")
    elif hosts:
        host = hosts[0]
    else:
        raise LookupError("No allowed host names yet: qb serve --remote --allow-host NAME")
    srv = d.get("serving") or {"scheme": "https", "port": 8765}
    code, exp = new_pairing()
    return {"url": f"{srv['scheme']}://{host}:{srv['port']}/login?code={code}", "host": host,
            "expires_at": exp, "minutes": PAIRING_MINUTES}


def qr_text(data: str) -> str:
    """A QR code drawn with characters, to scan from the terminal."""
    import io

    import segno
    out = io.StringIO()
    segno.make(data, error="m").terminal(out=out, compact=True, border=2)
    return out.getvalue()


def qr_svg(data: str) -> str:
    import io

    import segno
    qr, out = segno.make(data, error="m"), io.BytesIO()
    qr.save(out, kind="svg", scale=6, border=2, dark="#1f1d1a", light="#ffffff", xmldecl=False, svgns=True)
    w, h = qr.symbol_size(scale=6, border=2)
    return out.getvalue().decode().replace("<svg ", f'<svg viewBox="0 0 {w} {h}" ', 1)   # so CSS can size it


# --- devices (signed-in browsers) ---------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _expired(dev: dict, now: datetime) -> bool:
    try:
        last = datetime.fromisoformat(dev["last_used"])
    except (KeyError, TypeError, ValueError):
        return True
    return now - last > timedelta(days=DEVICE_IDLE_DAYS)


def device_public(dev: dict) -> dict:
    last = datetime.fromisoformat(dev["last_used"])
    return {"id": dev["id"], "name": dev["name"], "scope": dev["scope"], "created_at": dev["created_at"],
            "last_used": dev["last_used"], "expires_at": _iso(last + timedelta(days=DEVICE_IDLE_DAYS))}


def add_device(name: str, scope: str) -> tuple[str, dict]:
    """Signs a device in: returns its token (only in the cookie, never stored) and its record."""
    if scope not in SCOPES:
        raise ValueError("scope must be 'read' or 'run'")
    name = " ".join((name or "").split())[:60] or "browser"
    token = secrets.token_urlsafe(32)
    now = _iso(_now())
    dev = {"id": secrets.token_hex(4), "name": name, "scope": scope, "hash": _hash(token),
           "created_at": now, "last_used": now}
    with _lock:
        d = load()
        live = [x for x in d["devices"] if not _expired(x, _now())]
        d["devices"] = (live + [dev])[-MAX_DEVICES:]          # the oldest sign-ins go first
        _save(d)
    return token, device_public(dev)


def device_for(token: str | None) -> tuple[dict | None, bool]:
    """The device signed in with this token (None if unknown or expired), and whether its
    last use was just renewed (the cookie is then renewed too)."""
    if not token:
        return None, False
    h = _hash(token)
    with _lock:
        d = load()
        now = _now()
        for dev in d["devices"]:
            if hmac.compare_digest(dev.get("hash", ""), h):
                if _expired(dev, now):
                    d["devices"] = [x for x in d["devices"] if x is not dev]
                    _save(d)
                    return None, False
                touched = now - datetime.fromisoformat(dev["last_used"]) > _TOUCH_EVERY
                if touched:
                    dev["last_used"] = _iso(now)
                    _save(d)
                return device_public(dev), touched
    return None, False


def devices() -> list[dict]:
    now = _now()
    return [device_public(x) for x in load()["devices"] if not _expired(x, now)]


def revoke(ref: str | None = None, all: bool = False) -> list[dict]:
    """Signs out the device with this id (or, if unambiguous, name), or all of them."""
    with _lock:
        d = load()
        if all:
            gone, d["devices"] = d["devices"], []
            d["pairings"] = []                  # nor can a QR shown earlier sign anyone in
        else:
            ref = (ref or "").strip()
            gone = [x for x in d["devices"] if x["id"] == ref] or [x for x in d["devices"] if x["name"] == ref]
            if not gone:
                raise LookupError(f"No signed-in device '{ref}' (qb remote devices)")
            if len(gone) > 1:
                raise ValueError(f"{len(gone)} devices are called '{ref}': use the id (qb remote devices)")
            d["devices"] = [x for x in d["devices"] if x is not gone[0]]
        _save(d)
    return [{"id": x["id"], "name": x["name"]} for x in gone]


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


def is_local(host_header: str | None, client_host: str | None, client_port: int | None = None,
             server_port: int | None = None) -> bool:
    """This machine's own browser: local Host, loopback address and, on Linux, a connection
    opened by this user (or root). A reverse proxy (tailscale serve, nginx) forwards the
    public Host, so it is NOT treated as local."""
    if host_name(host_header) not in LOCAL_HOSTS or (client_host or "") not in LOOPBACK_CLIENTS:
        return False
    uid = peer_uid(client_port, server_port)
    return uid is None or uid in (os.getuid(), 0)


# --- who opened a local connection (Linux) ------------------------------------------------
# Without this, any user of a shared server could use this user's Quirebook through
# 127.0.0.1. The kernel lists every TCP socket with its owner in /proc/net/tcp{,6}: the
# client's socket is the one whose local port is the client's and remote port is ours.
# Not found (another OS, another network namespace, WSL's mirrored localhost): unknown,
# and the connection is accepted as before.

_PROC_TCP = ("/proc/net/tcp", "/proc/net/tcp6")
_peer_cache: dict[tuple[int, int], tuple[float, int | None]] = {}


def peer_uid(client_port: int | None, server_port: int | None) -> int | None:
    if not client_port or not server_port:
        return None
    import time
    k, now = (client_port, server_port), time.monotonic()
    hit = _peer_cache.get(k)
    if hit and now - hit[0] < 2:
        return hit[1]
    uid = _scan_proc_tcp(client_port, server_port)
    if len(_peer_cache) > 512:
        _peer_cache.clear()
    _peer_cache[k] = (now, uid)
    return uid


def _scan_proc_tcp(client_port: int, server_port: int) -> int | None:
    want_local, want_remote = f":{client_port:04X}", f":{server_port:04X}"
    for path in _PROC_TCP:
        try:
            with open(path) as f:
                next(f, None)                                   # header
                for line in f:
                    parts = line.split()
                    if (len(parts) > 7 and parts[3] == "01"        # ESTABLISHED
                            and parts[1].endswith(want_local)
                            and parts[2].endswith(want_remote)):
                        return int(parts[7])
        except (OSError, ValueError):
            continue
    return None


def key_ok(given: str | None) -> bool:
    k = key(create=False)
    return bool(k and given and hmac.compare_digest(k, given))


def bearer(headers) -> str | None:
    auth = headers.get("authorization") or ""
    return auth[7:].strip() if auth.lower().startswith("bearer ") else None


def access(headers, cookies, client_host: str | None, remote_mode: bool, secure: bool,
           allow_http_run: bool, client_port: int | None = None, server_port: int | None = None) -> dict | None:
    """Who is asking: {"scope", "device"}, or None (sign in first).
    This machine's own browser can do everything; other servers (Bearer key) only read;
    a signed-in device has its scope, but "run" over plain HTTP only with allow_http_run."""
    if is_local(headers.get("host"), client_host, client_port, server_port):
        return {"scope": "run", "device": None, "local": True}
    if not remote_mode:
        return None
    b = bearer(headers)
    if b is not None:
        return {"scope": "read", "device": None, "local": False} if key_ok(b) else None
    dev, touched = device_for(cookies.get(COOKIE))
    if not dev:
        return None
    scope = dev["scope"] if (dev["scope"] == "read" or secure or allow_http_run) else "read"
    return {"scope": scope, "device": dev, "local": False, "touched": touched,
            "downgraded": scope != dev["scope"]}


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
