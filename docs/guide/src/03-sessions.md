# Sessions

**Sessions** (`g s`) shows the list on the left and the detail on the right.

![List and detail of a session](../img/03-session-detail.png)

## The list

- **Filters**: project, status and *empty* (also shows sessions without prompts). Below them you see how many
  sessions there are and their total cost.
- **Status icons**: ◐ in progress, ✗ blocked, ✓ completed, ~ abandoned, ? exploratory.
- **archived** means the session has a copy in Quirebook's archive; ⏳ means it expires within 7 days.
- Search (`/`) looks at titles, summaries and prompts.

In the list, the project shows as the name of the folder the session started in.

## The detail

### The three main buttons

- **▶ Open here** reopens the session *in the browser*. It is the real Claude Code (with `/rewind`,
  permissions and slash commands) running in a terminal inside the page.
  - If you close the page Claude keeps running: **▶ Back to terminal** reconnects you and replays the recent output.
  - **Close session** closes it the way you would close a terminal window. The conversation stays saved.
- **In the terminal** opens `claude --resume` in a new terminal tab (Windows Terminal on WSL).
  Without a graphical terminal it copies the command to the clipboard.
- **↪ Continue in a new session** makes a [handoff](05-handoff.md): worth it when the context is large.

### Claude Code in the browser

![▶ Open here: Claude Code in a terminal inside the page, one tab per open session (in the sandbox, a stand-in that replays the end of the conversation)](../img/08-terminal.png)

**▶ Open here** gives you Claude Code without leaving the page: the real `claude --resume`, in a terminal
inside the browser. You type exactly as you would in your own terminal, slash commands and permission
prompts included.

- The bar at the top follows the session live: **context** used and how much is left, the session's estimated
  **cost** (with *+$… here* for what you spent since opening it), **output** tokens, **cache** hit rate and the model.
- The session runs with the environment of `qb serve` (its `PATH` and variables), not of a new shell: if
  Quirebook runs as a service, see [Keep it running](01-getting-started.md#keep-it-running-open-it-like-an-app).
- **← Session** takes you back to the detail; Claude keeps working meanwhile, and the green *running* dot
  tells you it is still open.
- **Several sessions, in tabs.** Every session open in the browser gets a tab above the terminal, like a
  terminal app with several tabs: click one to switch, instantly and with its scrollback, without going back
  to the session list. **+** opens another session in a new tab (type to find it), **×** closes one (Claude
  closes, the session stays saved), a middle click does the same. From the keyboard: **Alt+1…9** goes to that
  tab, **Alt+PageDown** / **Alt+PageUp** to the next / previous one.
  The dot on each tab says what that Claude is doing: **orange** working, **green** waiting for you; a tab in
  **bold** has new output since you last looked at it. A tab whose Claude has ended stays, in italics, until you
  close it, so you can read the last message (**Reopen here** replaces it with a new one).
  Tabs belong to the server, not to the browser: a session opened on another device shows up here too.
  While terminals are open, **Terminal** in the header (with how many) takes you back to them from any page.
- **⟳ Redraw** puts the screen right when the text looks squeezed into narrow columns or the cursor sits above
  the input line, which can happen after moving or resizing the window: the terminal is fitted to the window
  again and Claude repaints the screen (it sends **Ctrl+L**, Claude Code's own redraw key, which keeps the
  conversation and what you are typing; you can also press it yourself). Tick **auto** to redraw by itself
  every time the window changes size or moves to a screen with another scale. While you drag the window
  edge, only the size it settles on is sent to Claude, and sizes of a minimised window are ignored.
- Combined with [remote access](12-remote.md), it is how you work on a server or your home machine from
  any browser, your phone included.
- **On a phone or tablet** a bar under the terminal adds the keys their keyboards lack: **Esc** (stops Claude,
  closes menus), **Tab**, **⇧Tab** (changes mode), the arrows, **^C** and **⏎**; **A−** and **A+** change the
  text size, remembered on each device. Turning the phone sideways gives Claude more columns.
- **Open on several devices at once**, it is the same Claude: everyone sees it live, but only one device types,
  the one that opened it last, and the terminal takes that device's size. The others show *Watching: typing on …*
  and a **Take control** button. When the device that types closes the page, the next one takes over. For a
  separate Claude with its own conversation, use **More → Open a copy here (fork)** instead.

Under the buttons, the grey line warns you when the context is heavy. In the example it is 236k tokens:
resuming that session after a pause rewrites all of it to the cache, and that costs.

### The summary

- **Status**, **goal**, **summary**, **Outcome**.
- **Next steps** and **Open questions** can be ticked. Ticks count everywhere in Quirebook (Board,
  handoffs, counts) and are tied to the step's text: if the summary is regenerated and a step's
  wording changes, it shows up unticked again.
- **Personal note**: the field under the questions, for a reminder of your own (*"Ask Marta…"*). It stays on this
  machine, never goes to the team, and goes into the message of a handoff.
- **Status**: by default the summary decides (*from the summary*). You can set it by hand; it holds
  until you work on the session again.
- **Tags** as labels; **Use the suggested title** takes the title the summary proposes.

If the summary is missing or old (the session went on after it), a button generates or updates it.
Updates are incremental: Claude receives the previous summary plus only the new events.

### Family

Related sessions: **fork**, **handoff** (sessions continued from this one) and sessions started by this one.
The full view is **More → Tree** (`g t`).

![The Tree page: families of sessions](../img/31-tree.png)

### The tabs at the bottom

- **Conversation**: the conversation in markdown, with tools grouped; *Newest first* reverses the order.
- **Prompts**: only your messages.
- **Modified files**: the files touched with Edit/Write.
- **Details**: period, tokens, model, cost, tools used.

## The session's "More" menu

![The less frequent actions](../img/04-session-more.png)

| Action | When you need it |
|---|---|
| Copy the command to resume | To paste `claude --resume …` wherever you like |
| Open a copy here / in the terminal (fork) | The session is already open elsewhere, or you want to try another way without touching the original |
| Open here with Remote Control | Reopens it here and makes it reachable from claude.ai/code and the Claude app (phone) too |
| Add tag | Your own labels (`qb tag`) |
| Move to another project… | The session ended up in the wrong project. Only Quirebook's grouping changes; files are untouched |
| Share with the team… / Keep private | See [Sharing](10-sharing.md) |
| Update the summary / Redo from scratch (sonnet) | An updated summary, or one redone with a stronger model |
| Update the archive copy / Remove from the archive | See [Cleanup](09-cleanup.md) |
| Delete session… | Moves it to the trash, with warnings and a confirmation |

## Title

Click the title to change it (or `qb rename <id> "Title"`). Quirebook writes it the way `/rename` does:
it appends a line at the end of the file, which is never rewritten.

> If the session is open at that moment, Claude may overwrite the title it holds in memory. In that case use `/rename` inside the session.
