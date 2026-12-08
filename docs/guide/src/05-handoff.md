# Handoff: continue in a new session

A long session carries its whole context. Every answer rereads the whole conversation, and after
a pause the cache has expired: the context must be written again, which is the most expensive part.

A **handoff** starts a new session instead, whose first message holds:

- the goal, what was done and the outcome;
- **only the steps not yet ticked off** and the open questions;
- your personal note and the modified files;
- the path of the original transcript, so the new session can look up a detail in it.

## How

1. Open the session and press **↪ Continue in a new session**. You also find it on Today, on the Board *By session*
   and in the tips on Costs.
2. If the summary is missing or old, Quirebook generates or updates it first.
3. The window opens with the message already written: **read it and edit it** if needed.
4. If you want, tick **Mark the starting session as completed**.
5. Choose where to open it: **Open here**, **In the terminal** or **In background**.

![The handoff message, editable before it starts](../img/05-handoff.png)

The parent → child link is saved and shown in *Family* and in **Tree**.

## Handoff or fork?

| | Fork | Handoff |
|---|---|---|
| Context | The whole conversation, copied | The summary, a few thousand tokens |
| Cost per answer | Same as the original | Starts like a new session |
| When | Try an alternative *now*, with all the context | Pick up a long piece of work after a pause |

## When it really pays off

Quirebook does not take it for granted: it estimates it on **your** sessions.

```bash
qb costs --handoff            # "what if I had handed off whenever the context passed 200k?"
qb costs --handoff --at 120   # another threshold, in thousands of tokens
```

For each session past the threshold the table shows:

- **HANDOFFS**: how many handoffs you would have made;
- **PAID**: what you paid after the threshold;
- **WITH HANDOFF**: what you would have paid with handoffs;
- **SAVED**: the difference;
- **REREAD**: how many tokens the new session could read again (files, transcript) before the saving is gone.

A new session doesn't start from zero: the system prompt, tools and CLAUDE.md already weigh a few tens of thousands of tokens.
So a handoff shortly before a session ends can cost more than it saves.

## From the CLI

```bash
qb handoff 160a --show               # show the message, create nothing
qb handoff 160a -m "Focus on the tests" --close-parent
```
