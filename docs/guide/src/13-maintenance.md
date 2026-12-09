# Maintenance and privacy

## qb doctor: is Quirebook reading the sessions correctly?

Claude Code's file format is undocumented and can change with a new version.
Quirebook never stops on an odd record: it skips it and counts it.

```bash
qb doctor
```

For the last 14 days it shows how many records it read, how many types it doesn't know and how many it couldn't read.
It also shows the newest Claude Code version seen and the one Quirebook was tested on.
If there are many problems, every `qb` command and the **Today** page say so too: titles, costs and summaries
may be incomplete until Quirebook is updated.

## Where your data goes

Quirebook sends nothing by itself. Data leaves only through three doors, each opened by you:

| | What | When |
|---|---|---|
| **Only here** | Transcripts (read in place), index, summaries, notes, statuses, personal cards, key and devices | Always |
| **Claude (Anthropic)**, through your Claude Code account | A session's prompts and shortened replies | Only when you ask for a summary |
| **Your team** (whoever has access to the project's git remote) | Session cards and team cards, never conversations | Only in shared projects, with a confirmation at the first push |

The same table is in **Machines → Where your data goes**.

## Where things live

| Path | Contents | Can it be deleted? |
|---|---|---|
| `~/.claude/projects/` | Claude Code's sessions | No: they belong to Claude Code |
| `~/.cache/quirebook/index.db` | Index and summaries | The index rebuilds itself; summaries would have to be regenerated |
| `~/.local/share/quirebook/state.db` | Statuses, notes, ticks, cards, links | **No**: this is your data |
| `~/.local/share/quirebook/archive/` | The archive | Only if you know what you are doing |
| `~/.local/share/quirebook/trash/` | The trash | With **Empty trash** |
| `~/.config/quirebook/` | Settings, templates, remote access | — |

## Common problems

| Symptom | What to do |
|---|---|
| The page says *This site can't be reached* after closing a terminal (WSL) | `qb serve` stopped with it: [Keep it running](01-getting-started.md#keep-it-running-open-it-like-an-app) |
| In the browser terminal Claude can't find a command your shell finds | It runs with the `PATH` of `qb serve`: for the service, write the unit again from your shell |
| A session doesn't show up | Check the *empty* filter and the project; if it is archived it has 🗄 |
| Odd titles or costs after a Claude Code update | `qb doctor` |
| The summary is missing or old (`*` in `qb ls`) | **Update the summary**, or `qb summarize --stale` |
| "Sign in required" when opening the page | You are connecting as another user or from another machine: see [Remote access](12-remote.md) |
| Syncing asks for a password | Run `git fetch` once in a terminal, or set up an SSH key |
| Remote access: the phone cannot reach Quirebook | [If the phone cannot reach it](12-remote.md#if-the-phone-cannot-reach-it) |
| A project shows up twice | Two folders with the same id (a copy): Quirebook deliberately keeps them apart |
