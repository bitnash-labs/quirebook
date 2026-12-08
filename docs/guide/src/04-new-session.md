# New session and templates

**+ New** at the top (or the `n` key) opens the *New session* window.

![The New session window](../img/07-new-session.png)

## The fields

- **Template**: a saved template (folder, title and first message).
- **Working folder**: where Claude will start. If it is inside a project, the session belongs to that project.
- **Title**: the title, chosen before starting (`claude -n`).
- **First message**: the first message, with the initial context. It can be empty.
- **Advanced options**: the model (`opus`, `sonnet`…; empty = the default one) and additional system instructions.

## Where to start it

| Button | What happens |
|---|---|
| **Open here** | Claude in the browser, inside the page |
| **In the terminal** | A new terminal tab |
| **In background** | Starts without a window (`claude -p`): good for a long, non-interactive task |
| **Copy command** | Copies the command, to run it wherever you like |

Quirebook chooses the session id before starting it (`--session-id`), so it finds it right away.

## Session templates

**Save as template** saves the folder, title and message. In the title and the message, `{date}` and `{time}`
are replaced when the template is used. For example:

```bash
qb template add daily -C ~/work/shop-api -n "Daily {date}" -m "Read CLAUDE.md and tell me what is still open"
qb new -t daily
```

Templates live in `~/.config/quirebook/templates.json`.

> Don't confuse them with **project templates** (`base`, `python`, `web`), which prepare a whole
> folder: they are in the [Projects](06-projects.html) chapter.

## From the CLI

```bash
qb new -C ~/work/blog -n "Dark mode" -m "Add dark mode"        # interactive
qb new -C ~/work/blog -n "Lint" -m "Fix the warnings" --bg     # in the background
qb new ... --dry-run                                           # only print the command
```
