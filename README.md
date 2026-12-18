<p align="center"><img src="docs/logo.svg" width="96" alt="Quirebook logo"></p>

# Quirebook

**Sessions, pending work, handoffs and costs for Claude Code.** A *quire* is a set of sheets
folded together and bound into a book: Quirebook binds your Claude Code sessions into one place
where you find them, see what is left to do, continue them in a fresh session, share them
across machines and people, and keep their cost under control.

The command is `qb` (or `quirebook` in full; `cbs`, the old name, still works). Folders of
earlier names (`~/.local/share/claudebooksession` or `…/quire`, and the same under `~/.config`
and `~/.cache`) are renamed to `quirebook` the first time it runs, unless a server of an
older version is still running.

> [!IMPORTANT]
> **Unofficial, early, use at your own risk.** Quirebook is an independent project, not made,
> endorsed or supported by Anthropic. "Claude" and "Claude Code" are Anthropic's trademarks,
> used here only to say what Quirebook works with. Read the [disclaimer](#disclaimer) before
> using remote access, sharing or deletion.

## Getting started

You need:

- **Claude Code**, installed and signed in (Quirebook reads its sessions and uses `claude` for summaries);
- **git**;
- **[uv](https://docs.astral.sh/uv/)**, which also installs the right Python (3.11 or later) by itself:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh      # Linux, macOS, WSL
# or: brew install uv · pipx install uv
```

Developed and tested on Linux, WSL included; macOS should work but is less tested.

```bash
git clone https://github.com/bitnash-labs/quirebook.git
cd quirebook
uv sync
uv run qb ls                 # list sessions (most recent first)
uv run qb serve              # web UI at http://127.0.0.1:8765
```

To have `qb` available everywhere: `uv tool install --editable .`

To start it with the machine (systemd user service) and open it from an icon (Chrome/Edge can install
the page as an app), see [Keep it running](docs/guide/src/01-getting-started.md#keep-it-running-open-it-like-an-app).

**[The guide](https://bitnash-labs.github.io/quirebook/)** ([source](docs/guide/src/00-introduction.md)) walks through every feature with screenshots and
use cases, and comes with a sandbox to try it all on made-up data ([how](docs/guide/README.md)).

## Privacy: where your data goes

Quirebook reads Claude Code's files where they are and never sends anything by itself. Data
leaves this machine only through three doors, each opened by you:

| | What | When |
|---|---|---|
| **Only here** | Transcripts (read in place; archive copies in `~/.local/share/quirebook`), the index, summaries, personal notes and statuses, personal board cards, private sessions, the remote access key and devices. All folders are readable only by you. | Always |
| **The AI provider** (Anthropic, through your Claude Code account) | To write a summary, `claude -p` receives the session's prompts (up to 4,000 characters each), Claude's replies (shortened), tool names with a short hint (file path or command, up to 80 characters) and the previous summary; very long sessions are cut to ~150,000 characters. It runs with no tools and is not saved as a session. The same conversation already went to Claude when it happened; this sends it again, in part. | Only when you ask for a summary: *Generate summary*, *Summarise* for several sessions, `qb summarize`, or continuing a session that has none yet |
| **Your team** (people with access to the project's git remote) | Session cards: title, author (git `user.name`), machine name, branch, status, goal, summary, outcome, open steps and questions, topics, files touched (relative to the project), cost only if the team allows it. Team board cards: title, notes, column, who took it and who changed it. Machine files: machine name and the project's folder name. Never prompts, replies, transcripts, personal notes or paths outside the project. | Only for projects you initialised and shared (`qb share on`), with the team rule `review` by default: a session goes out after you look at its card and publish it. The first push of a project asks first and says if the repository is public. |

Also worth knowing:

- **Secrets.** Before a card is written, well-known secret formats (API keys `sk-…`, GitHub
  tokens, AWS keys, JWTs, private keys, `password=…`) are replaced with `[redacted]`. This
  lowers the risk, it does not remove it: a secret in an unusual form, or private information
  that is not a secret, can still end up in a summary. With `review`, read the card before
  publishing it; `qb private <id>` keeps a session out for good.
- **Git keeps history.** A card that was shared and then removed or changed is still in the
  history of the `quirebook` branch, and in the clones of whoever already fetched it.
  `qb share purge` removes that history (see [below](#removing-the-history)).
- **Other connections**: to tell you whether a GitHub repository is public, Quirebook asks
  `gh` or `api.github.com` about that repository (owner and name only); remote access and
  *Other machines* only talk to the machines you configured. A device signed in to this
  machine's remote access sees what this machine's browser sees, transcripts included.
- **First messages you start from Quirebook** (handoffs, ▶ Start on a board card, continuing
  a teammate's session) go to Claude like anything you type in Claude Code, and you see them
  before they are sent.

## Commands

| Command | What it does |
|---|---|
| `qb ls [-p project] [-s "words"] [-t tag]` | list with cost, prompts and context size |
| `qb show <id>` | details: period, tokens, tools, modified files, prompts |
| `qb show <id> -T [--tools]` | the conversation |
| `qb rename <id> "New title"` | change the title (the same one `/rename` uses) |
| `qb tag <id> work` | set a tag (`""` to remove it) |
| `qb new -C <dir> -n "Title" -m "first message"` | new interactive session |
| `qb new ... --bg` / `--print` / `--dry-run` | in the background / non-interactive / command only |
| `qb template add <name> -C <dir> -n "Daily {date}" -m "..."` | save a template |
| `qb new -t <name>` | new session from a template |
| `qb resume <id> [--fork] [--remote]` | resume the session in its folder (`--remote`: also from claude.ai/code and the Claude app) |
| `qb tree [<id>] [--all]` | session tree: forks, handoffs, sessions started by others, subagents |
| `qb stats --by project\|month\|day\|model` | aggregated statistics |
| `qb doctor` | check that Claude Code's sessions are read correctly (format changes) |
| `qb costs --handoff [--at K]` | estimate, on your sessions, what handing off past K thousand tokens of context would have saved |
| `qb summarize <id>` | session summary made by Claude |
| `qb summarize --all [--apply-title]` | summarise all new or changed sessions |
| `qb summarize --stale` / `--force` / `--dry-run --transcript` | only the outdated ones / from scratch / preview |
| `qb ls --status in\ corso` | filter by summary status |
| `qb todo [-p project] [--abandoned]` | pending tasks with next steps |
| `qb done <id> 1 q2` / `qb done <id>` | tick off steps and questions / close the session |
| `qb undo <id> [1 q2]` | untick / remove the manual status |
| `qb status <id> bloccata\|auto` | set the status by hand (`auto` = from the summary) |
| `qb note <id> "text"` | personal note on the session |
| `qb costs` | costs by project and month, context, tips to spend less |
| `qb init [dir] -t python -d "goal" [--dry-run] [--start]` | initialise a project from a template |
| `qb init --list` | list the project templates |
| `qb projects [--all]` | projects with open sessions, pending tasks, costs (`--all`: also those with memory only) |
| `qb project <name>` | sessions per folder/worktree, conflicts, shared CLAUDE.md and memory |
| `qb project <name> --rename NAME` | change an initialised project's display name (kept in `.quirebook/project.json`) |
| `qb handoff <id> [--show\|--dry-run\|--bg] [-m "instructions"] [--close-parent]` | continue in a new session with the previous one's context |
| `qb retention` / `qb retention set 3650` | Claude Code retention days and upcoming expiries |
| `qb archive add <id>…\|--all` / `ls` / `sync` | safety copies outside ~/.claude |
| `qb archive restore <id>` / `rm <id>` | put back into Claude Code / remove from the archive |
| `qb archive auto on\|off` | automatically archive every session |
| `qb rm <id> [-v]` | move the session to the trash (with warnings and confirmation) |
| `qb rm --empty` / `--older-than 60 [-p project]` | bulk cleanup (skips those with warnings) |
| `qb trash ls` / `restore <id>` / `purge [<id>] [--older-than N]` | trash management |
| `qb share [status\|on\|off\|sync\|set] [project]` | team sharing of session cards (no transcripts) in the project's `.quirebook/`; `set --policy --costs --transcripts --mine` |
| `qb share purge [project] [--yes]` | remove the history of the branch `quirebook` (old versions of cards), here and on the remote |
| `qb publish <id> [--preview] [--undo]` | review rule: share (or stop sharing) a session's card after seeing it |
| `qb board [ls\|proposals\|accept\|add\|mv\|rm\|start\|claim\|unclaim\|share]` | the board: cards fed by your sessions, and the team's (`--people`: one lane per person) |
| `qb private <id>… [--undo]` | never share these sessions |
| `qb continue <id> [project] [--yes]` | continue here a session from another machine (from its card; its message is shown and asked about first) |
| `qb team [project]` / `qb team --templates DIR…` | who works on the project / shared template folders |
| `qb machine [name]` | this machine's name and id |
| `qb serve --remote --host ADDR --allow-host NAME [--tls-cert F --tls-key F] [--allow-http-run]` | web UI reachable from other machines: devices sign in with the access key, to read or to run |
| `qb remote key [--new]` / `allow-host NAME` / `deny-host NAME` | access key and allowed host names |
| `qb remote requests` / `approve CODE [--run]` / `deny CODE` | devices asking to sign in: approve or deny them |
| `qb remote devices` / `scope ID read\|run` / `revoke ID\|NAME` / `revoke --all` | linked devices: list, change permission, sign out |
| `qb remote qr [HOST]` | the sign-in address as a QR code (it signs nobody in by itself) |
| `qb remote add NAME URL KEY` / `rm NAME` / `status` | other machines running Quirebook |
| `qb reorg` | suggestions to tidy up: empty, duplicate, stalled, misplaced, orphan, unsummarized |
| `qb assign <id> <project folder>` / `qb assign <id> -` | put a session in another project (only in Quirebook) / undo |

`<id>` can be an id prefix (`82a7`) or the exact title.

## Web UI

`qb serve` opens an interface at http://127.0.0.1:8765 with:

- **Today**: open sessions, what to resume (with the next step), what you spent in the last
  7 days (as on **Costs**) and what to fix (missing summaries, expiries, archive-only
  sessions, trash);
- **Sessions**: list with filters (project, status, tag) and a detail view with the main actions at
  the top (**▶ Resume**, **↪ Continue in new session**), the summary with tickable steps and a
  note, the conversation in markdown with tools grouped, and the rarer actions in the *More* menu;
- **Board**: your cards; while it has none it opens *By session*, the work left in your
  sessions, with the sessions whose summary is missing listed apart under *To summarise*
  (the badge counts the sessions with open steps);
- **Projects** (with *Sharing*: other machines, people, “Continue here”) and **Costs**;
- under **More**: **Tree** (families of related sessions, also in each session detail),
  **Tidy up**, **Usage**, **Machines** (this one, remote access, other servers, team
  templates, where your data goes), **Archive** (with retention), **Trash**.

Every view has its own address (e.g. `#/session/<id>`), so it can be reloaded and bookmarked.
The page refreshes itself every 30 seconds.

Keyboard: **Ctrl+K** goes to anything (sessions, also by their prompts; projects; pages;
actions), `/` searches sessions, `n` new session, `g` then a letter changes page
(`g h` Today, `g s` Sessions, `g t` Tree, `g b` Board, `g o` Projects, `g c` Costs,
`g r` Tidy up, `g m` Machines, `g u` Usage, `g a` Archive, `g x` Trash), `?` shows the list.

*More → Open here with Remote Control* resumes the session in the browser and also makes it
reachable from claude.ai/code and the Claude app (`claude --resume <id> --remote-control`).

### Claude in the browser

**▶ Open here** resumes the session inside the page: Quirebook starts `claude --resume <id>` in a
pseudo-terminal and displays it with xterm.js (bundled in `quirebook/static/vendor/`, MIT licence).
It is the real Claude Code, with slash commands, permissions, `/rewind`. The same applies to
**Open here** in the "New session" window and to **↪ Continue in new session**.

- Each session open in the browser has a **tab** above the terminal: switch with a click,
  **Alt+1…9** or **Alt+PageDown/PageUp**, open another with **+**, close one with **×**. A tab keeps
  its connection and scrollback while you look at another tab or page (up to 8 connected; beyond
  that the least recently used one reconnects when you return). Its dot says whether that Claude
  is working (orange) or waiting for you (green); bold means new output. **Terminal** in the header
  leads back to them from any page.
- **⟳ Redraw** refits the terminal to the window and sends Ctrl+L (Claude Code's redraw key, which
  keeps the conversation and the input); **auto** does it after every resize. Resizes are sent to
  Claude only once the window settles, never for a minimised (near-zero) window.
- If you close the page Claude stays active: from the session detail, **▶ Back to terminal**
  reconnects you and replays the last ~512 KB of output. **Close session** closes it like closing
  a terminal window (the conversation stays saved).
- Stopping `qb serve` also closes its terminals.
- The session runs with the environment of `qb serve` (`PATH` included), not of a new shell: this
  matters when Quirebook runs as a service.
- A session already open in another terminal is not reopened here (it would be written to in two
  places): close it there, or open a copy with *More → Open a copy here (fork)*.
- Browser shortcuts (Ctrl+W, Ctrl+T, Ctrl+N…) remain the browser's.
- Several tabs or devices on one terminal see the same output; only one types (the last to open it,
  or whoever presses *Take control*), and the terminal takes that one's size, so keys don't mix
  and Claude doesn't redraw for two screens. On touch screens a key bar adds Esc, Tab,
  Shift+Tab, arrows, Ctrl+C, Enter and the text size.
- Security: the browser cannot request arbitrary commands, only `claude` on Quirebook sessions.
  The WebSocket only accepts the Quirebook page (Origin check) with a token generated at
  each start; all requests that change anything require the `X-Quirebook` header, which
  another site cannot send. Pages cannot be framed by other sites (`X-Frame-Options`,
  `frame-ancestors 'none'`), and API answers are not cached.
- Content Security Policy: scripts run only from Quirebook's own files (`script-src 'self'`,
  no inline scripts or event handlers), so text that slipped into the page as HTML still
  cannot run code.
- Data from outside this machine (session cards in `.quirebook/`, other machines'
  overviews) is reduced to well-formed fields before reaching the page: ids and statuses
  only in their expected form, the rest as plain text.
- Quirebook's own folders (`~/.local/share/quirebook`, …) are readable only by you, like
  Claude Code's transcripts.
- On Linux a connection to 127.0.0.1 counts as this machine's own browser only if it was
  opened by your user (or root): the kernel says who owns each socket. Other users of a
  shared server get "sign in required" (with `--remote` they can sign in with the key, like
  any device). Where the owner cannot be known (macOS, other network namespaces, WSL's
  mirrored localhost) local connections are trusted as before: on such a shared machine,
  prefer `--remote` and an SSH tunnel.

### External terminal

**In the terminal** opens Claude Code in a new terminal tab
(Windows Terminal on WSL, or GNOME Terminal, Konsole, macOS Terminal). The command goes through
a launch script with quoted arguments, so prompts containing quotes or `;` cannot
alter it. If there is no graphical terminal, the buttons copy the command to the clipboard.

## How it works

- Claude Code saves each session in `~/.claude/projects/<encoded-folder>/<session-id>.jsonl`,
  one JSON record per line (messages, titles, costs, snapshots…).
- `qb` reads them in streaming mode, discards huge records without parsing them (`api-request-blob`, …)
  and saves a summary in SQLite (`~/.cache/quirebook/index.db`). It only rereads
  changed files, so after the first scan it is instant.
- The format is Claude Code's own and undocumented, so it can change with a new version.
  A record of an unexpected shape never stops the reading: it is skipped and counted, along
  with record types Quirebook does not know. `qb doctor` shows these counts for the last
  14 days. If many records cannot be read, or conversations are no longer recognised, every
  `qb` command and the **Today** page say so: titles, prompts, costs or summaries may then
  be incomplete until Quirebook is updated.
- **Title and tag** are changed by *appending* a line at the end of the file
  (`{"type":"custom-title",...}` / `{"type":"tag",...}`), as Claude does with `/rename`.
  The file is never rewritten. If the session is open at that moment, Claude may
  overwrite the title it holds in memory: in that case use `/rename` inside the session.
- **New sessions**: `claude --session-id <uuid> -n <title> "<prompt>"` in the chosen
  folder, so we know the id in advance.
- Templates in `~/.config/quirebook/templates.json`; `{date}` and `{time}` in the name
  and in the prompt are replaced.

## Automatic summaries

`qb summarize` passes the transcript to `claude -p` (it uses your Claude Code account,
no API key) and gets back a validated JSON with: suggested title, goal,
summary, status (completed / in progress / blocked / abandoned / exploratory), outcome,
next steps, open questions, topics.

- The call uses `--no-session-persistence --safe-mode --tools ""`: it creates no sessions and
  cannot execute anything.
- The transcript includes the prompts, the (shortened) replies and the tools in compact form
  (see [Privacy](#privacy-where-your-data-goes): this is what goes to the AI provider).
  Huge sessions are reduced to ~150k characters: beginning and end in full, from the
  middle only the user's messages.
- **Incremental**: if the session has moved on, Claude receives the previous summary
  plus only the new events. In `qb ls` a `*` next to the status indicates an outdated summary.
- Default model `haiku` (about $0.002 for a small session); change it with
  `--model sonnet` or `QUIREBOOK_SUMMARY_MODEL`. Language: `QUIREBOOK_SUMMARY_LANG` (default English).
- Summaries live in the `summaries` table of the index: session files are not touched.

## Board

The **Board** (`qb board`) is your work as cards in five columns: *Backlog*, *To do*,
*In progress*, *Blocked*, *Done*. Sessions are the log of how work was done; cards are the
work itself. Your cards are yours only; in a shared project, cards can also be **team
cards** (see *Team board* below).

- **Proposals**: the open next steps of your summaries (sessions in progress or blocked) are
  offered as cards: **+ Backlog**, **+ To do**, or **✕** if it is not a task (`qb board proposals`,
  `qb board accept <session> <n>`). Nothing becomes a card by itself.
- **+ New card** (`qb board add "title" -p project`), drag a card to another column
  (`qb board mv <card> <column>`), click it to edit title, notes, project or delete it.
- **▶ Start** (`qb board start <card>`) opens Claude on the card: the first message holds the
  task, its notes and the context of the previous session on it (goal, outcome, open steps,
  path of the transcript). You see and can edit it first. The card goes *In progress* and the
  session is linked to it: the card shows **●** while it is open, its sessions and their cost.
- **Suggested moves**: when the summary of the card's last session says *completed* or
  *blocked*, or the step it came from is ticked off, the card proposes **→ Done?** /
  **→ Blocked?** with the reason. It never moves by itself.
- **Work in progress limit**: *In progress* shows `yours: n / 3` and warns above it
  (`"wip_limit"` in Quirebook's `settings.json`; the team board has its own rule per project).
- Done cards older than 14 days are hidden (a link shows them).

### Team board

In a shared project a card can be a **team card**: everyone in the project sees it on their
own board, synced on the same branch `quirebook` as the session cards (`board/<card-id>.json`;
`.quirebook/board/` with folder storage). The code branch is never touched.

- **Which cards**: with the rule `review`, a card stays yours until you tick *On the team board*
  (card dialog, `qb board share <card>`, `qb board add … --team`); with `auto`, every new card of
  the project (and every accepted proposal) is a team card; with `off`, nothing is shared or read.
  *On the team board* unticked deletes it for the others; you keep it as a personal card.
- **I'll take it** (`qb board claim <card>`): the card shows your initials and the team sees it
  is yours. **▶ Start** on a team card nobody has takes it for you. Taking a card someone else
  has, or starting one, is asked first (`--force` in the CLI); `qb board unclaim` gives it back.
- **People** (button next to *Columns*, `qb board ls --people`): one lane per person (you, the
  people of the team cards, *Nobody yet*) with the same five columns. Drop a team card in
  someone's lane to give it to them, in *Nobody yet* to give it back.
- **Work in progress per person**: the team rule `wip_limit` (default 3, `0` = no limit;
  *Team rules* or `qb share set --wip 2`). Going over it is asked, never blocked; the lane says
  *over the limit*. Taking someone's card and going over the limit are two separate questions.
- **Merging**: every card is one file, and the most recent change wins. A deleted team card
  leaves a marker so that it disappears for everyone. The card shows who changed it last.
- **What a team card holds**: title, notes (secret formats `[redacted]`), column, position,
  assignee, author, who changed it last and when, and the sessions on it whose own card is
  shared. Never conversations, costs or paths. Who you are: git `user.name`, and an id derived
  from git `user.email` (a hash: the address is never written), the same on all your machines.
- While the board is open, Quirebook fetches the team's changes at most every minute and sends
  yours right after each change (with automatic sync, after you confirmed the remote once).
- ▶ Start on a card a teammate worked on puts the summary of their shared session in the
  first message: who did it, goal, outcome, open steps, branch.

The **By session** tab is the previous pending view: `qb todo` shows the sessions whose
summary says *in progress* or *blocked* (blocked ones first), with next steps to tick off,
open questions and a personal note. Sessions without an up-to-date summary do not
appear: the UI has a button to summarise them all.

- The status you set holds until you resume the session: if you work on it again afterwards,
  the summary takes over again (update it with `qb summarize --stale`).
- Ticked steps are tied to their text: if the summary is regenerated and a step
  changes wording, it reappears as unticked.
- This data is in `~/.local/share/quirebook/state.db` (not in the cache).

## Costs and context

`qb costs` (and the **Costs** tab of the web UI) uses the costs that Claude Code records for each
session and reasons in tokens, which are measured:

- **cost per project and per month** (attributed to the day of the session's last activity);
- **fixed tokens per request**: CLAUDE.md and the memory index (MEMORY.md) go into every
  request of the project;
- **share of input read from the cache**, per session and in total;
- **tips**: huge sessions still in progress (better a handoff than resuming them: after a
  pause the cache has expired and the whole context must be rewritten), CLAUDE.md files that are too heavy,
  expensive sessions started in the home folder (with no CLAUDE.md or project memory), poorly
  used cache. Each tip has its own button (e.g. **↪ Continue in new session**).

Token estimates from text (~3.5 characters per token) are indicative.

### Would a handoff have saved money?

Quirebook does not promise a saving: it estimates it on **your** sessions.

```bash
qb costs --handoff            # rule: hand off whenever the context passes 200k tokens
qb costs --handoff --at 120   # another threshold, in thousands of tokens
```

For every session whose context passed the threshold, the answers after that point are priced
again (at the model's prices, from the usage Claude Code recorded for each answer) as if you
had handed off every time the context passed it:

- a new session starts from what new sessions really cost here (the median context of the
  first answer of your sessions: system prompt, tools, CLAUDE.md) plus the actual handoff
  message built from the session's summary;
- each later answer keeps its real growth, minus the old context it no longer carries (taken
  off the cache reads first, then the cache writes: after a pause the whole context is
  rewritten to the cache, which is where a handoff saves most);
- every handoff pays a summary (its recorded cost, or an estimate) and the cache write of the
  new session's start;
- at a compaction, Claude Code already restarted from a summary, and so does the estimate.

Each handoff has a fixed price (mostly writing the new session's start to the cache), so
handing off shortly before a session ends costs more than it saves: such sessions are shown
with a negative saving. What the estimate cannot see is whether the work would have gone as
well: the new session knows only the summary and may read files again. The **REREAD** column
says how many tokens each new session could read again (written to the cache, then carried
along) before the saving is gone. Handoffs you really made with Quirebook are listed apart,
with what the new session actually cost. Subagents are left out on both sides.

## Usage (plan limits and statistics)

The **Usage** page (and the `7% · 29%` indicator at the top) shows what Claude Code's
`/usage`, `/stats` and `/status` show, read from its local files without changing them:

- **plan limits**: current 5-hour session and week, with their reset time, as last fetched by
  Claude Code (cached in `~/.claude.json`): open `/usage` in a session for the value right now;
- **activity**: a calendar of the last year, favourite model, total tokens, sessions, longest
  session, active days, streaks, most active day (from `~/.claude/stats-cache.json`, which
  Claude Code updates up to the previous day);
- **Claude Code**: version, default model and the user settings, read only. Values that may
  hold secrets (env, keys, tokens, helpers) are hidden; the email and the account are never shown.

These are Claude Code's internal caches: if their format changes, the affected part stays empty.

## Initialising a project

`qb init` (or **+ New project** in the Projects tab) prepares a folder, new or
existing, for working with Claude:

- a short `CLAUDE.md` (it goes into every request, so it costs) with name, goal and working rules;
- `.claude/settings.json` with permissions suited to the project type (e.g. `uv run`, `npm run`);
- `.gitignore` (only the missing lines), git repository with no commits;
- `.quirebook/project.json` with a **stable identifier** for the project: it travels with git, so the
  same project can be recognised across machines and, in the future, in the team;
- if you want, a first session already pointed in the right direction ("read CLAUDE.md and propose a plan").

It never overwrites an existing file; the preview shows what will be created, completed or skipped.
Included templates: `base`, `python`, `web`. Yours go in
`~/.config/quirebook/project-templates/<name>/` (`template.json` + `files/` folder,
placeholders `{{name}}`, `{{description}}`, `{{date}}`, `{{project_id}}`); with the same name
they replace the included ones. For safety, projects are only created inside the home folder (or under `/mnt/`).

## Projects

Multiple sessions on the same project do not share the conversation: they share the files,
the `CLAUDE.md` files and the automatic memory (`~/.claude/projects/<folder>/memory/`).
`qb project` (and the **Projects** view of the web UI) shows exactly this:

- **grouping**: a project is the root of the main git repository, so sessions
  started in worktrees (including `claude -w`) and in subfolders end up together;
  outside git it is the launch folder;
- **shared context**: CLAUDE.md (project, `.claude/`, local and global) and memory files,
  openable from the UI (the server only reads these files, no arbitrary paths);
- **conflicts**: files modified by multiple sessions: *high* if at least two are open now,
  *medium* if active in the last 24 hours. It only sees changes made with Edit/Write,
  not those made via Bash (`sed`, scripts…): it is an aid, not a guarantee;
- **memory-only projects**: memory survives the automatic cleanup of
  transcripts; `--all` also shows those projects (the path is reconstructed from the encoded
  name by looking for it on disk).

### Name and identity

By default a project is its folder, and its name is the folder's name: nothing to set up.
Once initialised (`qb init`), the id in `.quirebook/project.json` is what identifies it:

- **name**: the one in `project.json`, which you can change with `qb project <name> --rename "New name"`
  or with *rename* on the project page. It travels with git, so the team sees the same name;
  the folder is not touched. `qb project` also finds a project by this name;
- **moved or renamed folder**: Quirebook recognises the project by its id in the new place.
  The sessions started in the old folder join it, and the board cards, the sessions you moved
  by hand and your personal sharing settings follow it to the new path. It counts as a move
  only when the old folder no longer exists and the id is in exactly one existing folder:
  two copies of the same project are left alone.

Claude Code's own memory (`~/.claude/projects/<folder>/memory/`) is tied to the folder: after a
move, Claude starts a new memory there. The old one is still shown in the project's shared context.

## Context handoff

`qb handoff <id>` (or **↪ Continue in new session** in the web UI) creates a new
session in the same folder whose first message contains: goal, what was
done, outcome, **only the steps not yet ticked off**, open questions, your note, the modified
files and the path of the original transcript (the new session can grep
through it if it needs a detail).

- If the summary is missing or outdated it is generated/updated first (`--no-refresh` to avoid this).
- `--show` shows the message without creating anything; in the web UI it is editable before launch.
- The parent → child link is saved in `state.db` and shown in `qb show` and in the web UI
  detail. `--close-parent` marks the starting session as completed.

Difference from the fork (`claude --resume <id> --fork-session`): the fork copies the entire
conversation (same full context, same cache costs); the handoff starts clean with
a context of a few thousand characters.

## Session tree

`qb tree` (and the **Tree** page) shows how sessions descend from one another:

- **fork**: `claude --resume <id> --fork-session` (from Claude Code's `derived-from` record);
- **handoff**: “Continue in a new session” / `qb handoff` (link saved by Quirebook);
- **started by it**: a session launched from inside another one (e.g. `claude -p`);
- **subagents**: counted on the session that used them (`<project>/<id>/subagents/`).

Each session has a single parent (fork wins over handoff, handoff over subprocess);
any cycle in the data is broken.

## Several machines and sharing

Sharing is about **knowledge, never transcripts** (they contain secrets and personal paths).
For an initialised project (`qb init`, which gives it a stable id in `.quirebook/project.json`):

```bash
qb share on            # in the project folder (rule: review)
qb share status        # what is waiting for your review, sync state
qb publish <id> --preview && qb publish <id>      # published and synced with the team
```

**Where the cards live**: on the separate git branch **`quirebook`** (default for git
repositories). Quirebook writes it with git plumbing and a temporary index: no checkout, your
current branch, staged files and working tree are never touched, and the code history and pull
requests stay clean. It syncs by itself (fetch, put this machine's cards on top, push): right
after you publish or change the rules, then every 10 minutes while `qb serve` runs, or with
**Sync now** / `qb share sync`. Each file belongs to one session or machine, so there is
nothing to merge. Network calls never ask for a password: if git needs credentials the page
says so (run `git fetch` once in a terminal, or set up an SSH key / credential helper); your
cards stay on the local branch and go out at the next sync. `qb share set --sync manual`
turns the automatic sync off for you.

**Nothing is sent before you confirm it.** The first push of a project (and again whenever its
remote address changes) asks: it shows the remote and, for GitHub, whether the repository is
**public**, where anyone could read the cards. Until you confirm, cards stay on the local
branch. In the CLI `qb share sync` asks (or `--yes`); *stop sending* on the project page, or
`qb share set --stop-sending`, withdraws the OK. The confirmation is kept on this machine only.

### Removing the history

The branch keeps every version of every card. If something was shared that should not have
been, fix or unpublish the card, then:

```bash
qb share purge            # in the project folder; --yes to skip the question
```

It syncs first (so everybody's newest cards are kept), then replaces the branch with a single
commit holding the current files, here and on the remote; machine files of older versions lose
the project's path on the way. The remote is replaced only if nobody sent cards in the
meantime (otherwise nothing changes: run it again). Your code and its history are not touched.
Teammates' clones keep the old versions until their next sync, which moves them onto the new
branch without bringing the old history back; GitHub and other hosts may keep unreachable
commits for a while. For a leaked secret, the real fix is to change the secret.

Projects that are not git repositories (or with the rule `storage: folder`) keep the cards in
`.quirebook/sessions/` and `.quirebook/machines/` in the code: commit and push them yourself.
Cards written there by older versions are still read.

**Team rules** live in `.quirebook/project.json` (versioned: the team decides them and can
change them at any time; project page → *Team rules*, or `qb share set`):

| Rule | Default | |
|---|---|---|
| `share_policy` | `review` | `off`: nothing · `review`: only the sessions you publish, after seeing their card · `auto`: every session |
| `show_costs` | off | cost and tokens on the cards and per person (`qb share set --costs on`) |
| `allow_transcripts` | off | whole conversations on explicit request (not available yet) |
| `storage` | `branch` | `branch`: git branch `quirebook`, synced by Quirebook · `folder`: `.quirebook/` in the code (`qb share set --storage folder`) |
| `wip_limit` | 3 | team board: cards in progress per person, `0` = no limit (`qb share set --wip 2`) |

Each person can be **stricter for themselves**, never looser: *For me* on the project page or
`qb share set --mine review|off|follow` (kept on this machine only).
With `review`, the project page lists **Waiting for your review**: **Look and publish…** shows
exactly the card that will be shared; *More → Share with the team…* does the same from a session.

Quirebook then keeps, for each shared session of this machine, a card `sessions/<id>.json`:
title, author (git `user.name`, never the e-mail), machine, branch, status, goal, summary,
outcome, open steps and questions, topics, files touched (relative to the project), and
cost and tokens only if the team rules allow it. Never prompts, answers, personal notes or paths outside the project.
Well-known secret formats that a summary might quote (API keys `sk-…`, GitHub tokens,
AWS keys, JWTs, private keys, `password=…`) are replaced with `[redacted]` before writing.
Cards written by others are treated as untrusted: only well-formed fields are shown.
`machines/<id>.json` records which machines use the project (machine name and folder name,
not its path, which would show the system user name).

On another machine, after the sync, the project page shows **From other machines**:
**↪ Continue here** (or `qb continue <id>`) opens a new session whose first message is
that card (goal, outcome, open steps, files). The card was written by someone else, so
the message is shown first (in the dialog, where you can edit it; `qb continue` prints it
and asks, or takes `--yes`), and so is the one of `qb board start` on a teammate's card.
**Who works on it** sums sessions, open
steps (and cost, if allowed) per person. `qb private <id>` (or *More → Keep private*) keeps a session
out: its card is removed.

## Remote access

By default `qb serve` only answers this computer. To reach it from elsewhere:

```bash
qb serve --remote --host ADDRESS --allow-host NAME --tls-cert NAME.crt --tls-key NAME.key
```

- `--host`: the address to listen on. Without it Quirebook still listens only on `127.0.0.1`.
  Use the machine's address on a private network (with Tailscale: `tailscale ip -4`).
- `--allow-host`: the name devices use to reach it (e.g. `myserver.tailnet.ts.net`).
- `--tls-cert`/`--tls-key`: HTTPS, needed to *run* from other devices (with Tailscale:
  `tailscale cert NAME`; the name ends up in public certificate logs).
- Then open the address on the device (`qb remote qr` shows it as a QR code), press **Request access**
  and approve it on this machine (**Machines**, or `qb remote approve CODE`). For this computer's own browser, run an ordinary
  `qb serve` alongside it: both share the same data.

The guide has a [step-by-step setup with Tailscale](https://bitnash-labs.github.io/quirebook/12-remote.html#step-by-step-with-tailscale),
WSL included, and what to do when the phone cannot reach it. On a work computer, ask your IT
before installing a VPN such as Tailscale.

- Every request not coming from this machine's own browser needs a sign-in. Devices are
  **linked like a messaging app's**: the device presses **Request access** and shows a short code;
  this machine's own browser (a notice on every page, then **Machines**) or `qb remote approve CODE
  [--run]` approves it after comparing the code, and **chooses its permission**, or denies it. A request
  waits 3 minutes. Neither the address nor the QR code (`qb remote qr`, *Machines → Link a device*)
  carries a secret: seeing them gets nobody in. Each linked device has its own name and token
  (HttpOnly, SameSite=Strict cookie; only a hash of it is kept on the server).
- The **access key** (`qb remote key`) is a spare way in, for when nobody can approve: it signs a
  device in to **read only**. Running always goes through an approval. `qb serve --remote` prints
  neither key nor QR (`--qr` prints the address as a QR), since a start ends up in scrollback and logs.
- A device is **read only** (sessions, board, costs) or **read and
  run** (browser terminal, starting Claude, any change). Running needs HTTPS: over plain HTTP
  a device can only read, unless the server was started with `--allow-http-run`, which you
  should use only on a network that is already encrypted (Tailscale, WireGuard).
  An SSH tunnel (`ssh -L 8765:127.0.0.1:8765 server`) counts as this machine's own browser.
- **Machines → Linked devices** lists them with name, kind (*Safari · iPad*, from the browser's
  own description: a hint, not proof), permission, *active now* or last use, and when they were linked.
  **Make read only** / **Allow run** changes the permission (`qb remote scope ID read|run`).
- A device unused for 14 days is signed out; using it renews it. `qb remote revoke ID|NAME` (or
  **Machines → Sign out**) signs one out, `--all` all of them and pending requests, and
  `qb remote key --new` changes the key and signs everybody out.
- Headers: strict CSP, `Permissions-Policy` (no camera, microphone, location…), and HSTS on HTTPS.
- Other Quirebook servers send the key as `Authorization: Bearer` and can only read.
- Only the listed host names are accepted (protection against DNS rebinding); behind a
  reverse proxy (`tailscale serve`, nginx) the public name must be listed, and the proxy's
  requests still need the key.
- The key, the host list, the other machines and the team template folders can only be
  changed from the machine's own browser or CLI.
- A device that can run has full control of Claude Code on that machine, browser terminal
  included: use remote access only on a private network (Tailscale, WireGuard, SSH tunnel).

`qb remote add office https://office.tailnet.ts.net:8765 <its key>` (or **Machines → Add a
machine**) shows, on the Machines page and with `qb remote status`, the open sessions and
pending tasks of the other machines, with links to open them there.

## Team

The design is single-user first, team-ready:

- shared session cards carry the author: the project page and `qb team` show who works on
  what, open steps and cost per person;
- the **team board** (see *Board → Team board*): shared cards, "I'll take it", one lane per
  person and a work-in-progress limit per person;
- `qb team --templates /path/to/team-templates` (or **Machines → Team templates**) adds
  folders of shared project templates (e.g. a git repository everyone clones) to
  **+ New project**; with the same name, yours win over the team's, the team's over the built-in ones;
- private sessions are never shared.

## Tidy up

`qb reorg` (and **Tidy up**) suggests, without applying anything by itself: empty sessions
and duplicates (→ trash, with its warnings), sessions “in progress” untouched for a month
(→ close or hand off), sessions started in the home folder that edited a project's files
(→ `qb assign`, which only changes how Quirebook groups them: files are untouched and resuming
still happens in the original folder), sessions whose folder was deleted (→ archive) and
long sessions without a summary (→ summarize).

## Archive

Claude Code deletes transcripts older than `cleanupPeriodDays` (see below);
the value is global and age is measured from the file's modification date. The qb archive
**copies** sessions to `~/.local/share/quirebook/archive/` (conversation,
folder with tools and subagents, backups for `/rewind`):

- the original stays where it is; if it moves on, `qb archive sync` (or the automatic archive)
  updates the copy; open sessions are updated once the session is closed;
- if the original disappears, Quirebook shows the session from the copy (🗄 *archive only*):
  it can be read, searched, summarised and used for a handoff; rename, tag, resume and
  trash are blocked until you restore it with `qb archive restore`, which also renews
  the file's date;
- `qb archive auto on`: on every use of Quirebook (CLI or web) it archives new sessions with at least
  one prompt and updates changed copies. It takes up roughly the same space as the sessions;
- moving an archived session to the trash also sends its copy to the trash (and it comes back
  on restore); removing the last remaining copy from the archive asks you to type `delete`.

## Deleting sessions

`qb rm` (or **Delete session…** in the web UI detail) does not delete: it moves
everything belonging to the session to the trash `~/.local/share/quirebook/trash/<id>/`:

- `projects/<project>/<id>.jsonl` and the `<id>/` folder (tool output, subagents)
- `file-history/<id>/` (backups of modified files, used by `/rewind`)
- `session-env/<id>/`

and takes its summary, notes and ticks along with it. `qb trash restore` puts everything back in place.
`~/.claude/history.jsonl` (prompt history, shared) is not touched.

Safeguards:
- **blocked** if the session is open: Quirebook reads Claude Code's process registry
  (`~/.claude/sessions/<pid>.json`) and checks that the process is alive;
- **warnings to confirm** if it is among the pending tasks, was used in the last 24 hours,
  cost more than $5, has a title you chose or a note, or has backups of modified files;
- without an interactive terminal `-y` is required; in bulk cleanup, sessions with warnings
  are skipped (unless `--include-warned`);
- permanent deletion (`purge`, **Empty trash**) asks you to type `delete`.

`qb retention` (and the **Retention** panel in the Archive tab of the web UI) shows
and changes `cleanupPeriodDays` in the user settings: it writes only that key, first saves
a copy in `settings.json.bak-quirebook` and refuses to touch a file that is not valid JSON.
Each session shows its expiry date; in the list ⏳ appears for those expiring
within 7 days. Organisation-managed settings, if present, are not visible to Quirebook.

> **Warning**: Claude Code on its own deletes transcripts older than
> `cleanupPeriodDays` days (**default 30**). To keep your history, add for example `"cleanupPeriodDays": 3650`
> to `~/.claude/settings.json`.
> The qb trash is outside `~/.claude`, so that cleanup does not touch it.

## Tests

```bash
uv run pytest
```

Tests run on synthetic data in temporary folders and put a fake `claude` at the head of the `PATH`:
the real Claude Code cannot start and `~/.claude` is never touched.

`tests/fixtures/sessions` holds real sessions of several Claude Code versions, anonymised by
`tests/fixtures/anonymize.py`: text, ids and paths are replaced, only the structure is kept, and
the script refuses to write a copy in which any string of the original is left. Each must give
the values in `tests/fixtures/expected.json`, and stay readable when its records are mangled.
To add a newer version: `python tests/fixtures/anonymize.py <session.jsonl>`, then
`QUIREBOOK_UPDATE_FIXTURES=1 uv run pytest tests/test_formats.py`, check the diff, and set
`TESTED_VERSION` in `quirebook/parser.py`.

## Structure

```
quirebook/parser.py    reading the .jsonl files → SessionSummary, timeline
quirebook/index.py     SQLite cache + search
quirebook/actions.py   rename, tag, new session, resume, templates
quirebook/summarizer.py summaries with claude -p (transcript, schema, incremental)
quirebook/tasks.py     pending tasks, manual status, ticked steps, notes
quirebook/projects.py  projects: git root/worktree, shared context, conflicts
quirebook/identity.py  project identity: display name, moved folders recognised by the project id
quirebook/costs.py     costs, context weight, tips
quirebook/claude_status.py  plan limits, activity and settings from Claude Code's local caches
quirebook/board.py   the board: cards, proposals from the summaries, start, suggested moves
quirebook/teamboard.py the team board: team cards on the branch, merging, claims, WIP per person
quirebook/safe.py    untrusted input from other machines/people; secret scrubbing
quirebook/gitsync.py the cards branch "quirebook": plumbing writes, fetch, push, status
quirebook/projinit.py  project initialisation from templates (quirebook/templates/projects/)
quirebook/handoff.py   context handoff to a new session
quirebook/tree.py      session tree: forks, handoffs, subprocesses, subagents
quirebook/knowledge.py sharing in .quirebook/: session cards, machines, team
quirebook/remote.py    remote access (key, devices, hosts) and other machines
quirebook/handoff_bench.py  estimate of what handoffs would have saved (qb costs --handoff)
quirebook/reorg.py     tidy-up suggestions
quirebook/cli_ext.py   commands for tree, sharing, machines, remote, team, reorg
quirebook/retention.py retention: cleanupPeriodDays and expiries
quirebook/archive.py   archive: copies, synchronisation, restore, automatic mode
quirebook/trash.py     trash: checks, moving, restore, permanent deletion
quirebook/cli.py       terminal commands
quirebook/web.py       FastAPI API (localhost only, unless --remote)
quirebook/terminal.py  opening Claude Code in a new terminal
quirebook/webterm.py   terminals in the browser: PTY, WebSocket, reconnection
quirebook/static/      web UI: index.html, app.js, app.css (no build), manifest.webmanifest + icons (install as app)
docs/guide/            the how-to guide: chapters, screenshots, sandbox and build scripts
```

`QUIREBOOK_CLAUDE_DIR` changes the Claude folder read by Quirebook (useful for tests on a copy).
Do not use `CLAUDE_CONFIG_DIR` for tests: it also moves the Claude login and summaries fail.

## Disclaimer

Quirebook is provided as is, without warranty of any kind (see [LICENSE](LICENSE)). In particular:

- **Not affiliated with Anthropic.** It reads Claude Code's local files, whose format is not
  documented and can change with any release: titles, costs and summaries can then be wrong
  or missing until Quirebook is updated (`qb doctor` tells you). Costs are estimates, not
  your bill.
- **Your account, your terms.** Summaries, handoffs and sessions started from Quirebook run
  the `claude` command with your own Claude Code account: they use your plan's limits or your
  API credit, and you are responsible for using Claude Code within
  [Anthropic's terms](https://www.anthropic.com/legal). The prompts of a session are sent to
  Anthropic again, in part, each time you ask for its summary.
- **Remote access gives control of your machine.** A device signed in to *read and run* has
  a terminal and can run Claude Code with your permissions. Turn it on only on a private
  network (Tailscale, WireGuard, SSH tunnel), keep the key secret, and sign out devices you no
  longer use. You are responsible for who can reach it.
- **Sharing publishes to your git remote.** Shared session cards contain summaries written by
  an AI from your conversations: secret scrubbing lowers the risk but cannot catch everything.
  Read a card before publishing it, and remember that git keeps history.
- **Deleting is deleting.** The trash and *Empty trash* act on Claude Code's own session
  files. Quirebook checks before moving anything, but keep backups of what matters.

Report security problems privately: see [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE). The browser terminal includes [xterm.js](https://xtermjs.org/) (MIT, see
`quirebook/static/vendor/LICENSE-xterm.txt`).

