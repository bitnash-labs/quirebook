# Quirebook guide

A how-to guide to every Quirebook feature, with use cases and screenshots.
The chapters are in `src/` (they render on GitHub too); `tools/build.py` turns them into a small site.

| Path | Contents |
|---|---|
| `src/*.md` | The chapters, in order |
| `img/` | Screenshots, taken from the sandbox |
| `style.css` | The site's style |
| `tools/` | Sandbox, screenshots and build scripts |
| `sandbox/`, `site/` | Generated, not committed |

## Scripts

Run from the repository root, after `uv sync`:

```bash
docs/guide/tools/make_demo.sh    # (re)builds the sandbox: made-up projects, sessions, cards, archive, trash
docs/guide/tools/serve_demo.sh   # Quirebook on the sandbox: http://127.0.0.1:8799
docs/guide/tools/shell.sh        # a shell where `qb` sees only the sandbox
uv run -q --with playwright==1.65.2 python docs/guide/tools/shoot.py   # retakes the screenshots (serve_demo.sh running)
uv run -q --with markdown python docs/guide/tools/build.py             # builds docs/guide/site/
```

The first three run inside `tools/ns.sh`, an unprivileged Linux user + mount + hostname namespace:
the sandbox is mounted at `/home/demo`, the machine is called `demo-pc`, and a fake `claude` comes
first in `PATH`. Your real `~/.claude` is never read or written, the real Claude Code cannot start,
and no real user name, path or machine name reaches the pages. `shoot.py` checks this on every page
and stops if it finds your user name, home folder or host name.

When a feature changes, update its chapter in `src/`, retake the screenshots it affects
(`shoot.py <name> …`) and rebuild.
