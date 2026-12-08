# Getting started

## Install and run

You need **Claude Code** (installed and signed in), **git** and **[uv](https://docs.astral.sh/uv/)**,
which also installs the right Python by itself. Quirebook is developed and tested on Linux, WSL included;
macOS should work but is less tested.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh     # installs uv (or: brew install uv · pipx install uv)
git clone https://github.com/bitnash-labs/quirebook.git
cd quirebook
uv sync
uv tool install --editable .     # makes `qb` available everywhere
qb ls                            # list sessions, most recent first
qb serve                         # web UI at http://127.0.0.1:8765
```

The command is `qb`; `quirebook` and `cbs` (the old name) also work. The first time, Quirebook
reads every session and saves an index in `~/.cache/quirebook/index.db`; after that it only rereads changed files.

By default `qb serve` only answers this computer. To reach it from other devices, see
[Remote access](12-remote.md).

## The first thing to do: retention

Claude Code deletes transcripts older than `cleanupPeriodDays` days on its own (**30 by default**).
To keep your history:

- **More → Archive → Retention**, or `qb retention set 3650`, raises the limit. Quirebook writes only that key
  in `~/.claude/settings.json`, after saving a copy.
- Or `qb archive auto on` copies every session into Quirebook's archive, outside `~/.claude`.

Details in [Cleanup and retention](09-cleanup.md).

## Moving around quickly

![Ctrl+K: go to any session, project, page or action](../img/06-palette.png)

| Key | What it does |
|---|---|
| **Ctrl+K** | Goes to anything: sessions (searched in their prompts too), projects, pages, actions |
| `/` | Search sessions |
| `n` | New session |
| `g` then a letter | Change page: `g h` Today, `g s` Sessions, `g b` Board, `g o` Projects, `g c` Costs, `g t` Tree, `g r` Tidy up, `g m` Machines, `g u` Usage, `g a` Archive, `g x` Trash |
| `?` | List of shortcuts |

![The shortcuts window (key ?)](../img/37-shortcuts.png)

## Try everything in the sandbox

This guide has a sandbox: a fake home with projects, sessions, summaries, cards, an archive and a trash.
It runs in a closed environment where the home is `/home/demo` and the computer is called `demo-pc`.
The `claude` it finds in the PATH is fake, so nothing can start the real Claude Code, and your
data in `~/.claude` is never read or written.

From the repository, after `uv sync` (Linux, or WSL: the sandbox uses an unprivileged namespace):

```bash
docs/guide/tools/make_demo.sh    # (re)builds the sandbox from scratch
docs/guide/tools/serve_demo.sh   # Quirebook on the sandbox: http://127.0.0.1:8799
```

Your real Quirebook stays on `:8765`; the sandbox one runs on `:8799`. In the sandbox you can click everything:
tick steps, move cards, rename, send to the trash. To start over, run `make_demo.sh` again.

Two limits of the sandbox:

- **Open here**, **In the terminal** and **▶ Start** launch the fake `claude`: in the browser it replays the
  end of the conversation and accepts input, but nothing is sent anywhere. It is there to show the screens, not to work.
- Summaries made with **Summarise** all come out the same, because the fake `claude` writes them.

To use the CLI on the sandbox:

```bash
docs/guide/tools/shell.sh   # a shell where `qb` only sees the sandbox
qb ls
exit                      # back to your own shell
```
