# Cleanup and retention

There are three tools, to use in this order: **Tidy up** says what to fix, the **Archive** keeps what you want to keep,
and the **Trash** gets the rest out of the way, recoverably.

## Tidy up

**More → Tidy up** (`g r`, `qb reorg`) suggests and never applies anything by itself.

![Tidy up](../img/32-reorg.png)

| Suggestion | Proposed action |
|---|---|
| Empty or duplicate sessions | To the trash |
| *In progress* and untouched for a month | Close them or hand them off |
| Started in the home folder but modified a project's files | Move them to that project (grouping only) |
| Folder deleted | Archive them |
| Long and without a summary | Summarise them |

## Retention

Claude Code deletes on its own the transcripts not modified for more than `cleanupPeriodDays` days
(**30 by default**). The value is the same for every session.

![Archive and retention](../img/35-archive.png)

- **Retention in Claude Code**: change the value (30 days, 90, 1 year, 10 years). Quirebook writes only that key
  in `~/.claude/settings.json`, after saving a copy.
- **Upcoming expiries**: the sessions about to expire, each with its own **Archive**. In the session list ⏳ marks
  those expiring within 7 days.

## Archive

The archive **copies** sessions to `~/.local/share/quirebook/archive/`, outside `~/.claude`: conversation,
tools, subagents and the backups for `/rewind`.

- The original stays where it is. If the session moves on, the copy is updated with **Update the copies** or by itself, with the automatic archive.
- **Automatic archive** (`qb archive auto on`): every time you use Quirebook it archives new sessions and updates
  changed copies. It takes up roughly as much space as the sessions themselves.
- If the original disappears, the session is still shown from the copy (🗄 *archive only*). You can read it, search it,
  summarise it and use it for a handoff. To resume it, put it back with `qb archive restore <id>`.

## Trash

**Delete session…**, in the session's *More* menu (or `qb rm <id>`), **does not delete**: it moves to the trash
the transcript, the tools folder, the `/rewind` backups and the session's state, together with its summary,
notes and ticks.

![The trash](../img/36-trash.png)

There are some safeguards:

- an **open** session can't be moved to the trash;
- it asks for confirmation if the session is pending, was used in the last 24 hours, cost more than $5,
  has a title you chose or a note, or has file backups;
- **Restore** puts everything back;
- deleting for good (**Empty trash**, `qb trash purge`) asks you to type `delete`.

```bash
qb rm --empty                       # move the empty sessions to the trash
qb rm --older-than 60 -p notes      # notes sessions untouched for 60 days (those with warnings are skipped)
qb trash ls
qb trash restore 11b1
```
