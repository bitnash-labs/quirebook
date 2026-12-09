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

## Keep it running, open it like an app

`qb serve` lives as long as the terminal that started it. On WSL, closing that terminal window ends
every process started from it (`nohup` and `setsid` included), and the page suddenly says
*This site can't be reached*. Two steps make Quirebook simply be there.

### Open it from an icon

Quirebook can be installed as an app from **Chrome or Edge**: open `http://127.0.0.1:8765`, then use the
install icon at the right of the address bar, or the browser menu:

- Chrome: **⋮ → Cast, save and share → Install page as app…**
- Edge: **⋯ → Apps → Install this site as an app**

It gets its own window, without tabs, and an icon in the Start menu or the dock. On WSL use the Windows
browser: it reaches `127.0.0.1:8765` of WSL directly. If the option is missing, reload the page
(Ctrl+Shift+R): a tab opened before updating Quirebook does not know it can be installed yet.
Firefox on the desktop cannot install sites as apps; Firefox on Android can.

The icon only opens the page: `qb serve` must be running, which is the next step.

### Start it with the machine (Linux, WSL)

A systemd **user service** starts `qb serve` by itself and restarts it if it stops. Paste this whole
block **into your normal shell** (not into an editor, and not in a shell where the repository's `.venv` is
active): the shell fills in the `qb` you use and **your `PATH`** while writing the unit.

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/quirebook.service <<EOF
[Unit]
Description=Quirebook web UI (http://127.0.0.1:8765)

[Service]
ExecStart=$(command -v qb) serve
WorkingDirectory=%h
# Sessions opened in the browser terminal inherit this environment: keep your shell's PATH
Environment="PATH=$PATH"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF
grep -E 'ExecStart|PATH=' ~/.config/systemd/user/quirebook.service
systemctl --user daemon-reload
systemctl --user enable --now quirebook
systemctl --user status quirebook                          # active (running)
```

The `grep` must show real paths: `ExecStart=/home/<you>/.local/bin/qb serve` and a long `PATH=…`. If it
shows `$(command -v qb)` or `$PATH` as written above, the block did not go through the shell and the
service fails with `status=203/EXEC`: paste the block again in a terminal, then run
`systemctl --user daemon-reload` and `systemctl --user restart quirebook`.

Why the `PATH` matters: Claude sessions opened with **▶ Open here** run with the environment of `qb serve`.
A service does not read your shell profile, so with a short `PATH` those sessions would not find
`claude` (if it lives in `~/.npm-global/bin` or `~/.local/bin`), and on WSL they would lose the Windows
commands (`explorer.exe`, `powershell.exe`, …). If you change your `PATH` later, write the unit again.

Then, depending on the system:

- **Linux**: `loginctl enable-linger $USER` starts your user services at boot, even before you log in.
- **WSL**: systemd must be on (`ps -p 1 -o comm=` prints `systemd`; otherwise add `[boot]` /
  `systemd=true` to `/etc/wsl.conf` and run `wsl --shutdown` from Windows). The service starts with the
  distribution, but **WSL stops when its last terminal closes**, and the service with it. Something on the
  Windows side has to start WSL at logon and keep it running: a scheduled task, created from PowerShell
  (`wsl -l -v` shows your distribution's name):

  ```powershell
  $a = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\conhost.exe" `
         -Argument "--headless wsl.exe -d Ubuntu-24.04 --exec /bin/sleep infinity"
  $t = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
  $s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  Register-ScheduledTask -TaskName "Quirebook - keep WSL running" -Action $a -Trigger $t -Settings $s
  Start-ScheduledTask -TaskName "Quirebook - keep WSL running"
  ```

  `sleep infinity` keeps the distribution running; `conhost.exe --headless` keeps the task's window
  hidden; `-ExecutionTimeLimit 0` stops Windows from ending the task after 72 hours. To remove it:
  `Unregister-ScheduledTask -TaskName "Quirebook - keep WSL running"`.

Good to know:

- The service answers **only this computer**, as `qb serve` does by default. Don't add `--remote` to it:
  start remote access by hand when you need it ([Remote access](12-remote.md)), so it is not always open.
- `systemctl --user restart quirebook` (for example after updating Quirebook) closes the terminals open in
  the browser, like stopping `qb serve`; the conversations stay saved.
- Logs: `journalctl --user -u quirebook`. To remove it: `systemctl --user disable --now quirebook` and
  delete the unit file.
- **macOS** (not tested): a `launchd` agent in `~/Library/LaunchAgents/` with `ProgramArguments` set to
  the path of `qb` and `serve`, `RunAtLoad` and `KeepAlive` true, and `PATH` in `EnvironmentVariables`
  for the same reason as above.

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
