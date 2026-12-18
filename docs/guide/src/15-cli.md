# CLI reference

`<id>` can be a prefix of the id (`160a`) or the exact title. `qb <command> -h` shows every option.

## Sessions

| Command | What it does |
|---|---|
| `qb ls [-p project] [-s "words"] [-t tag]` | List with cost, prompts and context |
| `qb show <id> [-T] [--tools]` | Details; `-T` shows the conversation |
| `qb rename <id> "Title"` · `qb tag <id> work` | Title and tag |
| `qb resume <id> [--fork] [--remote]` | Resume the session in its folder |
| `qb new -C <dir> -n "Title" -m "message" [--bg]` | New session |
| `qb template add <name> …` · `qb new -t <name>` | Session templates |
| `qb tree [<id>] [--all]` | Tree: forks, handoffs, sub-sessions |
| `qb note <id> "text"` | Personal note |

## Summaries and pending work

| Command | What it does |
|---|---|
| `qb summarize <id>` · `--all` · `--stale` | Summary of one session, of all, or only of the outdated ones |
| `qb todo [-p project]` | Sessions with open steps |
| `qb done <id> 1 q2` · `qb done <id>` | Tick steps and questions · close the session |
| `qb undo <id> [1 q2]` | Remove ticks or the manual status |
| `qb status <id> blocked\|auto` | Status by hand (`auto` = the summary decides) |
| `qb handoff <id> [--show] [-m "instructions"] [--close-parent]` | Continue in a new session |

## Board

| Command | What it does |
|---|---|
| `qb board [--people]` | The columns (or one lane per person) |
| `qb board proposals` · `accept <id> <n> [-c todo]` | Proposals from the summaries |
| `qb board add "title" [-p project] [--team]` | New card |
| `qb board mv <card> <column>` · `rm <card>` | Move or delete |
| `qb board start <card>` | Open Claude on the card |
| `qb board claim\|unclaim\|share <card>` | Team board |

## Projects

| Command | What it does |
|---|---|
| `qb init [dir] -t python -d "goal" [--dry-run] [--start]` | Prepare a project |
| `qb projects [--all]` · `qb project <name>` | List and detail |
| `qb project <name> --rename "Name"` | Change the display name |
| `qb assign <id> <folder>` · `qb assign <id> -` | Move a session to another project, or undo |
| `qb reorg` | Tidy-up suggestions |

## Costs and health

| Command | What it does |
|---|---|
| `qb costs` | Costs, context, tips |
| `qb costs --handoff [--at 120]` | What handoffs would have saved |
| `qb stats --by project\|month\|day\|model` | Statistics |
| `qb doctor` | Is Quirebook reading Claude Code's format correctly? |

## Retention

| Command | What it does |
|---|---|
| `qb retention` · `qb retention set 3650` | Claude Code's retention days |
| `qb archive add <id>…\|--all` · `ls` · `sync` · `restore <id>` · `auto on` | Archive |
| `qb rm <id>` · `--empty` · `--older-than 60` | To the trash |
| `qb trash ls` · `restore <id>` · `purge` | Trash management |

## Sharing, team and remote

| Command | What it does |
|---|---|
| `qb share on\|off\|status\|sync` | Project sharing |
| `qb share set --policy review --costs off --wip 2 --mine off` | Team rules and your own |
| `qb share purge` | Clean up the history of the `quirebook` branch |
| `qb publish <id> [--preview] [--undo]` · `qb private <id>` | Publish a session or keep it private |
| `qb continue <id>` | Continue here a session from another machine |
| `qb team` · `qb team --templates DIR` | Who works on what · shared templates |
| `qb machine [name]` | This machine's name |
| `qb serve [--remote --host ADDR --allow-host NAME --tls-cert F --tls-key F --qr]` | Web UI ([remote access](12-remote.md)) |
| `qb remote requests` · `approve CODE [--run]` · `deny CODE` | Devices asking to sign in: approve (read only, or read and run) or deny |
| `qb remote devices` · `scope ID read\|run` · `revoke ID\|--all` | Linked devices: list, change permission, sign out |
| `qb remote key [--new]` · `qr [HOST]` | The access key (signs in to read only), the sign-in address as a QR code |
| `qb remote add NAME URL KEY` · `status` | Other machines |
