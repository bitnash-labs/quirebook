# Projects

## What a project is for Quirebook

Claude Code has no real projects: it keeps a data folder for each working directory.
For Quirebook a project is:

- the **root of the main git repository** of the folder where you started Claude. So subfolders and
  worktrees (including those of `claude -w`) end up together;
- outside git, **the folder itself**.

Several sessions of the same project don't share the conversation. They share the files, the `CLAUDE.md`
files and Claude's automatic memory (`~/.claude/projects/<folder>/memory/`). The project page shows exactly this.

## The list

**Projects** (`g o`) lists the projects, each with its sessions, pending steps, cost and last activity.
*also memory-only* also shows projects with nothing left but memory (their sessions were deleted by the automatic cleanup).

## A project's page

![The Shop API project](../img/21-project.png)

- **Header**: name, current branch, folder, description, id and template. **+ New session here**
  opens a session in the project's folder.
- **Sessions**: grouped by folder or worktree, each with its status and open steps.
- **Files modified by multiple sessions**: shows up when two sessions touched the same file.
  - It is *high* if both are open now, *medium* if both were active in the last 24 hours.
  - It only sees Edit/Write, not changes made through Bash: an aid, not a guarantee.
- **Sharing**: sharing with other machines and with the team ([chapter 10](10-sharing.md)).
- **Shared context**: the `CLAUDE.md` files (project, `.claude/`, local and global) and the memory files,
  which you can open. This is what every session reads when it starts.

## Creating a project

![The New project window](../img/22-new-project.png)

**Projects → + New project** prepares a folder, new or existing, for working with Claude:

- a short `CLAUDE.md` with name, goal and working rules. It is short on purpose: it goes into every request, so it costs;
- `.claude/settings.json` with permissions suited to the project type (`uv run`, `npm run`…);
- `.gitignore`, adding only the missing lines, and a git repository with no commits;
- `.quirebook/project.json` with a **stable id**: it travels with git, and from then on the project is
  recognised by its id, not by its folder.

It never overwrites an existing file: the preview says what will be created, completed or skipped.
The included templates are `base`, `python` and `web`. Yours go in `~/.config/quirebook/project-templates/`.

```bash
qb init ~/work/shop-api -t python -d "REST API for the shop" --dry-run   # preview
qb init ~/work/shop-api -t python -d "REST API for the shop" --start     # and open the first session
```

An existing project is initialised from its page, with **initialise**: it only adds the missing files.

## Name and identity

By default the name is the folder's. In an initialised project the name lives in
`project.json` and you change it with **rename**, next to the id:

![Renaming a project](../img/23-rename.png)

The new name travels with git, so the team sees the same name. The folder is not touched.
From the CLI: `qb project shop-api --rename "Shop API"`.

**Moved or renamed folder.** Quirebook recognises the project by its id in the new place:

- the old sessions join the new ones;
- Board cards, sessions moved by hand and sharing settings follow the project.

Two copies of the same project, on the other hand, stay separate.

> Claude Code's automatic memory is tied to the folder: after a move Claude starts
> a new one. The old one is still shown in the shared context.

## A session in the wrong project

It happens: you start Claude in the home folder and work on a project. Two ways out:

- from the session, **More → Move to another project…**;
- from the CLI, `qb assign <id> <folder>`.

The move only changes Quirebook's grouping: the session still resumes in its original folder.
**Tidy up** suggests it on its own when a session in the home folder modified a project's files.
