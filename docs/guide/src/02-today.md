# Today: where to start

**Today** (`g h`) answers one question: *what do I do now?*

![Today](../img/01-today.png)

## The four figures at the top

- **sessions open now**: sessions with a `claude` process running right now.
- **pending · steps**: sessions *in progress* or *blocked*, and how many open steps they have.
- **active in the last 7 days**: sessions used this week.
- **spent · last 7 days**: the week's spending, computed as on **Costs**. Click it to go there.

## Needs attention

Only what needs fixing shows up here:

- **sessions without an up-to-date summary**: **Summarise (haiku)** summarises them all, at about
  one cent each. Without a summary you don't know what is left in a session, and search finds less.
- **sessions expire within 30 days**: Claude Code will delete them. Archive them or raise retention
  ([Cleanup](09-cleanup.html)).
- **archive only**: sessions that now exist only in Quirebook's archive.
- **in the trash**: sessions in the trash, still recoverable.
- **Format warnings**: if a new version of Claude Code changes its file format and Quirebook can no longer
  read it well, it says so here (see `qb doctor` in [Maintenance](13-maintenance.html)).

## To resume and Recent

- **To resume**: sessions to pick up again. *Blocked* first, then *in progress*, each with its next step (→).
  **↪ Continue** makes a [handoff](05-handoff.html).
- **Recent**: the latest sessions you used, with **▶ Open here** to reopen them in the browser.

> **A good habit.** Open Today in the morning: clear *Needs attention* (usually that means summarising),
> then pick from *To resume* or from the [Board](07-board.html).
