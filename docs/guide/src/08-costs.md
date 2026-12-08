# Costs and usage

## Costs

**Costs** (`g c`) uses the costs Claude Code records for each session and reasons in tokens, which are measured.

![Costs and context](../img/30-costs.png)

- **At the top**: last 7 and 30 days, average per session and the **share of input read from the cache**.
  The higher the better, because the cache costs far less.
- **Tips to spend less**: concrete tips, each with its own button:
  - **a huge session still in progress**: a [handoff](05-handoff.html) is better than resuming it;
  - **a session started in the home folder**: there Claude finds neither CLAUDE.md nor memory; better to create a project;
  - **a CLAUDE.md that is too heavy**: it goes into every request; move the details into files read only when needed;
  - **cache poorly used**: long pauses, model changes, frequent compactions.
- **Cost per project**: with the *fixed/request* column, that is how many of the project's tokens (CLAUDE.md and
  the memory index) go into every request.
- **By month** and the most expensive sessions.

Token estimates from text (~3.5 characters per token) are indicative.

## "Would a handoff have saved money?"

```bash
qb costs --handoff
```

It redoes the maths on your real sessions. The [Handoff](05-handoff.html#when-it-really-pays-off) chapter explains how to read the table.

## Usage

**More → Usage** (`g u`) shows what Claude Code's `/usage`, `/stats` and `/status` show, read from its local
files without changing them.

![Usage](../img/33-usage.png)

- **Plan limits**: the 5-hour session and the week, with their reset time, as last fetched by Claude Code.
  For the value right now, open `/usage` in a session. The `7% · 29%` indicator at the top is the same data.
- **Activity**: a calendar of the last year, favourite model, total tokens, active days, streaks.
- **Claude Code**: version, default model and settings, read only. Values that may hold secrets are hidden.

## Statistics from the CLI

```bash
qb stats --by project      # or month, day, model
qb ls -p shop-api          # a project's sessions, with cost and context
```
