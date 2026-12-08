# Board

The **Board** (`g b`) is your work as cards in five columns: *Backlog*, *To do*,
*In progress*, *Blocked* and *Done*. Sessions are the log; cards are the work.

![The Board](../img/10-board.png)

## Where cards come from

**From proposals.** The next steps of your summaries (sessions *in progress* or *blocked*) appear
in the *proposals* box. For each one you choose:

- **+ Backlog** or **+ To do** to make it a card;
- **✕** if it isn't a task.

Nothing becomes a card by itself.

**By hand.** **+ New card**, or the **+** at the top of a column.

## Working with cards

- **Drag** a card to another column.
- **Click** a card to edit its title, notes, project and column, or to delete it. If it came from a session, the window says so.

![A card's window](../img/11-board-card.png)

- **▶ Start** opens Claude on the card. The first message holds the task, its notes and the context
  of the last session on it (goal, outcome, open steps, transcript). You see it and can edit it before
  it starts. The card goes *In progress* and the session stays linked: the card shows **●** while it is open,
  then its sessions and their cost.
- **Suggested moves.** When the summary of the card's last session says *completed* or *blocked*, or the step
  the card came from is ticked off, the card proposes **→ Done?** or **→ Blocked?** with the reason.
  It never moves by itself.
- **WIP limit.** *In progress* shows `yours: n / 3` and warns you when you go over it. Nothing is blocked.
- *Done* cards older than 14 days are hidden; a link shows them again.
- **All projects** filters the Board by project.

## By session

The **By session** tab shows the work left *inside the sessions*, cards or not:
for each session *in progress* or *blocked*, the steps to tick, the open questions and a personal note.
*Blocked* ones come first.

![By session, with "To summarise" at the top](../img/12-board-by-session.png)

- **To summarise**: sessions without an up-to-date summary, so what is left in them is not known yet.
  Summarise them one by one or with **Summarise all (haiku)**.
- **✓ Mark as completed** closes the session; **↪ Continue in a new session** makes a handoff.
- While the Board has no cards, it opens straight on *By session*.

## People

**People**, next to *Columns*, gives one lane per person. It is meant for the [team board](11-team.html):
on your own you see a single lane.

![People view](../img/13-board-people.png)

## From the CLI

```bash
qb board                       # the columns
qb board proposals             # the proposals, numbered
qb board accept 160a 1 -c todo # proposal 1 of session 160a, into To do
qb board add "Prepare the release" -p ~/work/shop-api
qb board mv a858 done
qb board start a858            # opens Claude on the card
qb todo                        # the "By session" view
qb done 160a 1 q1              # tick step 1 and question 1
```
