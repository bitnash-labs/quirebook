# Team

The team uses the same mechanisms as [sharing](10-sharing.html), plus three things.

## Who works on what

Shared cards carry the author (git `user.name`, never the email). The project page and `qb team` show,
for each person, their sessions, open steps and, if the team allows it, cost.

## The team board

In a shared project a card can be a **team card**: everyone sees it on their own Board.
It travels on the same `quirebook` branch, one file per card.

- **Which cards**:
  - with `review`, a card stays yours until you tick *On the team board* (`qb board share <card>`);
  - with `auto`, every new card of the project is a team card.
- **I'll take it** (`qb board claim`): the card shows your initials. **▶ Start** on a card nobody has takes it for you.
  Taking someone else's card asks for confirmation.
- **People**: one lane per person, plus *Nobody yet*. Dragging a card into someone's lane gives it to them.
- **WIP per person**: the `wip_limit` rule (default 3). Going over it asks for confirmation; it is never blocked.
- **Conflicts**: the most recent change wins. A deleted card leaves a marker, so it disappears for everyone.
- **What it holds**: title, notes (secrets `[redacted]`), column, assignee, author and who changed it last.
  Never conversations, costs or paths.
- **▶ Start** on a card a teammate worked on puts the summary of their shared session in the first message.
  The message is theirs, so you see it first.

While the Board is open, Quirebook fetches the team's changes at most every minute and sends yours right after each change.

## Shared project templates

**Machines → Team templates** (`qb team --templates /path/to/folder`) adds a folder of shared templates
to **+ New project**, for example a repository everyone clones. With the same name, yours win, then the team's, then the included ones.

> **When it is really worth it.** For a team, the most useful part is the session cards and handoffs between people.
> The team board makes sense for small teams that don't already have a tracker.
