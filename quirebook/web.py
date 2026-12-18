"""Local web UI: JSON API + a static page (quirebook/static/index.html)."""
from __future__ import annotations

from pathlib import Path

import asyncio
import subprocess
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import actions, archive, live as live_mod, remote, retention, tasks, terminal, trash, webterm
from .index import Index, search
from .parser import timeline

STATIC = Path(__file__).parent / "static"


def _page() -> str:
    """index.html with the scripts' and styles' content hash in their URLs: an update is
    picked up at once, otherwise the browser may keep them in its cache."""
    import hashlib
    v = {n: hashlib.sha256((STATIC / n).read_bytes()).hexdigest()[:10] for n in ("app.js", "app.css")}
    return (STATIC / "index.html").read_text().replace("{{v_js}}", v["app.js"]).replace("{{v_css}}", v["app.css"])


def csp(host: str | None) -> str:
    """Scripts only from Quirebook's own files: injected HTML cannot run any. Inline styles
    stay allowed (style attributes, xterm); the websocket of the terminals is same-origin."""
    import re
    ok = bool(host) and re.fullmatch(r"[A-Za-z0-9.\-]+(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?", host)
    ws = f" ws://{host} wss://{host}" if ok else ""
    return ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self' data:; connect-src 'self'" + ws + "; "
            "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


class TitleIn(BaseModel):
    title: str


class TagIn(BaseModel):
    tag: str = ""


class NewIn(BaseModel):
    cwd: str
    name: str | None = None
    prompt: str | None = None
    model: str | None = None
    append_system_prompt: str | None = None
    template: str | None = None
    mode: str = "command"          # command | bg | terminal | web
    cols: int = 120
    rows: int = 32
    parent_id: str | None = None   # handoff: the session it restarts from
    close_parent: bool = False
    parent_remote: str | None = None   # handoff from a shared card (session on another machine)
    work_item: str | None = None   # board card the session works on (it moves to "in progress")


class SummaryIn(BaseModel):
    model: str | None = None
    force: bool = False


class ItemIn(BaseModel):
    done: bool = True


class StatusIn(BaseModel):
    status: str | None = None       # None = the summary decides


class NoteIn(BaseModel):
    note: str = ""


class InitIn(BaseModel):
    target: str
    name: str | None = None
    template: str = "base"
    description: str = ""
    git: bool = True
    dry_run: bool = True


class TermIn(BaseModel):
    session_id: str
    fork: bool = False
    remote: bool = False           # Remote Control: also reachable from claude.ai/code
    cols: int = 120
    rows: int = 32


class OpenSizeIn(BaseModel):
    cols: int = 120
    rows: int = 32


class OpenIn(BaseModel):
    fork: bool = False
    remote: bool = False


class RetentionIn(BaseModel):
    days: int


class AutoIn(BaseModel):
    enabled: bool
    min_prompts: int = 1


class DeleteIn(BaseModel):
    confirm_warnings: bool = False


class PrivateIn(BaseModel):
    private: bool = True


class AssignIn(BaseModel):
    root: str | None = None        # None: back to the folder it was started in


class ShareIn(BaseModel):
    root: str
    on: bool = True
    policy: str | None = None      # review (default) | auto


class RenameIn(BaseModel):
    root: str
    name: str


class TeamIn(BaseModel):
    root: str
    share_policy: str | None = None
    show_costs: bool | None = None
    allow_transcripts: bool | None = None
    personal: str | None = None    # your own limit: "" = follow the project, else off|review|auto
    storage: str | None = None     # branch | folder
    sync_mode: str | None = None   # auto | manual (yours, all projects)
    wip_limit: int | None = None   # team board: cards in progress per person (0 = no limit)


class SyncIn(BaseModel):
    root: str
    approve: bool = False          # also confirms sending to the project's remote from now on


class PublishIn(BaseModel):
    published: bool = True


class CardIn(BaseModel):
    title: str | None = None
    notes: str | None = None
    col: str = "backlog"
    root: str | None = None
    clear_root: bool = False
    team: bool | None = None       # on the team board of its project (None: the project's default)


class PersonIn(BaseModel):
    id: str
    name: str | None = None


class MoveIn(BaseModel):
    col: str
    before: str | None = None
    assign: bool = False           # also give it to `assignee` (dropped in someone's lane)
    assignee: PersonIn | None = None
    force: bool = False            # taking it from the person who has it: asked first
    over_wip: bool = False         # going over the WIP limit: asked first


class ClaimIn(BaseModel):
    take: bool = True              # False: give it back (nobody has it)
    force: bool = False
    over_wip: bool = False


class ProposalIn(BaseModel):
    session_id: str
    key: str
    col: str = "backlog"


class RootIn(BaseModel):
    root: str


class RemoteIn(BaseModel):
    name: str
    url: str
    key: str


class HostIn(BaseModel):
    host: str


class QrIn(BaseModel):
    host: str = ""


class ScopeIn(BaseModel):
    scope: str | None = None


class DirsIn(BaseModel):
    dirs: list[str] = []


class TemplateIn(BaseModel):
    key: str
    cwd: str | None = None
    name: str | None = None
    prompt: str | None = None
    model: str | None = None
    append_system_prompt: str | None = None


LOGIN_STYLE = """<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font:15px system-ui,sans-serif;background:#f6f5f1;display:grid;place-items:center;min-height:100vh;margin:0}
main{background:#fff;padding:28px;border-radius:12px;box-shadow:0 2px 12px #0002;width:360px;max-width:calc(100vw - 32px);box-sizing:border-box}
input[type=password],input[type=text]{width:100%;box-sizing:border-box;padding:9px;margin:6px 0 14px;font:inherit;border:1px solid #ccc;border-radius:8px}
label{display:block}.meta{color:#666;font-size:13px}details{margin-top:18px}summary{cursor:pointer;color:#666;font-size:13px}
button{padding:9px 16px;font:inherit;border:0;border-radius:8px;background:#c96442;color:#fff;cursor:pointer}
.code{font:600 30px ui-monospace,monospace;letter-spacing:2px;text-align:center;margin:14px 0}
.err{color:#b3261e}a{color:#c96442}</style>"""

LOGIN_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Quirebook · sign in</title>
{style}</head><body><main>
<p><b>Quirebook</b></p>{error}
<form method="post" action="/login/request">
<label>Name of this device
<input type="text" name="name" maxlength="60" placeholder="e.g. phone, iPad, office laptop" {namefocus}></label>
<button>Request access</button>
<p class="meta">You approve it on the computer where Quirebook runs (<b>Machines</b>, or
<code>qb remote approve</code>), and choose there what this device may do.</p></form>
<details {keyopen}><summary>Sign in with the access key (read only)</summary>
<form method="post" action="/login">
<label>Access key of this machine (<code>qb remote key</code>)
<input type="password" name="key" value="{key}" autocomplete="current-password"></label>
<label>Name of this device
<input type="text" name="name" maxlength="60" placeholder="e.g. phone"></label>
<button>Sign in to read</button>
<p class="meta">With the key a device can only read. To run (terminal, starting Claude), request access.</p>
</form></details>
<p class="meta">Signed out after {idle} days without use.</p></main></body></html>"""

WAIT_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Quirebook · waiting for approval</title>
<meta http-equiv="refresh" content="2;url=/login/status">
{style}</head><body><main>
<p><b>Quirebook</b></p>
<p>Waiting for approval of <b>{name}</b> ({agent}).</p>
<div class="code">{code}</div>
<p class="meta">On the computer where Quirebook runs, open <b>Machines</b> (a notice appears on every page),
check that it shows this same code, and approve. This page goes on by itself.
The request expires in {minutes} minutes.</p>
<p class="meta"><a href="/login">Cancel</a></p></main></body></html>"""


