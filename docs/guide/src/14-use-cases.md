# Use cases

Typical scenarios, from start to finish. Each step links to the chapter that explains it.

## 1. I'm starting a new project

1. **Projects → + New project**: choose the folder, a template (`python`, `web`, `base`) and write the goal
   ([Projects](06-projects.md#creating-a-project)).
2. Check the preview and press **Create project**.
3. On the project page press **+ New session here**. A good first message is *"read CLAUDE.md and propose a plan"*.
4. If you don't like the folder's name, use **rename**.

## 2. Picking up work in the morning

1. Open **Today** ([chapter](02-today.md)).
2. *Needs attention* → **Summarise**: now you know what is left in every session.
3. Look at *To resume*: *blocked* ones are at the top, each with its next step.
4. If the session is small and recent: **▶ Open here**. If it is large or has been idle for hours: **↪ Continue** ([Handoff](05-handoff.md)).

## 3. A session has grown huge

The line under the buttons tells you, or a tip on **Costs**.

1. Open the session, check the summary and **tick the steps already done**: they must not end up in the handoff.
2. Add a personal note if there is something to remember.
3. **↪ Continue in a new session**, read the message again and tick *Mark the starting session as completed*.
4. Now and then check with `qb costs --handoff` how much it really pays off.

## 4. Planning the week's work

1. **Board → proposals**: turn the steps that matter into cards (**+ To do**) and dismiss the others (**✕**).
2. Add by hand what doesn't come from a session (**+ New card**).
3. When you start: **▶ Start** on the card. Claude starts with the right context and the card goes *In progress*.
4. When you finish: accept **→ Done?**, or drag the card ([Board](07-board.md)).

## 5. I started Claude in the wrong folder

1. **More → Tidy up** proposes *In the wrong project → Move to …* ([Cleanup](09-cleanup.md)).
2. Or, from the session: **More → Move to another project…**
3. If the work goes on, hand it off inside the right project, so Claude finds CLAUDE.md and the memory.

## 6. I want to keep my history

1. **Archive → Retention → 10 years**, or `qb retention set 3650`.
2. If you also want a safety copy outside `~/.claude`: **Automatic archive** ([Cleanup](09-cleanup.md#archive)).

## 7. Cleaning up

1. **Tidy up**: empty and duplicate sessions to the trash; *in progress* sessions idle for a month, close them or continue them.
2. `qb rm --older-than 60 -p <project>` for finished projects. Sessions with warnings are skipped.
3. After a few weeks, **Trash → Empty trash**.

## 8. Working on two machines (PC and server)

1. The project must be initialised and have a git remote.
2. On machine A: **Sharing → Share with the team**, then publish the sessions you want to take along
   ([Sharing](10-sharing.md)).
3. On machine B: clone or update the repository and open the project in Quirebook. Under **From other machines** press **↪ Continue here**.
4. Or, to *look at* machine B without sharing anything: **Machines → + Add a machine** ([Remote](12-remote.md)).

## 9. Checking from my phone

1. Set up Tailscale and the certificate once ([step by step](12-remote.md#step-by-step-with-tailscale)), then on the server:
   `qb serve --remote --host <tailscale address> --allow-host <tailscale name> --tls-cert … --tls-key …`.
2. On the server run `qb remote qr`; on the phone, with Tailscale on, scan it and press **Request access**.
   Approve it on the server (**Machines**, or `qb remote approve CODE --run`): **read only** to look, or **read and run** to work.
3. Open a session and press **▶ Open here**: Claude Code runs on the server, in the phone's browser
   ([Claude Code in the browser](03-sessions.md#claude-code-in-the-browser)).
4. Or **More → Open here with Remote Control**, which also makes it reachable from the Claude app.

## 10. Handing work over to a teammate

1. Shared project with the `review` rule: publish the session's card (**Look and publish…**).
2. On the Board, put the card *On the team board*.
3. Your teammate sees it, presses **I'll take it** and then **▶ Start**: the first message holds your summary ([Team](11-team.md)).

## 11. I shared something sensitive by mistake

1. **Keep private** on the session (or fix the card).
2. `qb share purge` to remove the old version from the history of the `quirebook` branch.
3. If it was a secret, **change it**: whoever already fetched has a copy.
