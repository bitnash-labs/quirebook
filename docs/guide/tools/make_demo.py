"""Builds the guide's sandbox: a fake home with Claude Code sessions, projects, summaries,
board cards, an archive and a trash. Run it through tools/make_demo.sh, which sets HOME to
the sandbox and puts a fake `claude` first in PATH: your real ~/.claude is never read or written.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path(os.environ["HOME"])
assert str(HOME) == "/home/demo", "run through tools/make_demo.sh (HOME must be the sandbox)"
CLAUDE = HOME / ".claude"
WORK = HOME / "work"
NOW = datetime.now(timezone.utc)
MODEL = "claude-opus-5-5"


def sid(n: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"quirebook-guide/{n}"))


def ts(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def encode(cwd: Path) -> str:
    from quirebook.paths import encode_cwd
    return encode_cwd(str(cwd))


def session(n, cwd, prompts, *, minutes_ago, cost, ctx_end=60_000, edits=(), branch="main",
            title=None, forked_from=None, gap=6):
    """A plausible transcript: the context grows from ~38k to ctx_end along the answers."""
    s = sid(n)
    lines = [{"type": "permission-mode", "permissionMode": "default", "sessionId": s}]
    if forked_from:
        lines.append({"type": "derived-from", "sessionId": s,
                      "sessions": [{"id": sid(forked_from), "via": "fork"}]})
    k = len(prompts)
    for i, p in enumerate(prompts):
        t = ts(minutes_ago + (k - 1 - i) * gap)
        ctx = int(38_000 + (ctx_end - 38_000) * (i + 1) / k)
        lines.append({"type": "user", "message": {"role": "user", "content": p}, "origin": {"kind": "human"},
                      "cwd": str(cwd), "timestamp": t, "sessionId": s, "gitBranch": branch,
                      "version": "2.1.337", "uuid": str(uuid.uuid4())})
        content = [{"type": "text", "text": f"Done: {p.lower()[:60]}. Here is what I changed and why."}]
        for f in edits[i::k] if edits else ():
            content.append({"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:20], "name": "Edit",
                            "input": {"file_path": str(cwd / f), "old_string": "a", "new_string": "b"}})
        content.append({"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:20], "name": "Bash",
                        "input": {"command": "uv run pytest -q"}})
        lines.append({"type": "assistant", "message": {"id": f"msg_{s[:8]}_{i}", "model": MODEL, "role": "assistant",
                      "content": content, "usage": {"input_tokens": 12, "output_tokens": 900,
                                                    "cache_read_input_tokens": ctx - 3_000,
                                                    "cache_creation_input_tokens": 3_000}},
                      "cwd": str(cwd), "timestamp": t, "sessionId": s, "uuid": str(uuid.uuid4())})
    lines.append({"type": "ai-title", "aiTitle": prompts[0][:60] if prompts else "Empty session", "sessionId": s})
    if title:
        lines.append({"type": "custom-title", "customTitle": title, "sessionId": s})
    lines.append({"type": "cost-state", "sessionId": s, "totalCostUSD": cost, "totalLinesAdded": 40 * k})
    d = CLAUDE / "projects" / encode(cwd)
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{s}.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    stamp = (NOW - timedelta(minutes=minutes_ago)).timestamp()
    os.utime(f, (stamp, stamp))
    return s


def qb(*args, check=True):
    exe = Path(os.environ["QB_VENV"]) / "bin" / "qb"
    r = subprocess.run([str(exe), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise SystemExit(f"qb {' '.join(args)} failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout


def main():
    for old in HOME.iterdir():  # HOME is a mount point: empty it, don't remove it
        shutil.rmtree(old) if old.is_dir() and not old.is_symlink() else old.unlink()
    for d in (CLAUDE / "projects", CLAUDE / "sessions", WORK):
        d.mkdir(parents=True)
    (HOME / ".gitconfig").write_text("[user]\n\tname = Demo User\n\temail = demo@example.com\n"
                                     "[init]\n\tdefaultBranch = main\n")
    (CLAUDE / "settings.json").write_text(json.dumps({"cleanupPeriodDays": 30, "model": "opus"}, indent=2))

    # --- projects -----------------------------------------------------------------------------
    shop, blog, notes = WORK / "shop-api", WORK / "blog", WORK / "notes"
    qb("init", str(shop), "-t", "python", "-d", "REST API for the online shop", "-y")
    subprocess.run(["git", "-C", str(shop), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(shop), "commit", "-qm", "Initial commit"], check=True)
    blog.mkdir()
    (blog / "index.html").write_text("<h1>Blog</h1>\n")
    notes.mkdir()
    (shop / "src").mkdir(exist_ok=True)
    for f in ("src/auth.py", "src/orders.py", "src/pagination.py", "tests/test_auth.py"):
        (shop / f).parent.mkdir(parents=True, exist_ok=True)
        (shop / f).write_text("# demo\n")
    mem = CLAUDE / "projects" / encode(shop) / "memory"
    mem.mkdir(parents=True)
    (mem / "MEMORY.md").write_text("- [API conventions](api-conventions.md) — error format and pagination\n")
    (mem / "api-conventions.md").write_text("---\nname: api-conventions\n---\nErrors are JSON {code, message}.\n")

    # --- sessions -------------------------------------------------------------------------------
    S = {}
    S["setup"] = session(1, shop, ["Set up the project: FastAPI, uv, pytest and a GitHub Actions CI",
                                   "Add a health endpoint and its test", "Make the CI cache the uv downloads"],
                         minutes_ago=6 * 24 * 60, cost=4.10, ctx_end=70_000, edits=("src/orders.py",))
    S["auth"] = session(2, shop, ["Add JWT authentication to the API",
                                  "Users must log in with email and password, tokens last 1 hour",
                                  "Add refresh tokens", "Write the tests for login and refresh",
                                  "The refresh test fails on expired tokens, look into it",
                                  "Protect the /orders endpoints"],
                        minutes_ago=50, cost=18.40, ctx_end=236_000, branch="feature/auth",
                        edits=("src/auth.py", "tests/test_auth.py", "src/orders.py"), gap=25)
    S["fork"] = session(3, shop, ["Try sessions in Redis instead of JWT"], minutes_ago=2 * 24 * 60,
                        cost=3.20, ctx_end=150_000, branch="try/redis", forked_from=2, edits=("src/auth.py",))
    S["pag"] = session(4, shop, ["Pagination returns duplicates on the last page",
                                 "Reproduce it with a test first"],
                       minutes_ago=26 * 60, cost=2.30, ctx_end=80_000, edits=("src/pagination.py", "src/orders.py"))
    S["orders"] = session(5, shop, ["Design the orders model and its migrations", "Add order states and transitions"],
                          minutes_ago=4 * 24 * 60, cost=6.80, ctx_end=120_000, edits=("src/orders.py",))
    S["orders2"] = session(6, shop, ["Continue the orders work from the handoff"], minutes_ago=3 * 24 * 60,
                           cost=1.90, ctx_end=52_000, edits=("src/orders.py",))
    S["home"] = session(7, blog, ["Rewrite the home page: hero, latest posts, newsletter form",
                                  "Make it responsive", "Dark mode with the system preference"],
                        minutes_ago=5 * 60, cost=6.10, ctx_end=110_000, edits=("index.html",))
    S["img"] = session(8, blog, ["Optimise the images of the blog", "Use WebP and lazy loading"],
                       minutes_ago=30 * 60, cost=1.50, ctx_end=75_000, edits=("index.html",))
    S["empty"] = session(9, blog, [], minutes_ago=3 * 24 * 60, cost=0.0)
    S["docker"] = session(10, HOME, ["Why does the shop-api docker image take 2 GB?",
                                     "Use a multi-stage build"],
                          minutes_ago=2 * 24 * 60, cost=7.30, ctx_end=95_000,
                          edits=("work/shop-api/Dockerfile", "work/shop-api/.dockerignore"))
    S["ideas"] = session(11, notes, ["Collect ideas for the next sprint"], minutes_ago=9 * 24 * 60, cost=0.60)
    S["old"] = session(12, notes, ["Draft the release notes for 0.3"], minutes_ago=45 * 24 * 60, cost=0.90)
    S["typo"] = session(13, blog, ["fix typo"], minutes_ago=12 * 24 * 60, cost=0.05)

    # --- index and summaries -------------------------------------------------------------------
    from quirebook.index import Index
    from quirebook.tasks import State
    idx, state = Index(), State()
    idx.refresh()

    def summary(key, n_prompts, **data):
        idx.restore_summary(S[key], {"events_count": 10, "n_prompts": n_prompts, "model": "haiku",
                                     "cost_usd": 0.004, "created_at": ts(30), "data": data})

    summary("setup", 3, title="Project setup and CI", goal="Start the shop API with a working CI.",
            summary="FastAPI app managed with uv, pytest, and a GitHub Actions workflow that caches uv.",
            status="completed", outcome="CI green in 1m40s.", next_steps=[], open_questions=[], topics=["ci", "setup"])
    summary("auth", 6, title="JWT authentication", goal="Log in with email and password, protect the API.",
            summary="Login and refresh endpoints with JWT; tests written; refresh of expired tokens fixed.",
            status="in_progress", outcome="Login works, /orders still open to everyone.",
            next_steps=["Protect the /orders endpoints with the auth dependency",
                        "Add rate limiting to /login", "Document the auth flow in the README"],
            open_questions=["Should refresh tokens be revocable?"], topics=["auth", "jwt", "security"])
    summary("fork", 1, title="Redis sessions experiment", goal="Compare server sessions in Redis with JWT.",
            summary="A prototype with Redis sessions; it works but adds a service to run.",
            status="abandoned", outcome="Staying with JWT.", next_steps=[], open_questions=[], topics=["auth"])
    summary("pag", 2, title="Pagination duplicates", goal="Fix duplicated items on the last page.",
            summary="Reproduced with a test: ordering by created_at is not unique.",
            status="blocked", outcome="Needs a decision on the sort key.",
            next_steps=["Order by (created_at, id) everywhere", "Add the composite index"],
            open_questions=["Is a migration on the live database OK this week?"], topics=["bug", "database"])
    summary("orders", 2, title="Orders model", goal="Design orders and their states.",
            summary="Order model, migrations and the state machine (new → paid → shipped).",
            status="completed", outcome="Continued in a new session with a handoff.",
            next_steps=[], open_questions=[], topics=["orders"])
    summary("orders2", 1, title="Orders: cancellation", goal="Let customers cancel unpaid orders.",
            summary="Cancellation endpoint for unpaid orders.", status="in_progress", outcome="Endpoint ready.",
            next_steps=["Refund paid orders", "Email the customer when an order is cancelled"],
            open_questions=[], topics=["orders"])
    summary("home", 2, title="New blog home page", goal="A modern, responsive home page.",
            summary="Hero, latest posts and newsletter form; responsive layout done.",
            status="in_progress", outcome="Dark mode still to do.",
            next_steps=["Dark mode with prefers-color-scheme", "Check contrast in dark mode"],
            open_questions=[], topics=["frontend", "css"])
    summary("docker", 2, title="Smaller docker image", goal="Shrink the shop-api image.",
            summary="Multi-stage build and .dockerignore: from 2 GB to 180 MB.", status="completed",
            outcome="Image at 180 MB.", next_steps=[], open_questions=[], topics=["docker"])
    summary("ideas", 1, title="Sprint ideas", goal="Collect ideas.", summary="A list of ideas for the sprint.",
            status="exploratory", outcome="", next_steps=[], open_questions=[], topics=["planning"])

    state.add_link(S["orders2"], S["orders"], "handoff")
    state.set_note(S["auth"], "Ask Marta about token revocation before merging.")

    # --- board ---------------------------------------------------------------------------------
    qb("board", "accept", S["auth"][:8], "1", "--col", "todo")
    qb("board", "accept", S["home"][:8], "1")
    qb("board", "add", "Prepare the 0.3 release", "-p", str(shop))
    qb("board", "add", "Write the privacy page", "-p", str(blog), "--col", "todo")
    from quirebook import board
    board.init(state)
    for it in board.all_items(state):
        if it["title"].startswith("Protect the /orders"):
            board.move(state, it["id"], "doing")
            board.link(state, it["id"], S["auth"], start=False)
        if it["title"].startswith("Prepare"):
            board.link(state, it["id"], S["orders2"], start=False)

    # --- archive and trash ---------------------------------------------------------------------
    qb("archive", "add", S["setup"][:8], S["auth"][:8])
    qb("rm", S["typo"][:8], "-y")
    qb("project", "shop-api", "--rename", "Shop API")

    # --- Claude Code's own caches, for the Usage page -------------------------------------------
    reset = (NOW + timedelta(hours=3)).isoformat()
    (HOME / ".claude.json").write_text(json.dumps({
        "cachedUsageUtilization": {"fetchedAtMs": int(NOW.timestamp() * 1000), "utilization": {
            "five_hour": {"utilization": 7, "resets_at": reset},
            "seven_day": {"utilization": 29, "resets_at": (NOW + timedelta(days=3)).isoformat()}}},
        "oauthAccount": {"organizationType": "claude_max"}}))
    daily = [{"date": (NOW - timedelta(days=d)).strftime("%Y-%m-%d"), "messageCount": 40 + (d * 37) % 160,
              "sessionCount": 1 + d % 4, "toolCallCount": 30 + (d * 13) % 90}
             for d in range(1, 120) if d % 7 not in (0, 6)]
    (CLAUDE / "stats-cache.json").write_text(json.dumps({
        "lastComputedDate": (NOW - timedelta(days=1)).strftime("%Y-%m-%d"), "dailyActivity": daily,
        "totalSessions": 212, "totalMessages": 9480, "firstSessionDate": (NOW - timedelta(days=119)).isoformat(),
        "longestSession": {"duration": 5 * 3600 * 1000, "messageCount": 410},
        "modelUsage": {MODEL: {"inputTokens": 2_100_000, "outputTokens": 3_400_000,
                               "cacheReadInputTokens": 410_000_000, "cacheCreationInputTokens": 28_000_000},
                       "claude-haiku-5-5": {"inputTokens": 300_000, "outputTokens": 120_000,
                                            "cacheReadInputTokens": 2_000_000, "cacheCreationInputTokens": 400_000}}}))
    print("Sandbox ready:", HOME)
    print({k: v[:8] for k, v in S.items()})


if __name__ == "__main__":
    main()