def login_page_html(key: str = "", error: str = "") -> str:
    from html import escape
    return (LOGIN_PAGE.replace("{style}", LOGIN_STYLE)
            .replace("{key}", escape(key, quote=True)).replace("{keyopen}", "open" if key else "")
            .replace("{namefocus}", "" if key else "autofocus")
            .replace("{idle}", str(remote.DEVICE_IDLE_DAYS))
            .replace("{error}", f'<p class="err">{escape(error)}</p>' if error else ""))


def wait_page_html(req: dict) -> str:
    from html import escape
    return (WAIT_PAGE.replace("{style}", LOGIN_STYLE).replace("{name}", escape(req["name"]))
            .replace("{agent}", escape(req["agent"] or "unknown browser")).replace("{code}", escape(req["code"]))
            .replace("{minutes}", str(remote.REQUEST_MINUTES)))


def create_app(remote_mode: bool = False, allow_http_run: bool = False) -> FastAPI:
    terms = webterm.TermManager()

    @asynccontextmanager
    async def lifespan(_app):
        terms.loop = asyncio.get_running_loop()     # PTYs are read on this loop
        yield
        terms.shutdown()                            # stopping the server closes the terminals

    app = FastAPI(title="Quirebook", lifespan=lifespan)
    idx = Index()
    state = tasks.State()
    from . import board as _board
    _board.init(state)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def _host_ok(host_header: str | None) -> bool:
        return remote.host_ok(host_header, remote_mode)

    def _peer(conn) -> tuple[str | None, int | None, int | None]:
        server = conn.scope.get("server") or (None, None)
        return (conn.client.host if conn.client else None, conn.client.port if conn.client else None,
                server[1] if len(server) > 1 else None)

    def _is_local(conn) -> bool:
        return remote.is_local(conn.headers.get("host"), *_peer(conn))

    def _access(conn) -> dict | None:
        client, cport, sport = _peer(conn)
        return remote.access(conn.headers, conn.cookies, client, remote_mode,
                             conn.url.scheme in ("https", "wss"), allow_http_run, cport, sport)

    def _run_ok(request: Request) -> bool:
        return request.url.scheme == "https" or allow_http_run

    def _device_cookie(resp, token: str, secure: bool):
        resp.set_cookie(remote.COOKIE, token, httponly=True, samesite="strict", secure=secure,
                        max_age=remote.DEVICE_IDLE_DAYS * 86400)
        return resp

    # Reachable before signing in: the sign-in page, asking for access and waiting for the answer.
    SIGN_IN_PATHS = ("/login", "/login/request", "/login/status")
    REQ_COOKIE = "quirebook_req"

    # Read-only devices: besides GET, only signing out. /api/token opens the terminals.
    READ_ONLY_DENIED = ("/api/token",)

    @app.middleware("http")
    async def local_only(request: Request, call_next):     # (security_headers wraps this)
        # Blocks DNS rebinding: only accepts requests addressed to localhost
        # (or, with --remote, to the host names allowed in remote.json).
        if not _host_ok(request.headers.get("host")):
            return JSONResponse({"detail": "host not allowed"}, status_code=403)
        if request.url.path in SIGN_IN_PATHS:
            return await call_next(request)
        acc = _access(request)
        if acc is None:
            if request.method == "GET" and not request.url.path.startswith(("/api/", "/static/")):
                return RedirectResponse("/login", status_code=303)
            return JSONResponse({"detail": "sign in required"}, status_code=401)
        request.state.access = acc
        # Requests that change something must carry the X-Quirebook header: another site
        # open in the browser cannot add it without a CORS preflight, which fails here.
        writes = request.method not in ("GET", "HEAD", "OPTIONS")
        if writes and "1" not in (request.headers.get("x-quirebook"), request.headers.get("x-cbs")):
            return JSONResponse({"detail": "request not allowed"}, status_code=403)
        if acc["scope"] == "read" and request.url.path != "/logout" and (
                writes or request.url.path in READ_ONLY_DENIED):
            why = ("this connection is not encrypted, so it can only read (HTTPS, or qb serve --allow-http-run)"
                   if acc.get("downgraded") else "this device was signed in to read. Sign out and in again to run")
            return JSONResponse({"detail": f"Read only: {why}."}, status_code=403)
        resp = await call_next(request)
        if acc.get("touched"):                  # in use: the sign-in lasts another DEVICE_IDLE_DAYS
            _device_cookie(resp, request.cookies.get(remote.COOKIE), request.url.scheme == "https")
        return resp

    # Added after local_only, so it wraps it: its own refusals get the headers too.
    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        h = resp.headers
        h["X-Frame-Options"] = "DENY"                     # no clickjacking from other sites
        host = request.headers.get("host")
        h["Content-Security-Policy"] = csp(host if host and _host_ok(host) else None)
        h["X-Content-Type-Options"] = "nosniff"
        h["Referrer-Policy"] = "no-referrer"               # the sign-in link may carry the key
        # No page here needs camera, microphone, location…: even injected code could not ask for them
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=(), clipboard-read=()"
        if request.url.scheme == "https":                  # once on HTTPS, never back to plain HTTP
            h["Strict-Transport-Security"] = "max-age=15552000"
        if request.url.path.startswith("/api/") or request.url.path in SIGN_IN_PATHS:
            h["Cache-Control"] = "no-store"
        return resp

    def get(ref: str):
        try:
            return idx.find(ref)
        except LookupError:
            idx.refresh()            # server just started or session just created
        try:
            return idx.find(ref)
        except LookupError as e:
            raise HTTPException(404, str(e))

    @app.get("/")
    def home():
        return HTMLResponse(_page())

    @app.get("/login")
    def login_page(request: Request, key: str = ""):
        if not remote_mode:
            return RedirectResponse("/", status_code=303)
        # The link printed by `qb serve --remote` may fill in the key (it signs in to read only).
        # Links from older QR codes (?code=…) just land here: they no longer sign anyone in.
        return HTMLResponse(login_page_html(key))

    @app.post("/login")
    async def login(request: Request):
        """The access key signs a device in to read only; running needs an approved request."""
        if not remote_mode:
            return RedirectResponse("/", status_code=303)
        from urllib.parse import parse_qs
        form = parse_qs((await request.body()).decode())
        field = lambda k: (form.get(k) or [""])[0]
        if not remote.key_ok(field("key")):
            return HTMLResponse(login_page_html(error="Wrong key."), 401)
        token, _dev = remote.add_device(field("name"), "read", remote.describe_agent(request.headers.get("user-agent")))
        return _device_cookie(RedirectResponse("/", status_code=303), token, request.url.scheme == "https")

    @app.post("/login/request")
    async def login_request(request: Request):
        if not remote_mode:
            return RedirectResponse("/", status_code=303)
        from urllib.parse import parse_qs
        form = parse_qs((await request.body()).decode())
        secret, _req = remote.new_request((form.get("name") or [""])[0],
                                          remote.describe_agent(request.headers.get("user-agent")), _run_ok(request))
        resp = RedirectResponse("/login/status", status_code=303)
        resp.set_cookie(REQ_COOKIE, secret, httponly=True, samesite="strict", secure=request.url.scheme == "https",
                        max_age=(remote.REQUEST_MINUTES + 1) * 60, path="/login")
        return resp

    @app.get("/login/status")
    def login_status(request: Request):
        if not remote_mode:
            return RedirectResponse("/", status_code=303)
        status, req = remote.claim(request.cookies.get(REQ_COOKIE))
        if status == "pending":
            return HTMLResponse(wait_page_html(req))
        if status == "approved":
            token, _dev = remote.add_device(req["name"], req["scope"], req["agent"])
            resp = _device_cookie(RedirectResponse("/", status_code=303), token, request.url.scheme == "https")
        else:
            resp = HTMLResponse(login_page_html(error="The request was denied." if status == "denied" else
                                                "The request expired or was not found: ask again."),
                                403 if status == "denied" else 410)
        resp.delete_cookie(REQ_COOKIE, path="/login")
        return resp

    @app.post("/logout")
    def logout(request: Request):
        dev = request.state.access.get("device")
        if dev:
            try:
                remote.revoke(dev["id"])
            except (LookupError, ValueError):
                pass
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(remote.COOKIE)
        return resp

    @app.get("/api/sessions")
    def list_sessions(q: str = "", all: bool = False):
        idx.refresh()
        archive.auto_run(idx.all(), trash.live_session_ids())
        _share_sync()
        ss = idx.all()
        if not all:
            ss = [s for s in ss if s.n_prompts > 0]
        if q:
            ss = search(ss, q)
        where = live_mod.live_sessions()
        live = set(where)
        keep = retention.info()["days"]
        out = []
        for s in ss:
            d = s.to_dict()
            d.pop("prompts")
            d["live"] = actions.is_probably_live(s, live)
            if d["live"] and s.cost_estimate > s.cost_usd:   # the recorded cost is stuck at the last close
                d["cost_usd"], d["cost_estimated"] = s.cost_estimate, True
            d["where"] = where.get(s.session_id)
            wt = terms.for_session(s.session_id)
            d["web_tid"] = wt.tid if wt else None
            d["expires_at"] = retention.expiry(s.path, keep)
            d["days_left"] = retention.days_left(d["expires_at"])
            out.append(d)
        return out

    @app.get("/api/sessions/{ref}")
    def session(ref: str):
        s = get(ref)
        d = s.to_dict()
        d["live"] = actions.is_probably_live(s)
        d["resume_command"] = actions.resume_command(s)
        d["fork_command"] = actions.resume_command(s, fork=True)
        d["remote_command"] = actions.resume_command(s, remote=True)
        d["private"] = s.session_id in state.private_ids()
        d["assigned_root"] = state.assigned().get(s.session_id)
        d["expires_at"] = retention.expiry(s.path, retention.info()["days"])
        from . import costs
        d["cache_ratio"] = costs.cache_ratio(s)
        d["days_left"] = retention.days_left(d["expires_at"])
        d["task"] = tasks.task_view(s, state)
        wt = terms.for_session(s.session_id)
        d["web_tid"] = wt.tid if wt else None
        d["where"] = live_mod.live_sessions().get(s.session_id)
        links = state.links_of(s.session_id)
        titles = {x.session_id: x.title for x in idx.all()}
        for group in links.values():
            for l in group:
                l["title"] = titles.get(l["id"])        # None: not created or deleted
        d["links"] = links
        return d

    @app.get("/api/sessions/{ref}/handoff")
    def handoff_draft(ref: str):
        from . import handoff
        s = get(ref)
        try:
            ns = handoff.prepare(s, state)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"parent_id": s.session_id, "parent_title": s.title, "cwd": ns.cwd,
                "name": ns.name, "prompt": ns.prompt,
                "stale": bool((s.ai_summary or {}).get("stale"))}

    @app.get("/api/capabilities")
    def capabilities():
        return {"terminal": terminal.detect()}

    @app.get("/api/format-health")
    def format_health():
        from .parser import format_health as health
        idx.refresh()
        return health(idx.all())

    @app.post("/api/sessions/{ref}/open")
    def open_in_terminal(ref: str, body: OpenIn):
        s = get(ref)
        try:
            actions.require_original(s)
            actions.require_real_data()
            argv = actions.resume_args(s, body.fork, body.remote)
            argv[0] = actions.claude_bin()
            kind = terminal.open_terminal(s.cwd or str(Path.home()), argv, title=s.title)
        except (ValueError, RuntimeError, FileNotFoundError) as e:
            raise HTTPException(400, str(e))
        return {"terminal": kind}

    # --- terminals in the browser ------------------------------------------------
    @app.get("/api/token")
    def term_token():
        # Readable only from the Quirebook page: without CORS another site cannot see the response.
        return {"token": terms.token}

    @app.get("/api/terminals")
    def term_list():
        """Every terminal, with Claude's status (busy = working, idle = waiting) for the tab bar."""
        by_pid = {w["pid"]: w for w in live_mod.live_sessions().values()}
        out = []
        for t in terms.terms.values():
            w = by_pid.get(getattr(t.proc, "pid", None)) if t.exit_code is None else None
            out.append({**t.info(), "status": w["status"] if w else None,
                        "status_label": w["status_label"] if w else None})
        return out

    @app.post("/api/terminals")
    def term_open(body: TermIn):
        s = get(body.session_id)
        existing = terms.for_session(s.session_id)
        if existing and not body.fork:
            return existing.info()
        try:
            actions.require_original(s)
            actions.require_real_data()
        except (ValueError, RuntimeError) as e:
            raise HTTPException(409, str(e))
        if not body.fork and s.session_id in trash.live_session_ids():
            raise HTTPException(409, "The session is already open in another terminal: close it there "
                                     "or open a copy (fork).")
        argv = actions.resume_args(s, body.fork, body.remote)
        argv[0] = actions.claude_bin()
        cwd = s.cwd if s.cwd and Path(s.cwd).is_dir() else str(Path.home())
        t = terms.spawn(argv, cwd, s.title + (" (copy)" if body.fork else ""),
                        None if body.fork else s.session_id, body.cols, body.rows)
        return t.info()

    @app.post("/api/sessions/{ref}/takeover")
    def term_takeover(ref: str, body: OpenSizeIn):
        """Move here: closes Claude in the terminal where it is open and reopens it in the browser."""
        s = get(ref)
        existing = terms.for_session(s.session_id)
        if existing:
            return existing.info()
        try:
            actions.require_real_data()
        except RuntimeError as e:
            raise HTTPException(409, str(e))
        info = live_mod.live_sessions().get(s.session_id)
        if info:
            if info["status"] == "busy":
                raise HTTPException(409, f"Claude is working {info['label']}: wait for it to finish "
                                         "(or stop it there), then try again.")
            if not live_mod.hang_up(info["pid"]):
                raise HTTPException(409, "Claude did not close in the terminal: close it manually and try again.")
        return term_open(TermIn(session_id=s.session_id, cols=body.cols, rows=body.rows))

    meters: dict[str, "object"] = {}

    @app.get("/api/terminals/{tid}/stats")
    def term_stats(tid: str):
        """Live statistics of the session in the terminal: tokens, estimated cost, context."""
        from . import meter
        t = terms.terms.get(tid)
        if not t:
            raise HTTPException(404, "Terminal not found")
        live = live_mod.live_sessions()
        sid = next((k for k, w in live.items() if w["pid"] == t.proc.pid), None) or t.session_id
        if not sid:
            return {"session_id": None, "status": None}
        path = meter.find_session_file(sid)
        if not path:
            return {"session_id": sid, "status": (live.get(sid) or {}).get("status")}
        m = meters.get(str(path)) or meter.Meter(path)
        meters[str(path)] = m.update()
        if t.baseline is None:              # first read after opening: starting point
            t.baseline = m.totals()
        w = live.get(sid) or {}
        return {"session_id": sid, "status": w.get("status"), "status_label": w.get("status_label"),
                "status_since": w.get("status_since"), **meter.snapshot(m, t.baseline)}

    @app.delete("/api/terminals/{tid}")
    def term_close(tid: str):
        t = terms.terms.get(tid)
        if not t:
            raise HTTPException(404, "Terminal not found")
        if t.exit_code is None:
            terms.close(t)
        else:
            terms.forget(tid)
        return {"ok": True}

    @app.websocket("/ws/term/{tid}")
    async def term_ws(ws: WebSocket, tid: str, token: str = ""):
        host = ws.headers.get("host")
        origin = urlsplit(ws.headers.get("origin") or "")
        schemes = ("http", "https") if remote_mode else ("http",)
        acc = _access(ws)
        if (not _host_ok(host) or origin.netloc != host or origin.scheme not in schemes
                or acc is None or acc["scope"] != "run"
                or token != terms.token or tid not in terms.terms):
            await ws.close(code=1008)
            return
        t = terms.terms[tid]
        await ws.accept()
        dev = acc.get("device")
        name = dev["name"] if dev else ("this computer" if acc.get("local") else "another browser")
        so_far = t.buffer           # read and attach with no await between: no output is lost or doubled
        cid, q = terms.attach(t, name)
        await ws.send_json({"t": "hello", "id": cid})
        await ws.send_json({"t": "o", "d": so_far})         # what has happened so far
        if t.exit_code is not None:
            await ws.send_json({"t": "x", "code": t.exit_code})

        async def sender():
            while True:
                await ws.send_json(await q.get())
        task = asyncio.create_task(sender())
        first_size = True
        try:
            while True:
                msg = await ws.receive_json()
                kind = msg.get("t")
                if kind == "i" and isinstance(msg.get("d"), str):
                    terms.input(t, cid, msg["d"])
                elif kind in ("r", "take"):
                    cols, rows = int(msg.get("cols", 0)), int(msg.get("rows", 0))
                    if kind == "take":
                        terms.take(t, cid)
                    applied = terms.set_size(t, cid, cols, rows)
                    if applied and (first_size or kind == "take"):
                        await terms.redraw(t, cols, rows)     # just (re)connected or took over
                    first_size = False
        except (WebSocketDisconnect, RuntimeError, ValueError):
            pass
        finally:
            task.cancel()
            terms.detach(t, cid)

    @app.get("/api/sessions/{ref}/stamp")
    def session_stamp(ref: str):
        """Cheap check for changes: the page refetches the conversation only when it differs."""
        try:
            st = Path(get(ref).path).stat()
        except FileNotFoundError:
            return {"mtime": None, "size": None}
        return {"mtime": st.st_mtime, "size": st.st_size}

    @app.get("/api/sessions/{ref}/timeline")
    def session_timeline(ref: str, tools: bool = True):
        return timeline(Path(get(ref).path), include_tools=tools)

    @app.post("/api/sessions/{ref}/title")
    def rename(ref: str, body: TitleIn):
        s = get(ref)
        try:
            actions.set_title(s, body.title)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return idx.reindex(s).to_dict()

    @app.post("/api/sessions/{ref}/tag")
    def tag(ref: str, body: TagIn):
        s = get(ref)
        try:
            actions.set_tag(s, body.tag)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return idx.reindex(s).to_dict()

    @app.post("/api/sessions/{ref}/summary")
    def make_summary(ref: str, body: SummaryIn):
        # 'def' and not 'async def': FastAPI runs it in a thread, the UI stays responsive.
        from . import summarizer
        s = get(ref)
        prev = None if body.force else idx.get_summary(s.session_id)
        try:
            res = summarizer.summarize(s, prev, model=body.model or summarizer.DEFAULT_MODEL,
                                       force=body.force)
        except (ValueError, RuntimeError, OSError) as e:
            raise HTTPException(400, str(e))
        idx.save_summary(s.session_id, res)
        return session(s.session_id)

    # --- pending tasks -----------------------------------------------------------
    @app.get("/api/tasks")
    def task_list(abandoned: bool = False):
        idx.refresh()
        ss = idx.all()
        statuses = tasks.OPEN_STATUSES + (("abandoned",) if abandoned else ())
        views = tasks.pending(ss, state, statuses)
        for v in views:
            s = next(x for x in ss if x.session_id == v["session_id"])
            v["resume_command"] = actions.resume_command(s)
        shown = {v["session_id"] for v in views}
        return {"pending": views,
                "needs_summary": [{"session_id": s.session_id, "title": s.title, "stale": bool(s.ai_summary),
                                   "cwd": s.cwd, "project": s.project, "last_ts": s.last_ts,
                                   "n_prompts": s.n_prompts, "listed": s.session_id in shown}
                                  for s in tasks.needs_summary(ss)]}

    @app.post("/api/sessions/{ref}/items/{key}")
    def set_item(ref: str, key: str, body: ItemIn):
        s = get(ref)
        it = next((i for i in tasks.items(s, set()) if i["key"] == key), None)
        if not it:
            raise HTTPException(404, "Step not found: has the summary changed?")
        state.set_done(s.session_id, key, it["text"], body.done)
        return tasks.task_view(s, state)

    @app.post("/api/sessions/{ref}/status")
    def set_status(ref: str, body: StatusIn):
        s = get(ref)
        try:
            state.set_status(s.session_id, body.status or None)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return tasks.task_view(s, state)

    @app.post("/api/sessions/{ref}/note")
    def set_note(ref: str, body: NoteIn):
        s = get(ref)
        state.set_note(s.session_id, body.note)
        return tasks.task_view(s, state)

    # --- projects ----------------------------------------------------------------
    def _project_data():
        from . import projects
        idx.refresh()
        ss = idx.all()
        live = trash.live_session_ids()
        views = {s.session_id: tasks.task_view(s, state) for s in ss}
        pending_ids = {k for k, v in views.items() if v["status"] in tasks.OPEN_STATUSES}
        return projects, projects.grouped(ss, state), live, views, pending_ids

    @app.get("/api/claude-status")
    def claude_status():
        from . import claude_status as cs
        return cs.overview()

    @app.get("/api/claude-status/plan")
    def claude_status_plan():
        from . import claude_status as cs
        return cs.plan_usage()

    @app.get("/api/costs")
    def cost_overview():
        from . import costs
        _, groups, _, views, _ = _project_data()
        ss = idx.all()
        return {**costs.overview(ss, groups),
                "advice": costs.advice(ss, groups, {k: v["status"] for k, v in views.items()})}

    @app.get("/api/project-templates")
    def project_templates():
        from . import projinit
        return projinit.list_templates()

    @app.post("/api/projects/init")
    def project_init(body: InitIn):
        from . import projinit
        try:
            p = projinit.plan(body.target, body.template, body.name, body.description, body.git)
            if not body.dry_run:
                projinit.apply(p)
                state.register_project(p.target, p.project_id, p.values["name"])
        except (ValueError, LookupError, OSError, subprocess.CalledProcessError) as e:
            raise HTTPException(400, str(e))
        return {**p.to_dict(), "applied": not body.dry_run}

    @app.get("/api/project-groups")
    def project_groups(all: bool = False):
        projects, groups, live, _, pending_ids = _project_data()
        registered = {p["root"] for p in state.registered_projects()}
        rows = [projects.summary_row(r, ss, live, pending_ids) for r, ss in groups.items()]
        for r in rows:
            r["registered"] = r["root"] in registered
        if not all:     # only hide projects left with nothing but memory
            rows = [r for r in rows if r["sessions"] or r["registered"]]
        return sorted(rows, key=lambda r: r["last_ts"] or "", reverse=True)

    @app.get("/api/project")
    def project_detail(root: str):
        projects, groups, live, views, _ = _project_data()
        if root not in groups:
            raise HTTPException(404, "Project not found")
        return projects.detail(root, groups[root], live, views)

    @app.get("/api/project/file")
    def project_file(root: str, path: str):
        # Only files that are part of that project's shared context.
        projects, groups, *_ = _project_data()
        if root not in groups:
            raise HTTPException(404, "Project not found")
        cwds = {s.cwd for s in groups[root] if s.cwd}
        allowed = {c["path"] for c in projects.shared_context(root, cwds)}
        if path not in allowed:
            raise HTTPException(403, "File not allowed")
        return {"path": path, "content": Path(path).read_text(errors="replace")[:200_000]}

    # --- retention (cleanupPeriodDays) ---------------------------------------------
    def _retention():
        r = retention.info()
        rows = []
        for s in idx.all():
            exp = retention.expiry(s.path, r["days"])
            if exp:
                rows.append({"session_id": s.session_id, "title": s.title, "expires_at": exp,
                             "days_left": retention.days_left(exp), "archived": bool(s.archive_state)})
        rows.sort(key=lambda x: x["expires_at"])
        r["soonest"] = rows[:8]
        r["within_30"] = sum(1 for x in rows if x["days_left"] < 30)
        return r

    @app.get("/api/retention")
    def get_retention():
        return _retention()

    @app.post("/api/retention")
    def post_retention(body: RetentionIn):
        try:
            retention.set_days(body.days)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return _retention()

    # --- archive -------------------------------------------------------------------
    @app.get("/api/archive")
    def archive_list():
        return {"items": archive.list_archive(),
                "auto": archive.settings().get("auto_archive") or {"enabled": False, "min_prompts": 1},
                "dir": str(archive.archive_dir())}

    @app.post("/api/archive/auto")
    def archive_auto(body: AutoIn):
        archive.set_auto(body.enabled, body.min_prompts)
        res = archive.auto_run(idx.all(), trash.live_session_ids()) if body.enabled else {}
        return {"ok": True, **res}

    @app.post("/api/archive/sync")
    def archive_sync():
        return {"synced": archive.sync(idx.all(), trash.live_session_ids())}

    @app.post("/api/sessions/{ref}/archive")
    def archive_add(ref: str):
        try:
            m = archive.archive(get(ref))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"session_id": m["session_id"], "size": m["size"]}

    @app.post("/api/sessions/{ref}/archive/restore")
    def archive_restore(ref: str):
        s = get(ref)
        try:
            m = archive.restore(s.session_id)
        except LookupError as e:
            raise HTTPException(404, str(e))
        idx.refresh()
        return {"restored": m["restored"]}

    @app.delete("/api/sessions/{ref}/archive")
    def archive_remove(ref: str, confirm_only_copy: bool = False):
        s = get(ref)
        m = archive.load_manifest(s.session_id)
        if not m:
            raise HTTPException(404, "Not in the archive")
        if archive.state_of(m) == "archive_only" and not confirm_only_copy:
            raise HTTPException(409, "This is the only remaining copy: explicit confirmation required")
        archive.remove(s.session_id)
        idx.refresh()
        return {"ok": True}

    # --- deletion and trash ------------------------------------------------------
    @app.get("/api/sessions/{ref}/delete-check")
    def delete_check(ref: str):
        s = get(ref)
        return trash.check(s, tasks.task_view(s, state))

    @app.post("/api/sessions/{ref}/delete")
    def delete(ref: str, body: DeleteIn):
        s = get(ref)
        task = tasks.task_view(s, state)
        info = trash.check(s, task)
        if info["blocked"]:
            raise HTTPException(409, " ".join(info["blocked"]))
        if info["warnings"] and not body.confirm_warnings:
            raise HTTPException(409, "There are warnings to confirm")
        try:
            m = trash.move_to_trash(s, idx, state, task)
        except (PermissionError, FileExistsError, OSError) as e:
            raise HTTPException(409, str(e))
        return {"session_id": m["session_id"], "title": m["title"]}

    @app.get("/api/trash")
    def trash_list():
        return trash.list_trash()

    @app.post("/api/trash/{ref}/restore")
    def trash_restore(ref: str):
        try:
            m = trash.restore(ref, idx, state)
        except (LookupError, FileExistsError) as e:
            raise HTTPException(409, str(e))
        return {"session_id": m["session_id"], "title": m["title"]}

    @app.delete("/api/trash/{ref}")
    def trash_purge_one(ref: str):
        gone = trash.purge(ref)
        if not gone:
            raise HTTPException(404, "Not in the trash")
        return {"purged": len(gone)}

    @app.delete("/api/trash")
    def trash_purge_all():
        return {"purged": len(trash.purge())}

    @app.post("/api/new")
    def new(body: NewIn):
        try:
            if body.template:
                ns = actions.from_template(body.template, cwd=body.cwd, name=body.name,
                                           prompt=body.prompt, model=body.model,
                                           append_system_prompt=body.append_system_prompt)
            else:
                ns = actions.NewSession(cwd=body.cwd, name=body.name, prompt=body.prompt,
                                        model=body.model,
                                        append_system_prompt=body.append_system_prompt)
            ns.cwd = str(Path(ns.cwd).expanduser())
            if not Path(ns.cwd).is_dir():
                raise FileNotFoundError(f"The folder {ns.cwd} does not exist")
            if body.work_item:
                from . import board, teamboard
                it = board.get(state, body.work_item)
                board.link(state, it["id"], ns.session_id, by=teamboard.me(it["root"]))
                if it["team"]:
                    _board_changed(it["root"])
            if body.parent_remote:
                state.add_link(ns.session_id, body.parent_remote, "handoff")
            if body.parent_id:
                parent = get(body.parent_id)
                state.add_link(ns.session_id, parent.session_id, "handoff")
                if body.close_parent:
                    state.set_status(parent.session_id, "completed")
            if body.mode == "command":
                return {"session_id": ns.session_id, "command": ns.shell_command()}
            if body.mode == "terminal":
                argv = ns.args("interactive")
                argv[0] = actions.claude_bin()
                kind = terminal.open_terminal(ns.cwd, argv, title=ns.name or "Claude")
                return {"session_id": ns.session_id, "terminal": kind}
            if body.mode == "web":
                argv = ns.args("interactive")
                argv[0] = actions.claude_bin()
                t = terms.spawn(argv, ns.cwd, ns.name or "New session", ns.session_id,
                                body.cols, body.rows)
                return {"session_id": ns.session_id, "tid": t.tid}
            if body.mode != "bg":
                raise ValueError("mode must be 'command', 'terminal', 'web' or 'bg'")
            res = actions.start_session(ns, "bg")
            return {"session_id": ns.session_id, "returncode": res.returncode,
                    "output": (res.stdout + res.stderr).strip(),
                    "resume_command": f"cd {ns.cwd} && claude --resume {ns.session_id}"}
        except (ValueError, LookupError, FileNotFoundError, RuntimeError) as e:
            raise HTTPException(400, str(e))

    @app.get("/api/projects")
    def projects():
        """Working folders already used, to suggest them when creating a session."""
        seen: dict[str, str] = {}
        for s in idx.all():
            if s.cwd and s.cwd not in seen:
                seen[s.cwd] = s.last_ts or ""
        return [{"cwd": c, "last_ts": t} for c, t in seen.items()]

    @app.get("/api/templates")
    def templates():
        return actions.load_templates()

    @app.post("/api/templates")
    def save_template(body: TemplateIn):
        actions.save_template(body.key, body.model_dump(exclude={"key"}))
        return actions.load_templates()

    @app.delete("/api/templates/{key}")
    def delete_template(key: str):
        actions.delete_template(key)
        return actions.load_templates()

    # --- session tree ------------------------------------------------------------------
    @app.get("/api/tree")
    def session_tree(all: bool = False):
        from . import tree
        idx.refresh()
        ss = [s for s in idx.all() if s.n_prompts > 0 or all]
        live = set(live_mod.live_sessions())
        forest = tree.build(ss, state.all_links(), only_families=not all)

        def mark(n):
            n["live"] = n["session_id"] in live
            for c in n["children"]:
                mark(c)
        for r in forest:
            mark(r)
        return forest

    @app.get("/api/sessions/{ref}/lineage")
    def session_lineage(ref: str):
        from . import tree
        s = get(ref)
        return tree.lineage(s.session_id, idx.all(), state.all_links())

    # --- sharing (.quirebook/ in the project) ---------------------------------------------------
    import threading
    import time as _time
    net_running: set[str] = set()
    net_last: dict[str, float] = {}
    NET_EVERY = 600                     # seconds between automatic fetch/push of a project

    def _groups():
        from . import projects
        return projects.grouped(idx.all(), state)

    net_again: set[str] = set()

    def _net_sync(root: str, force: bool = False, every: float = NET_EVERY) -> None:
        """Fetch + push of the cards branch, in the background (never blocks a page)."""
        from . import knowledge
        if root in net_running:
            if force:
                net_again.add(root)       # a change made while syncing: once more right after
            return
        if not force and (knowledge.sync_mode() == "manual" or _time.time() - net_last.get(root, 0) < every):
            return
        if not knowledge.is_shared(root) or knowledge.team_settings(root)["storage"] != "branch":
            return
        net_running.add(root)
        net_last[root] = _time.time()

        def run():
            try:
                knowledge.sync_network(root, _groups().get(root, []), state, state.all_links())
            except Exception as e:           # reported on the page, never raised in a thread
                knowledge._net.setdefault(root, {}).update(error=str(e))
            finally:
                net_running.discard(root)
                if root in net_again:
                    net_again.discard(root)
                    _net_sync(root, force=True)
        threading.Thread(target=run, daemon=True).start()

    def _share_sync():
        from . import knowledge
        try:
            groups = _groups()
            res = knowledge.auto_sync(groups, state, state.all_links())
            for root in groups:
                if root.startswith("/") and Path(root).is_dir() and knowledge.project_meta(root):
                    _net_sync(root)
            return res
        except Exception:               # sharing must never break the session list
            return {}

    @app.get("/api/machine")
    def this_machine(request: Request):
        from . import __version__, knowledge
        m = knowledge.machine()
        acc = request.state.access
        return {**m, "quirebook_version": __version__, "remote_mode": remote_mode,
                "access": {"scope": acc["scope"], "local": acc["local"], "downgraded": bool(acc.get("downgraded")),
                           "device": acc["device"]}}

    @app.post("/api/machine")
    def rename_machine(body: TitleIn):
        from . import knowledge
        try:
            return knowledge.rename_machine(body.title)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/sessions/{ref}/private")
    def session_private(ref: str, body: PrivateIn):
        from . import knowledge
        s = get(ref)
        state.set_private(s.session_id, body.private)
        root = _root_of(s)
        if root and knowledge.is_shared(root):
            knowledge.sync_project(root, _groups().get(root, [s]), state, state.all_links())
            _net_sync(root, force=True)
        return {"private": body.private}

    @app.post("/api/sessions/{ref}/assign")
    def session_assign(ref: str, body: AssignIn):
        s = get(ref)
        root = None
        if body.root:
            root = str(Path(body.root).expanduser())
            if not Path(root).is_dir():
                raise HTTPException(400, f"The folder {root} does not exist")
        state.assign(s.session_id, root)
        return {"root": root}

    def _project_root_or_404(root: str):
        projects, groups, live, views, _ = _project_data()
        if root not in groups:
            raise HTTPException(404, "Project not found")
        return projects, groups, live, views

    @app.get("/api/project/knowledge")
    def project_knowledge(root: str):
        from . import knowledge
        _, groups, *_ = _project_root_or_404(root)
        local_ids = {s.session_id for s in groups[root]}
        private = state.private_ids()
        initialised = knowledge.project_meta(root) is not None
        if initialised and knowledge.is_shared(root):
            _net_sync(root)               # at most every 10 minutes, in the background
        settings = knowledge.team_settings(root) if initialised else dict(knowledge.TEAM_DEFAULTS)
        team = knowledge.team(root)
        if not settings["show_costs"]:
            for r in team:
                r.pop("cost_usd", None)
        return {"shared": knowledge.is_shared(root), "initialised": initialised,
                "settings": settings, "personal": knowledge.personal_policy(root),
                "effective": knowledge.effective_policy(root),
                "machine": knowledge.machine(), "machines": knowledge.machines(root),
                "others": knowledge.other_cards(root, local_ids), "team": team,
                "cards": len(knowledge.cards(root)),
                "published": [s.session_id for s in groups[root] if s.session_id in state.published_ids()],
                "sync": {**knowledge.sync_status(root), "mode": knowledge.sync_mode(),
                         "running": root in net_running,
                         "push": knowledge.push_target(root, check_visibility=False)} if initialised else None,
                "to_review": [{"session_id": s.session_id, "title": s.title, "last_ts": s.last_ts}
                              for s in knowledge.to_review(root, groups[root], state)],
                "private": [s.session_id for s in groups[root] if s.session_id in private]}

    @app.post("/api/project/name")
    def project_rename(body: RenameIn):
        from . import identity
        _project_root_or_404(body.root)
        try:
            return {"name": identity.rename(body.root, body.name)}
        except (ValueError, LookupError) as e:
            raise HTTPException(400, str(e))

    @app.post("/api/project/team")
    def project_team(body: TeamIn):
        from . import knowledge
        _, groups, *_ = _project_root_or_404(body.root)
        try:
            settings = knowledge.set_team_settings(body.root, share_policy=body.share_policy,
                                                   show_costs=body.show_costs,
                                                   allow_transcripts=body.allow_transcripts,
                                                   storage=body.storage, wip_limit=body.wip_limit)
            if body.personal is not None:
                knowledge.set_personal_policy(body.root, body.personal or None)
            if body.sync_mode:
                knowledge.set_sync_mode(body.sync_mode)
        except ValueError as e:
            raise HTTPException(409 if "not initialised" in str(e) else 400, str(e))
        res = knowledge.sync_project(body.root, groups[body.root], state, state.all_links()) \
            if knowledge.is_shared(body.root) else {}
        if res:
            _net_sync(body.root, force=True)
        return {"settings": settings, "personal": knowledge.personal_policy(body.root),
                "effective": knowledge.effective_policy(body.root), **res}

    def _root_of(s) -> str | None:
        from . import projects
        for root, ss in projects.grouped([s], state).items():
            return root
        return None

    @app.get("/api/sessions/{ref}/card")
    def session_card_preview(ref: str):
        """Exactly what would be shared for this session (for the review before publishing)."""
        from . import knowledge
        s = get(ref)
        root = _root_of(s)
        if not root or knowledge.project_meta(root) is None:
            raise HTTPException(409, "The session's project is not initialised: sharing needs `qb init`")
        status, _ = tasks.effective_status(s, state.get(s.session_id))
        open_items = [i for i in tasks.items(s, state.done_keys(s.session_id)) if not i["done"]]
        c = knowledge.card(s, root, status, open_items)
        if not knowledge.team_settings(root)["show_costs"]:
            c.pop("cost_usd", None); c.pop("tokens", None)
        return {"root": root, "policy": knowledge.effective_policy(root), "card": c,
                "storage": knowledge.team_settings(root)["storage"],
                "published": s.session_id in state.published_ids(),
                "private": s.session_id in state.private_ids()}

    @app.post("/api/sessions/{ref}/publish")
    def session_publish(ref: str, body: PublishIn):
        from . import knowledge
        s = get(ref)
        root = _root_of(s)
        if not root or knowledge.project_meta(root) is None:
            raise HTTPException(409, "The session's project is not initialised: sharing needs `qb init`")
        if body.published and knowledge.effective_policy(root) == "off":
            raise HTTPException(409, "Sharing is off for this project")
        if body.published and not s.ai_summary:
            raise HTTPException(409, "Summarise the session first: the card is made from its summary")
        state.set_published(s.session_id, body.published)
        res = knowledge.sync_project(root, _groups().get(root, [s]), state, state.all_links())
        _net_sync(root, force=True)       # the team sees it without anyone running git
        out = {"published": body.published, **res}
        if knowledge.team_settings(root)["storage"] == "branch":
            from . import gitsync
            url = gitsync.remote_url(root)
            out["push"] = {"url": url, "approved": knowledge.push_approved(root, url), "root": root}
        return out

    @app.post("/api/project/sync")
    def project_sync(body: SyncIn):
        """Sync now (waits for the result, for the button and the CLI)."""
        from . import knowledge
        _project_root_or_404(body.root)
        if body.root in net_running:
            raise HTTPException(409, "A sync of this project is already running")
        if body.approve:
            try:
                knowledge.approve_push(body.root)
            except ValueError as e:
                raise HTTPException(400, str(e))
        net_running.add(body.root)
        try:
            res = knowledge.sync_network(body.root, _groups().get(body.root, []), state, state.all_links())
        finally:
            net_running.discard(body.root)
            net_last[body.root] = _time.time()
        return res

    @app.get("/api/project/push-target")
    def project_push_target(root: str):
        """Where the cards would be sent, and whether that is already confirmed (asked before the first push)."""
        from . import knowledge
        _project_root_or_404(root)
        return knowledge.push_target(root)

    @app.post("/api/project/push-approval")
    def project_push_revoke(body: SyncIn):
        """Stop sending (the next push asks again)."""
        from . import knowledge
        _project_root_or_404(body.root)
        knowledge.approve_push(body.root, False)
        return knowledge.push_target(body.root, check_visibility=False)

    # --- board --------------------------------------------------------------------------------
    def _board_data():
        from . import board, projects
        idx.refresh()
        ss = idx.all()
        root_of = {s.session_id: root for root, group in projects.grouped(ss, state).items()
                   for s in group}
        return board, ss, root_of

    BOARD_NET_EVERY = 60                # while the board is open: the team's changes within a minute

    def _board_changed(root: str | None) -> None:
        """A team card changed here: onto the branch now, to the team in the background."""
        from . import knowledge
        if not root or not knowledge.is_shared(root):
            return
        try:
            knowledge.sync_project(root, _groups().get(root, []), state, state.all_links(), wait=False)
        except OSError:
            return
        _net_sync(root, force=True)       # if one is running, it runs once more right after

    @app.get("/api/board")
    def board_view(all_done: bool = False):
        from . import knowledge, teamboard
        board, ss, root_of = _board_data()
        projects_ = sorted({r for r in root_of.values() if r})
        for root in {r for r in projects_ if r.startswith("/") and Path(r).is_dir()}:
            if teamboard.shareable(root):               # the team's cards in, before showing them
                try:
                    knowledge.sync_project(root, _groups().get(root, []), state, state.all_links(), wait=False)
                except Exception:
                    pass
                _net_sync(root, every=BOARD_NET_EVERY)
        live = trash.live_session_ids()
        live |= {s.session_id for s in ss if actions.is_probably_live(s, live)}
        v = board.view(ss, state, live, root_of, None if all_done else board.DONE_VISIBLE_DAYS)
        from .archive import settings
        v["wip_limit"] = settings().get("wip_limit", 3)
        v["projects"] = sorted(set(projects_) | {c["root"] for col in v["columns"] for c in col["cards"] if c["root"]})
        from .identity import display_name
        v["project_names"] = {r: display_name(r) for r in v["projects"]}
        return teamboard.decorate(v, state)

    def _board_call(fn, *a, **kw):
        from . import teamboard
        try:
            return fn(*a, **kw)
        except teamboard.Taken as e:
            raise HTTPException(409, {"message": str(e), "ask": f"{e}. Take it anyway?", "flag": "force"})
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    def _wip_or_409(item_id: str, col: str | None = None, person: dict | None = None, force: bool = False):
        from . import teamboard
        msg = None if force else _board_call(teamboard.wip_warning, state, item_id, col, person)
        if msg:
            raise HTTPException(409, {"message": msg, "ask": msg + " (Go over the limit?)", "flag": "over_wip"})

    @app.post("/api/board/cards")
    def board_add(body: CardIn):
        from . import board, teamboard
        root = body.root or None
        team = body.team if body.team is not None else teamboard.default_team(root)
        if team and not teamboard.shareable(root):
            raise HTTPException(400, "Sharing is off for this project (team rules)" if root
                                else "Choose a project: team cards belong to a project")
        it = _board_call(board.add, state, body.title or "", body.col, root, body.notes,
                         team=team, author=teamboard.me(root))
        if it["team"]:
            _board_changed(root)
        return it

    @app.post("/api/board/cards/{item_id}")
    def board_update(item_id: str, body: CardIn):
        from . import board, teamboard
        it = _board_call(board.get, state, item_id)
        if body.team is False and it["team"]:           # off the team board first (keeps its project)
            it = _board_call(teamboard.set_team, state, it["id"], False)
            _board_changed(it["root"])
        it = _board_call(board.update, state, it["id"], body.title, body.notes,
                         body.root or None, body.clear_root, by=teamboard.me(it["root"]))
        if body.team and not it["team"]:
            it = _board_call(teamboard.set_team, state, it["id"], True)
        if it["team"]:
            _board_changed(it["root"])
        return it

    @app.post("/api/board/cards/{item_id}/move")
    def board_move(item_id: str, body: MoveIn):
        from . import board, teamboard
        it = _board_call(board.get, state, item_id)
        person = body.assignee.model_dump() if body.assign and body.assignee else None
        if body.assign and it["team"]:
            if person and it["assignee_id"] and it["assignee_id"] != person["id"] \
                    and it["assignee_id"] != teamboard.me(it["root"])["id"] and not body.force:
                raise HTTPException(409, {"message": f"{it['assignee_name']} has this card",
                                          "ask": f"{it['assignee_name']} has this card. Give it to "
                                                 f"{person.get('name') or 'nobody'} anyway?", "flag": "force"})
            if person:
                _wip_or_409(it["id"], body.col, person, body.over_wip)
            _board_call(teamboard.assign, state, it["id"], person, True)
        elif body.assign and person and person["id"] not in (teamboard.me(it["root"])["id"],):
            raise HTTPException(400, "Personal cards are only yours: put it on the team board to give it to someone")
        else:
            _wip_or_409(it["id"], body.col, None, body.over_wip)
        it = _board_call(board.move, state, it["id"], body.col, body.before, by=teamboard.me(it["root"]))
        if it["team"]:
            _board_changed(it["root"])
        return it

    @app.post("/api/board/cards/{item_id}/claim")
    def board_claim(item_id: str, body: ClaimIn):
        """I'll take it (take=False: give it back)."""
        from . import board, teamboard
        it = _board_call(board.get, state, item_id)
        who = teamboard.me(it["root"])
        if body.take:
            if it["team"] and it["assignee_id"] and it["assignee_id"] != who["id"] and not body.force:
                _board_call(teamboard.assign, state, it["id"], who)        # raises Taken: asked first
            _wip_or_409(it["id"], None, who, body.over_wip)
        it = _board_call(teamboard.assign, state, it["id"], who if body.take else None, body.force)
        _board_changed(it["root"])
        return it

    @app.post("/api/board/cards/{item_id}/delete")
    def board_delete(item_id: str):
        from . import board, teamboard
        it = _board_call(board.get, state, item_id)
        _board_call(board.remove, state, it["id"], by=teamboard.me(it["root"]))
        if it["team"]:
            _board_changed(it["root"])
        return {"deleted": item_id}

    @app.post("/api/board/proposals/accept")
    def board_accept(body: ProposalIn):
        board, ss, root_of = _board_data()
        from . import teamboard
        s = get(body.session_id)
        root = root_of.get(s.session_id)
        it = _board_call(board.accept, state, s, body.key, root, body.col)
        if teamboard.default_team(root):                # project rule "auto": straight to the team
            it = _board_call(teamboard.set_team, state, it["id"], True)
            _board_changed(root)
        return it

    @app.post("/api/board/proposals/dismiss")
    def board_dismiss(body: ProposalIn):
        from . import board
        board.dismiss(state, get(body.session_id).session_id, body.key)
        return {"dismissed": body.key}

    @app.get("/api/board/cards/{item_id}/start")
    def board_start(item_id: str):
        """What to start a session on the card with (shown in the new-session dialog first)."""
        board, ss, root_of = _board_data()
        it = _board_call(board.get, state, item_id)
        by_id = {s.session_id: s for s in ss}
        linked = [by_id[x] for x in board.links(state).get(it["id"], []) if x in by_id]
        source = by_id.get(it["source_session"]) if it["source_session"] else None
        cwd = it["root"] or (source.cwd if source else None) or (linked[-1].cwd if linked else None)
        from . import knowledge, teamboard
        shared = []
        if it["team"] and it["root"]:
            by_card = {c["session_id"]: c for c in knowledge.cards(it["root"])}
            shared = [by_card[x] for x in board.team_sessions(it) if x in by_card and x not in by_id]
        who = teamboard.me(it["root"])
        return {"work_item": it["id"], "cwd": cwd or "", "name": it["title"][:80],
                "prompt": board.start_prompt(it, linked, source, state, shared),
                "taken_by": it["assignee_name"] if it["team"] and it["assignee_id"]
                and it["assignee_id"] != who["id"] else None,
                "wip": teamboard.wip_warning(state, it["id"], "doing", who if it["team"] else None)}

    @app.post("/api/project/share")
    def project_share(body: ShareIn):
        from . import knowledge
        _, groups, *_ = _project_root_or_404(body.root)
        try:
            knowledge.set_shared(body.root, body.on, body.policy)
        except ValueError as e:
            raise HTTPException(409, str(e))
        res = knowledge.sync_project(body.root, groups[body.root], state, state.all_links()) if body.on else {}
        return {"shared": body.on, **res}

    @app.get("/api/project/handoff")
    def project_card_handoff(root: str, id: str):
        from . import knowledge
        _project_root_or_404(root)
        try:
            c = knowledge.find_card(root, id)
        except LookupError as e:
            raise HTTPException(404, str(e))
        base = c.get("title") or c["session_id"][:8]
        return {"parent_remote": c["session_id"], "parent_title": base, "cwd": root,
                "name": f"{base} – follow-up", "prompt": knowledge.handoff_prompt(c), "stale": False}

    # --- reorganising --------------------------------------------------------------------
    @app.get("/api/reorg")
    def reorg_suggestions():
        from . import reorg
        _, groups, live, views, _ = _project_data()
        return reorg.suggestions(idx.all(), groups, {k: v["status"] for k, v in views.items()},
                                 live, state.assigned())

    # --- other machines (remote) ----------------------------------------------------------
    def _local_only(request: Request):
        if not _is_local(request):
            raise HTTPException(403, "Only from this machine's own browser")

    @app.get("/api/remote-access")
    def remote_access(request: Request):
        local = _is_local(request)
        d = remote.load()
        return {"remote_mode": remote_mode, "hosts": d["hosts"], "key_set": bool(d.get("key")),
                "key": d.get("key") if local else None, "local": local,
                "devices": remote.devices() if local else None, "idle_days": remote.DEVICE_IDLE_DAYS,
                "requests": remote.requests() if local else None,
                "allow_http_run": allow_http_run}

    @app.delete("/api/remote-access/devices/{dev_id}")
    def remote_revoke(request: Request, dev_id: str):
        _local_only(request)
        try:
            return {"revoked": remote.revoke(dev_id)}
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/remote-access/requests")
    def remote_requests(request: Request):
        _local_only(request)
        return remote.requests()

    @app.post("/api/remote-access/requests/{req_id}")
    def remote_decide(request: Request, req_id: str, body: ScopeIn):
        """Approve a device's sign-in request with a scope, or deny it (scope null)."""
        _local_only(request)
        try:
            return remote.decide(req_id, body.scope)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/remote-access/devices/{dev_id}/scope")
    def remote_set_scope(request: Request, dev_id: str, body: ScopeIn):
        _local_only(request)
        try:
            return remote.set_scope(dev_id, body.scope or "")
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/remote-access/devices/revoke-all")
    def remote_revoke_all(request: Request):
        _local_only(request)
        return {"revoked": remote.revoke(all=True)}

    @app.post("/api/remote-access/qr")
    def remote_qr(request: Request, body: QrIn):
        _local_only(request)
        try:
            link = remote.signin_link(body.host or None)
        except (LookupError, ValueError) as e:
            raise HTTPException(400, str(e))
        return {**link, "svg": remote.qr_svg(link["url"])}

    @app.post("/api/remote-access/key")
    def remote_new_key(request: Request):
        _local_only(request)
        return {"key": remote.rotate_key()}

    @app.post("/api/remote-access/hosts")
    def remote_add_host(request: Request, body: HostIn):
        _local_only(request)
        try:
            return {"hosts": remote.allow_host(body.host)}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/remote-access/hosts/{host}")
    def remote_del_host(request: Request, host: str):
        _local_only(request)
        return {"hosts": remote.disallow_host(host)}

    @app.get("/api/remotes")
    def remotes_list():
        return [remote.public(r) for r in remote.remotes()]

    @app.post("/api/remotes")
    def remotes_add(request: Request, body: RemoteIn):
        _local_only(request)
        try:
            return remote.add_remote(body.name, body.url, body.key)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/remotes/{name}")
    def remotes_del(request: Request, name: str):
        _local_only(request)
        try:
            remote.remove_remote(name)
        except LookupError as e:
            raise HTTPException(404, str(e))
        return {"ok": True}

    @app.get("/api/remotes/{name}")
    def remotes_overview(name: str):
        try:
            return remote.overview(remote.get_remote(name))
        except LookupError as e:
            raise HTTPException(404, str(e))

    # --- team templates -----------------------------------------------------------------
    @app.get("/api/team-templates")
    def team_templates():
        from . import projinit
        return {"dirs": [str(d) for d in projinit.team_template_dirs()]}

    @app.post("/api/team-templates")
    def set_team_templates(body: DirsIn, request: Request):
        _local_only(request)            # like the other settings: only from this machine
        from . import projinit
        try:
            return {"dirs": projinit.set_team_template_dirs(body.dirs)}
        except ValueError as e:
            raise HTTPException(400, str(e))

    return app