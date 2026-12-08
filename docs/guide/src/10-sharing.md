# Several machines and sharing

Quirebook shares **knowledge, never transcripts**: transcripts contain secrets and personal paths.
What travels is a session's *card*: title, author, machine, branch, status, goal, summary,
outcome, open steps, questions, topics and files touched (relative to the project). Cost travels only if the team allows it.

The same mechanism covers two cases: you alone on several machines (laptop and server), or a team.

## Requirement: an initialised project

Sharing needs the stable id of `.quirebook/project.json` ([Projects](06-projects.html)).
The project also needs a git remote, because the cards travel with git.

## Turning sharing on

On the project page, in the **Sharing** section, tick **Share with the team**. From the CLI:

```bash
cd ~/work/shop-api
qb share on            # default rule: review
qb share status
```

**Where the cards go**: on a separate git branch, **`quirebook`**. Quirebook writes it without a checkout:
your branch, staged files and working tree are never touched, and the code history stays clean.
Syncing (fetch and push) happens by itself: right after you publish, then every 10 minutes while `qb serve`
runs, or with **Sync now** or `qb share sync`.

**Nothing goes out before you confirm.** The first push of a project, and again whenever the remote changes,
asks you first. It shows the address and, for GitHub, whether the repository is **public**.

## Team rules

The rules live in `project.json` (**Team rules** on the project page, or `qb share set`):

| Rule | Default | Meaning |
|---|---|---|
| `share_policy` | `review` | `off`: nothing · `review`: only what you publish, after seeing the card · `auto`: everything |
| `show_costs` | off | cost and tokens on the cards |
| `storage` | `branch` | `branch` (the `quirebook` branch) or `folder` (`.quirebook/` in the code, committed by hand) |
| `wip_limit` | 3 | cards *in progress* per person on the team board |

Everyone can be **stricter for themselves** (*For me*, `qb share set --mine review|off|follow`), never looser.

## Publishing (the "review" rule)

The project page shows **Waiting for your review**:

- **Look and publish…** shows *exactly* the card that will be shared;
- **Keep private** keeps the session out for good.

Before a card is written, secrets in well-known formats (`sk-…` keys, GitHub tokens, AWS keys, JWTs, `password=…`)
are replaced with `[redacted]`. It lowers the risk, it does not remove it: read the card before publishing it.

```bash
qb publish 160a --preview     # what the card will look like
qb publish 160a               # publish it
qb private 548a               # never share this one
```

## Continuing on another machine

On the other machine, after syncing, the project page shows **From other machines**:

- **↪ Continue here** (`qb continue <id>`) opens a new session whose first message is the card:
  goal, outcome, open steps, files;
- the card was written by another machine (or another person), so the message is **shown to you first**
  and you can edit it.

## Cleaning up the history

Git keeps every version of the cards. If something went out that shouldn't have, first fix the card or
stop sharing it, then:

```bash
qb share purge      # replaces the quirebook branch with a single commit, here and on the remote
```

Your code and its history are not touched. If a secret leaked, the real fix is still to change it.
