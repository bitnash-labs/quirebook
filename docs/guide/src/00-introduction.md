# Introduction

Quirebook is a layer on top of Claude Code. It reads the sessions Claude Code saves in
`~/.claude/projects/` and binds them into one place. There you find them, see what is left to do,
continue the work in a fresh session, keep costs under control and, if you want, share the
work with your other machines and your team.

It does not replace Claude Code or copy it: when you open or resume a session from Quirebook,
the real `claude` runs, in your terminal or [right in the browser](03-sessions.md#claude-code-in-the-browser).

## The concepts, on one page

| Concept | What it is | Where it comes from |
|---|---|---|
| **Session** | A conversation with Claude Code: one `.jsonl` file | Claude Code |
| **Project** | The folder you work in: the root of the git repository, if there is one | Quirebook, from the folder |
| **Summary** | A session's goal, outcome, status, next steps and open questions | Quirebook, by asking Claude (haiku) |
| **Status** | *in progress*, *blocked*, *completed*, *abandoned*, *exploratory* | From the summary, or set by you |
| **Card** | A piece of work on the Board, in one of five columns | You, often from a step of a summary |
| **Handoff** | A new session that starts from a summary instead of dragging the whole context along | Quirebook (*Continue in a new session*) |
| **Fork** | A full copy of a session | Claude Code (`--fork-session`) |
| **Session card** (shared) | What goes to the team: the summary, never the transcript | Quirebook, only in shared projects |

> **The core idea.** Sessions are the *log* of how you worked; Board cards are the *work*.
> Summaries connect the two: they say what is left in each session, and those steps become
> cards or the first message of new sessions.

## Map of the interface

![The Today page: the first thing you see when you open Quirebook](../img/01-today.png)

- Always visible at the top: **Today**, **Sessions**, **Board**, **Projects** and **Costs**.
- **More ▾** holds the less frequent pages: **Tree**, **Tidy up**, **Usage**, **Machines**, **Archive** and **Trash**.
- On the right are the search (`/`), the plan-limits indicator (`7% · 29%`), **Ctrl K** to go anywhere
  and **+ New** for a new session.

Every view has its own address (for example `#/session/<id>`), so you can reload and bookmark it.
The page refreshes itself every 30 seconds.

## How to use this guide

1. Read **[Getting started](01-getting-started.md)**, which also explains the sandbox where you can try everything safely.
2. Follow the chapters in the order you need things: sessions, new sessions, handoffs, projects,
   Board, costs, cleanup.
3. Sharing, team and remote access come later, when you work on several machines or with other people.
4. The **[Use cases](14-use-cases.md)** collect the typical scenarios with the steps to follow.
5. The **[CLI reference](15-cli.md)** lists every `qb` command.

The screenshots come from the sandbox, with made-up data: two projects (*Shop API* and *blog*),
a notes folder and a session started in the home folder.

> Quirebook is an independent project, not made or supported by Anthropic. It runs `claude` with your own
> account, can give remote devices a terminal on your machine and can delete Claude Code's session files:
> read the [disclaimer](https://github.com/bitnash-labs/quirebook#disclaimer) first.

