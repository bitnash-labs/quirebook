"""Screenshots of the sandbox Quirebook (tools/serve_demo.sh must be running on :8799).

Run it in a normal shell (NOT with env.sh sourced: Playwright needs your real browser cache):
    uv run -q --with playwright==1.65.2 python tools/shoot.py
Only buttons that open dialogs are clicked; every dialog is closed with Escape, so nothing starts.
"""
import sys
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8799/"
IMG = Path(__file__).resolve().parent.parent / "img"
SHOP = "/home/demo/work/shop-api"  # where tools/ns.sh mounts the sandbox
# Nothing of the real machine may appear in a screenshot: checked on every page.
import getpass, os, socket
FORBIDDEN = {s.lower() for s in (getpass.getuser(), socket.gethostname(), os.path.expanduser("~")) if s}
leaks = []
AUTH = "160a08bd"
only = set(sys.argv[1:])
CLOSE_TERMS = """fetch('/api/terminals', {headers: {'X-Quirebook': '1'}}).then(r => r.json())
    .then(l => Promise.all((l.terminals || l).map(t => fetch('/api/terminals/' + (t.tid || t.id),
          {method: 'DELETE', headers: {'X-Quirebook': '1'}}))))"""


def main():
    IMG.mkdir(exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))

        def shot(name, hash_=None, full=False, wait=700, before=None, el=None):
            if only and name not in only:
                return
            if hash_ is not None:
                pg.goto(BASE + hash_)
                pg.wait_for_load_state("networkidle")
            if before:
                before()
            pg.wait_for_timeout(wait)
            target = pg.locator(el).first if el else pg
            target.screenshot(path=str(IMG / f"{name}.png"), **({} if el else {"full_page": full}))
            text = (pg.content() + pg.inner_text("body")).lower()
            leaks.extend(f"{name}: {s}" for s in FORBIDDEN if s in text)
            print("ok", name)
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(200)

        def click(sel):
            return lambda: (pg.locator(sel).first.click(timeout=5000), pg.wait_for_timeout(600))

        shot("01-today", "#/")
        pg.goto(BASE + "#/sessions")
        pg.wait_for_load_state("networkidle")
        sid = pg.evaluate(f"fetch('/api/sessions').then(r => r.json()).then(l => (l.sessions || l).find(s => s.session_id.startsWith('{AUTH}')).session_id)")
        shot("03-session-detail", f"#/session/{sid}", full=True)
        shot("04-session-more", f"#/session/{sid}", before=click("#app .menu > button"))
        shot("05-handoff", f"#/session/{sid}", wait=1500,
             before=click("button[data-act='handoff']"), el="dialog[open]")
        shot("06-palette", "#/", before=lambda: (pg.keyboard.press("Control+k"), pg.keyboard.type("auth"),
                                                 pg.wait_for_timeout(500)))
        shot("07-new-session", "#/", before=lambda: (pg.keyboard.press("n"), pg.wait_for_timeout(500)),
             el="dialog[open]")
        shot("10-board", "#/tasks", full=True)
        shot("11-board-card", "#/tasks", before=click(".bcard, .card[data-card], [data-cid]"), el="dialog[open]")
        shot("12-board-by-session", "#/tasks", full=True, before=click("[data-btab='sessions']"))
        shot("13-board-people", "#/tasks", before=lambda: (click("[data-btab='board']")(), click("[data-bgroup='people']")()))
        shot("21-project", f"#/project/{quote(str(SHOP), safe='')}", full=True, wait=1500)
        shot("22-new-project", "#/projects", before=click("button[data-act='init']"), el="dialog[open]")
        shot("23-rename", f"#/project/{quote(str(SHOP), safe='')}", before=click("[data-act='proj-rename']"),
             el="dialog[open]")
        shot("30-costs", "#/costs", full=True)
        shot("31-tree", "#/tree", full=True)
        shot("32-reorg", "#/reorg", full=True)
        shot("33-usage", "#/usage", full=True)
        shot("34-machines", "#/machines", full=True)
        shot("35-archive", "#/archive", full=True)
        shot("36-trash", "#/trash")
        shot("37-shortcuts", "#/", before=lambda: (pg.keyboard.press("?"), pg.wait_for_timeout(400)))
        # last: it starts the fake `claude` in a browser terminal, then closes it again
        if not only or "08-terminal" in only:
            pg.evaluate(CLOSE_TERMS)       # left over from an interrupted run
            pg.wait_for_timeout(1000)
            # two sessions open, so the tab strip shows: first a second one, then the auth session
            other = pg.evaluate("""fetch('/api/sessions').then(r => r.json()).then(l => (l.sessions || l)
                .find(s => s.session_id.startsWith('0b7aa37f')).session_id)""")
            for s in (other, sid):
                pg.goto(BASE + f"#/session/{s}")
                pg.wait_for_timeout(800)
                pg.locator("[data-act='webterm']").first.click(timeout=5000)
                pg.wait_for_url("**/#/term/*", timeout=5000)
                pg.wait_for_timeout(2500)
            pg.locator("#tstats", has_text="context").wait_for(timeout=15000)  # the stats bar: first poll
            shot("08-terminal", wait=300)
            pg.evaluate(CLOSE_TERMS)
        b.close()
        if errors:
            print("page errors:", errors)
        if leaks:
            raise SystemExit("real machine data on screen: " + ", ".join(leaks))
        print("no real user, path or machine name on any page")


if __name__ == "__main__":
    main()
