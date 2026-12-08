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


class DirsIn(BaseModel):
    dirs: list[str] = []


class TemplateIn(BaseModel):
    key: str
    cwd: str | None = None
    name: str | None = None
    prompt: str | None = None
    model: str | None = None
    append_system_prompt: str | None = None


LOGIN_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Quirebook · sign in</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font:15px system-ui,sans-serif;background:#f6f5f1;display:grid;place-items:center;height:100vh;margin:0}
form{background:#fff;padding:28px;border-radius:12px;box-shadow:0 2px 12px #0002;width:340px}
input{width:100%;box-sizing:border-box;padding:9px;margin:12px 0;font:inherit;border:1px solid #ccc;border-radius:8px}
button{padding:9px 16px;font:inherit;border:0;border-radius:8px;background:#c96442;color:#fff;cursor:pointer}
.err{color:#b3261e}</style></head><body><form method="post" action="/login">
<b>Quirebook</b><div>Access key of this machine (<code>qb remote key</code>)</div>
<input type="password" name="key" autofocus autocomplete="current-password">{error}
<button>Sign in</button></form></body></html>"""


def create_app(remote_mode: bool = False) -> FastAPI:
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

    def _authorized(headers, cookies, client_host: str | None) -> bool:
        if remote.is_local(headers.get("host"), client_host):
            return True                 # this machine's own browser, as before
        return remote_mode and remote.key_ok(remote.request_key(headers, cookies))

    def _login_cookie(resp, key: str, secure: bool):
        resp.set_cookie(remote.COOKIE, key, httponly=True, samesite="strict", secure=secure,
                        max_age=90 * 86400)
        return resp

    @app.middleware("http")
    async def local_only(request: Request, call_next):     # (security_headers wraps this)
        # Blocks DNS rebinding: only accepts requests addressed to localhost
        # (or, with --remote, to the host names allowed in remote.json).
        if not _host_ok(request.headers.get("host")):
            return JSONResponse({"detail": "host not allowed"}, status_code=403)
        client = request.client.host if request.client else None
        if request.url.path != "/login" and not _authorized(request.headers, request.cookies, client):
            if request.method == "GET" and not request.url.path.startswith(("/api/", "/static/")):
                return RedirectResponse("/login", status_code=303)
            return JSONResponse({"detail": "access key required"}, status_code=401)
        if request.url.path == "/login":
            return await call_next(request)
        # Requests that change something must carry the X-Quirebook header: another site
        # open in the browser cannot add it without a CORS preflight, which fails here.
        if request.method not in ("GET", "HEAD", "OPTIONS") and "1" not in (request.headers.get("x-quirebook"), request.headers.get("x-cbs")):
            return JSONResponse({"detail": "request not allowed"}, status_code=403)
        return await call_next(request)

    # Added after local_only, so it wraps it: its own refusals get the headers too.
    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        h = resp.headers
        h["X-Frame-Options"] = "DENY"                     # no clickjacking from other sites
        h["Content-Security-Policy"] = ("frame-ancestors 'none'; base-uri 'none'; "
                                        "object-src 'none'; form-action 'self'")
        h["X-Content-Type-Options"] = "nosniff"
        h["Referrer-Policy"] = "no-referrer"               # the sign-in link carries the key
        if request.url.path.startswith("/api/") or request.url.path == "/login":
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
        return FileResponse(STATIC / "index.html")

    @app.get("/login")
    def login_page(request: Request, key: str = ""):
        if not remote_mode:
            return RedirectResponse("/", status_code=303)
        if key:                                         # link printed by `qb serve --remote`
            if remote.key_ok(key):
                return _login_cookie(RedirectResponse("/", status_code=303), key,
                                     request.url.scheme == "https")
            return HTMLResponse(LOGIN_PAGE.replace("{error}", '<p class="err">Wrong key.</p>'), 401)
        return HTMLResponse(LOGIN_PAGE.replace("{error}", ""))

    @app.post("/login")
    async def login(request: Request):
        if not remote_mode:
            return RedirectResponse("/", status_code=303)
        form = (await request.body()).decode()
        from urllib.parse import parse_qs
        key = (parse_qs(form).get("key") or [""])[0]
        if not remote.key_ok(key):
            return HTMLResponse(LOGIN_PAGE.replace("{error}", '<p class="err">Wrong key.</p>'), 401)
        return _login_cookie(RedirectResponse("/", status_code=303), key, request.url.scheme == "https")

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
        return [t.info() for t in terms.terms.values()]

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
        client = ws.client.host if ws.client else None
        if (not _host_ok(host) or origin.netloc != host or origin.scheme not in schemes
                or not _authorized(ws.headers, ws.cookies, client)
                or token != terms.token or tid not in terms.terms):
            await ws.close(code=1008)
            return
        t = terms.terms[tid]
        await ws.accept()
        q: asyncio.Queue = asyncio.Queue()
        await ws.send_json({"t": "o", "d": t.buffer})       # what has happened so far
        if t.exit_code is not None:
            await ws.send_json({"t": "x", "code": t.exit_code})
        t.clients.add(q)

        async def sender():
            while True:
                await ws.send_json(await q.get())
        task = asyncio.create_task(sender())
        first_size = True
        try:
            while True:
                msg = await ws.receive_json()
                if msg.get("t") == "i" and isinstance(msg.get("d"), str):
                    terms.write(t, msg["d"])
                elif msg.get("t") == "r":
                    cols, rows = int(msg.get("cols", 0)), int(msg.get("rows", 0))
                    if first_size:          # just (re)connected: make Claude redraw
                        first_size = False
                        await terms.redraw(t, cols, rows)
                    else:
                        terms.resize(t, cols, rows)
        except (WebSocketDisconnect, RuntimeError, ValueError):
            pass
        finally:
            task.cancel()
            t.clients.discard(q)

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
        return {"pending": views,
                "needs_summary": [{"session_id": s.session_id, "title": s.title,
                                   "stale": bool(s.ai_summary)}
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
        registered = [p["root"] for p in state.registered_projects()]
        return projects, projects.group(ss, registered, state.assigned()), live, views, pending_ids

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
        registered = [p["root"] for p in state.registered_projects()]
        return projects.group(idx.all(), registered, state.assigned())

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
    def this_machine():
        from . import __version__, knowledge
        m = knowledge.machine()
        return {**m, "quirebook_version": __version__, "remote_mode": remote_mode}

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
        registered = [p["root"] for p in state.registered_projects()]
        for root, ss in projects.group([s], registered, state.assigned()).items():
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
        registered = [p["root"] for p in state.registered_projects()]
        root_of = {s.session_id: root for root, group in projects.group(ss, registered, state.assigned()).items()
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
        client = request.client.host if request.client else None
        if not remote.is_local(request.headers.get("host"), client):
            raise HTTPException(403, "Only from this machine's own browser")

    @app.get("/api/remote-access")
    def remote_access(request: Request):
        client = request.client.host if request.client else None
        local = remote.is_local(request.headers.get("host"), client)
        d = remote.load()
        return {"remote_mode": remote_mode, "hosts": d["hosts"], "key_set": bool(d.get("key")),
                "key": d.get("key") if local else None, "local": local}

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