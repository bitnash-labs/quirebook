"""Commands for the session tree, sharing, machines, remote access, team and reorganising."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _cli():
    from . import cli
    return cli


def _groups(idx, state):
    from . import projects
    return projects.grouped(idx.all(), state)


def _root_of(arg: str | None, groups: dict) -> str:
    """Project root from a path (default: current folder) or a name."""
    from .projects import project_root
    if arg and arg in groups:
        return arg
    path = Path(arg or ".").expanduser()
    if path.is_dir():
        root = project_root(str(path.resolve()))
        if root in groups or (Path(root) / ".quirebook").is_dir():
            groups.setdefault(root, [])
            return root
    if arg:
        hits = [r for r in groups if Path(r).name.lower() == arg.lower()]
        if len(hits) == 1:
            return hits[0]
    sys.exit(f"Project not found: {arg or Path.cwd()}")


# --- tree --------------------------------------------------------------------------------

KIND_LABEL = {"fork": "fork", "handoff": "handoff", "subprocess": "started by"}


def cmd_tree(args):
    from . import tree
    from .tasks import State
    c = _cli()
    idx, state = c.load(args), State()
    ss = [s for s in idx.all() if s.n_prompts > 0 or args.all]
    links = state.all_links()
    if args.session:
        s = c.get(idx, args.session)
        lin = tree.lineage(s.session_id, idx.all(), links)
        forest = [lin["tree"]] if lin["tree"] else []
    else:
        forest = tree.build(ss, links, only_families=not args.all)[: args.limit]
    if not forest:
        print("No related sessions (forks, handoffs, sessions started by others, subagents).")
        return

    def show(n, prefix="", last=True, top=True):
        branch = "" if top else ("└─ " if last else "├─ ")
        kind = f"[{KIND_LABEL.get(n['kind'], n['kind'])}] " if n["kind"] else ""
        ns = len(n["subagents"])
        subs = f"  +{ns} subagent{'s' if ns > 1 else ''}" if ns else ""
        print(f"{prefix}{branch}{kind}{n['session_id'][:8]}  {c.fmt_ts(n['last_ts'])}  "
              f"{c.clip(n['title'], 60)}  ({n['n_prompts']} prompt{'s' if n['n_prompts'] != 1 else ''}){subs}")
        kids = n["children"]
        for i, k in enumerate(kids):
            show(k, prefix + ("" if top else ("   " if last else "│  ")), i == len(kids) - 1, False)

    for r in forest:
        show(r)
        print()


# --- sharing -----------------------------------------------------------------------------

def _push_ok(root, yes: bool = False) -> bool:
    """Before the first push of a project's cards (or to a new remote address): ask."""
    from . import knowledge
    t = knowledge.push_target(root)
    if not t["url"] or t["approved"]:
        return True
    vis = {"public": "PUBLIC: anyone can read the cards", "private": "private",
           "unknown": "visibility unknown"}[t["visibility"]]
    print(f"The cards will be sent to the branch 'quirebook' of {t['url']} ({vis}).")
    if not yes:
        if not sys.stdin.isatty():
            print("Confirm with: qb share sync --yes")
            return False
        if input("Send them, and keep syncing this project? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Not sent: the cards stay on the local branch.")
            return False
    knowledge.approve_push(root)
    return True


def cmd_share(args):
    from . import knowledge
    from .tasks import State
    c = _cli()
    idx, state = c.load(args), State()
    groups = _groups(idx, state)
    root = _root_of(args.project, groups)
    try:
        if args.action in ("on", "off"):
            knowledge.set_shared(root, args.action == "on", args.policy)
            print(f"Sharing {'ON (' + knowledge.team_settings(root)['share_policy'] + ')' if args.action == 'on' else 'OFF'} for {root}")
            if args.action == "off":
                print("The cards already in .quirebook/sessions stay: delete them by hand if you want.")
                return
        if args.action == "set":
            onoff = lambda v: None if v is None else v == "on"
            knowledge.set_team_settings(root, share_policy=args.policy, show_costs=onoff(args.costs),
                                        allow_transcripts=onoff(args.transcripts), storage=args.storage,
                                        wip_limit=args.wip)
            if args.sync:
                knowledge.set_sync_mode(args.sync)
            if args.stop_sending:
                knowledge.approve_push(root, False)
                print("Sending stopped for this project: the next sync asks again.")
            if args.mine:
                knowledge.set_personal_policy(root, None if args.mine == "follow" else args.mine)
            args.action = "status"
    except ValueError as e:
        sys.exit(str(e))
    if args.action == "purge":
        return _share_purge(root, groups, state, args.yes)
    if args.action in ("on", "sync"):
        if not knowledge.is_shared(root):
            sys.exit(f"Sharing is off for {root}: qb share on {root}")
        if knowledge.team_settings(root)["storage"] == "branch" and not args.local:
            _push_ok(root, args.yes)
            res = knowledge.sync_network(root, groups.get(root, []), state, state.all_links())
            if not res["ok"]:
                print(f"Cards written: {len(res.get('written', []))} (saved on the local branch)")
                sys.exit(f"Sync failed: {res['error']}")
            where = ("pushed to " + res["remote"] if res["pushed"] else
                     "saved locally: sending not confirmed" if res.get("needs_approval") else
                     "up to date" if res.get("remote") else "saved locally (no remote)")
            bd = res.get("board") or {}
            print(f"Cards written: {len(res['written'])}, removed: {len(res['removed'])}"
                  + (f" · team board: {bd.get('received', 0)} received, {bd.get('sent', 0)} sent" if bd else "")
                  + f" · branch 'quirebook' {where}")
        else:
            res = knowledge.sync_project(root, groups.get(root, []), state, state.all_links())
            print(f"Cards written: {len(res['written'])}, removed: {len(res['removed'])}")
        if knowledge.effective_policy(root) == "review":
            n = len(knowledge.to_review(root, groups.get(root, []), state))
            if n:
                print(f"{n} session(s) waiting for your review: qb share status, then qb publish <id>")
        if knowledge.team_settings(root)["storage"] == "folder":
            print(f"Next: git -C {root} add .quirebook && git -C {root} commit -m 'Quirebook: session cards'")
        return
    # status
    me = knowledge.machine()
    print(f"Project:  {root}")
    t = knowledge.team_settings(root)
    mine = knowledge.personal_policy(root)
    print(f"Sharing:  {knowledge.effective_policy(root)}   (project rule: {t['share_policy']}"
          f"{', your limit: ' + mine if mine else ''}; this machine: {me['name']}, {me['id'][:8]})")
    print(f"Costs on cards: {'visible' if t['show_costs'] else 'hidden'} · "
          f"whole conversations: {'allowed' if t['allow_transcripts'] else 'never'} · "
          f"team board WIP limit: {t['wip_limit'] or 'none'} per person")
    sy = knowledge.sync_status(root)
    if sy["storage"] == "branch":
        print(f"Cards on the git branch 'quirebook' (remote: {sy.get('remote') or 'none'}; "
              f"{sy.get('ahead', 0)} to push, {sy.get('behind', 0)} to fetch; sync {knowledge.sync_mode()})"
              + (f"\n  last error: {sy['error']}" if sy.get("error") else ""))
    else:
        print("Cards in .quirebook/ (folder): commit and push them with git")
    waiting = knowledge.to_review(root, groups.get(root, []), state)
    if waiting:
        print(f"\nWaiting for your review ({len(waiting)}): see the card with `qb publish <id> --preview`")
        for s in waiting[: args.limit]:
            print(f"  {s.session_id[:8]}  {c.fmt_ts(s.last_ts)}  {c.clip(s.title, 60)}")
    ms = knowledge.machines(root)
    if ms:
        print("Machines:")
        for m in ms:
            print(f"  {m.get('name'):20} {m.get('root')}  last seen {c.fmt_ts(m.get('last_seen'))}"
                  + ("  (this one)" if m["this"] else ""))
    local_ids = {s.session_id for s in groups.get(root, [])}
    others = knowledge.other_cards(root, local_ids)
    if others:
        print(f"\nSessions from other machines ({len(others)}):")
        for x in others[: args.limit]:
            print(f"  {x['session_id'][:8]}  {c.fmt_ts(x.get('last_ts'))}  "
                  f"{(x.get('machine') or {}).get('name', '?'):12} {x.get('author') or '':12} "
                  f"{x.get('status') or '':12} {c.clip(x.get('title') or '', 50)}")
        print("\nContinue one here: qb continue <id>")


def cmd_publish(args):
    """Review policy: share these sessions' cards (after looking at them with --preview)."""
    from . import knowledge
    from .tasks import State, effective_status, items
    c = _cli()
    idx, state = c.load(args), State()
    groups = _groups(idx, state)
    root_of = {s.session_id: r for r, ss in groups.items() for s in ss}
    for ref in args.sessions:
        s = c.get(idx, ref)
        root = root_of.get(s.session_id)
        if not root or knowledge.project_meta(root) is None:
            sys.exit(f"{s.session_id[:8]}: its project is not initialised (qb init)")
        if args.preview:
            status, _ = effective_status(s, state.get(s.session_id))
            card = knowledge.card(s, root, status, [i for i in items(s, state.done_keys(s.session_id)) if not i["done"]])
            if not knowledge.team_settings(root)["show_costs"]:
                card.pop("cost_usd", None); card.pop("tokens", None)
            import json
            print(json.dumps(card, indent=2, ensure_ascii=False))
            continue
        if not args.undo and not s.ai_summary:
            sys.exit(f"{s.session_id[:8]}: summarise it first (qb summarize {s.session_id[:8]})")
        if not args.undo and knowledge.effective_policy(root) == "off":
            sys.exit(f"Sharing is off for {root}")
        state.set_published(s.session_id, not args.undo)
        res = knowledge.sync_project(root, groups.get(root, []), state, state.all_links())
        print(f"{s.session_id[:8]}  {'unpublished' if args.undo else 'published'}"
              f"  (cards written {len(res['written'])}, removed {len(res['removed'])})")
    if not args.preview:
        if knowledge.team_settings(root)["storage"] == "folder":
            print("Then commit and push .quirebook/ with git.")
        else:
            sent = _push_ok(root)
            res = knowledge.sync_network(root, groups.get(root, []), state, state.all_links())
            print(("Synced with the team (branch 'quirebook')." if sent else "Saved on the local branch only.")
                  if res["ok"] else f"Not synced yet: {res['error']}")


# --- board -------------------------------------------------------------------------------

def _share_purge(root, groups, state, yes: bool) -> None:
    from . import knowledge
    try:
        p = knowledge.purge_plan(root)
    except ValueError as e:
        sys.exit(str(e))
    if not p["commits"]:
        print("Nothing to remove: no cards were ever written on the branch 'quirebook' of this project.")
        return
    where = (f"{p['remote']} ({p['remote_url']}{', PUBLIC repository' if p['visibility'] == 'public' else ''})"
             if p["remote"] else "this machine only (no remote)")
    print(f"Project: {root}\nBranch 'quirebook': {p['files']} files, {p['commits']} commits of history, on {where}.\n")
    print("After a normal sync, the branch is replaced by a single commit with the current files: earlier")
    print("versions of the cards (changed, unpublished or deleted ones) are no longer in its history.")
    print("Machine files written by older versions also lose the project's path. Your code is not touched.\n")
    print("Still to know:")
    print("  - teammates who already fetched the branch keep the old history in their clone until their")
    print("    next sync (Quirebook then moves them onto the new one, and git drops the old versions later);")
    print("  - GitHub and other hosts may keep unreachable commits for a while: for a leaked secret,")
    print("    change the secret, and ask the host's support to purge the cached commits.")
    if not _cli().confirm("\nRemove the history of the branch 'quirebook'?", yes):
        sys.exit("Nothing changed.")
    try:
        res = knowledge.purge_history(root, groups.get(root, []), state, state.all_links())
    except Exception as e:                       # GitError, ValueError: nothing was changed
        sys.exit(f"Not done: {e}")
    print(f"Done: {res['commits_removed']} old commits removed from the branch"
          + (f", {res['paths_removed']} machine files without the path" if res.get("paths_removed") else "")
          + (f"; {res['remote']} updated." if res.get("pushed") else "; only here (nothing on a remote yet)."))


def _board_synced(root, groups, state):
    """A team card changed: onto the branch now; to the team if sync is automatic."""
    from . import knowledge
    if not root or not knowledge.is_shared(root):
        return
    knowledge.sync_project(root, groups.get(root, []), state, state.all_links())
    if knowledge.team_settings(root)["storage"] == "branch" and knowledge.sync_mode() == "auto" \
            and knowledge.push_approved(root):
        res = knowledge.sync_network(root, groups.get(root, []), state, state.all_links())
        if not res["ok"]:
            print(f"Saved on the local branch; not sent yet: {res['error']}")
    elif knowledge.team_settings(root)["storage"] == "branch":
        print("Saved on the local branch: `qb share sync` sends it to the team.")


def _wip_ok(state, item_id, col=None, person=None, force=False):
    from . import teamboard
    msg = teamboard.wip_warning(state, item_id, col, person)
    if msg and not force:
        sys.exit(msg + " Use --force to go over the limit.")


def cmd_board(args):
    from . import actions, board, teamboard
    from .tasks import State
    c = _cli()
    idx, state = c.load(args), State()
    board.init(state)
    groups = _groups(idx, state)
    root_of = {s.session_id: r for r, ss in groups.items() for s in ss}
    for r in groups:                                  # the team's cards in first (no network)
        if r.startswith("/") and Path(r).is_dir() and teamboard.shareable(r):
            from . import knowledge
            knowledge.sync_project(r, groups[r], state, state.all_links())
    try:
        if args.action == "add":
            root = _root_of(args.project, groups) if args.project else None
            team = args.team if args.team is not None else teamboard.default_team(root)
            if team and not teamboard.shareable(root):
                sys.exit("Team cards need a project with sharing on (-p PROJECT; qb share on)")
            it = board.add(state, " ".join(args.args), col=args.col or "backlog", root=root,
                           team=team, author=teamboard.me(root))
            print(f"{it['id'][:6]}  added to {board.COLUMN_LABELS[it['col']]}"
                  + (" (team board)" if it["team"] else ""))
            if it["team"]:
                _board_synced(root, groups, state)
            return
        if args.action in ("mv", "move"):
            ref, col = args.args[0], args.args[1]
            it = board.get(state, ref)
            _wip_ok(state, it["id"], col, force=args.force)
            it = board.move(state, it["id"], col, by=teamboard.me(it["root"]))
            print(f"{it['id'][:6]}  → {board.COLUMN_LABELS[it['col']]}")
            if it["team"]:
                _board_synced(it["root"], groups, state)
            return
        if args.action == "rm":
            it = board.get(state, args.args[0])
            board.remove(state, it["id"], by=teamboard.me(it["root"]))
            print("removed" + (" (for the whole team)" if it["team"] else ""))
            if it["team"]:
                _board_synced(it["root"], groups, state)
            return
        if args.action in ("claim", "unclaim"):
            it = board.get(state, args.args[0])
            who = teamboard.me(it["root"])
            if args.action == "claim":
                if it["team"] and it["assignee_id"] and it["assignee_id"] != who["id"] and not args.force:
                    sys.exit(f"{it['assignee_name']} has already taken this card: use --force to take it anyway")
                _wip_ok(state, it["id"], None, who, args.force)
            try:
                it = teamboard.assign(state, it["id"], who if args.action == "claim" else None, args.force)
            except teamboard.Taken as e:
                sys.exit(f"{e}: use --force to take it anyway")
            print(f"{it['id'][:6]}  " + (f"taken by {who['name']}" if args.action == "claim" else "nobody has it now"))
            _board_synced(it["root"], groups, state)
            return
        if args.action == "share":
            it = board.get(state, args.args[0])
            it = teamboard.set_team(state, it["id"], not args.undo)
            print(f"{it['id'][:6]}  " + ("on the team board" if it["team"] else
                                         "off the team board (deleted for the others, kept here as yours)"))
            _board_synced(it["root"], groups, state)
            return
        if args.action == "accept":
            sref, n = args.args[0], int(args.args[1])
            s = c.get(idx, sref)
            steps = [p for p in board.proposals([s], state, root_of)]
            if not 1 <= n <= len(steps):
                sys.exit(f"Proposal {n} not found: qb board proposals")
            it = board.accept(state, s, steps[n - 1]["key"], root_of.get(s.session_id), col=args.col or "backlog")
            print(f"{it['id'][:6]}  added to {board.COLUMN_LABELS[it['col']]}: {it['title']}")
            return
        if args.action == "start":
            it = board.get(state, args.args[0])
            all_ = {s.session_id: s for s in idx.all()}
            linked = [all_[x] for x in board.links(state).get(it["id"], []) if x in all_]
            source = all_.get(it["source_session"]) if it["source_session"] else None
            cwd = it["root"] or (source.cwd if source else None) or (linked[-1].cwd if linked else None) or "."
            ns = actions.NewSession(cwd=cwd, name=it["title"][:80],
                                    prompt=board.start_prompt(it, linked, source, state))
            if args.dry_run:
                print(ns.shell_command())
                return
            who = teamboard.me(it["root"])
            mine = {who["id"], teamboard.me(None)["id"]}
            others = {it[k + "_name"] or "a teammate" for k in ("author", "updated_by")
                      if it["team"] and it[k + "_id"] and it[k + "_id"] not in mine}
            if it["team"] and it["assignee_id"] and it["assignee_id"] != who["id"] and not args.force:
                sys.exit(f"{it['assignee_name']} has taken this card: use --force to start anyway")
            _wip_ok(state, it["id"], "doing", who if it["team"] else None, args.force)
            if others:
                _confirm_prompt(ns.prompt, " and ".join(sorted(others)), args.yes)
            board.link(state, it["id"], ns.session_id, by=who)
            if it["team"]:
                _board_synced(it["root"], groups, state)
            actions.start_session(ns, "interactive")
            return
    except (LookupError, ValueError, IndexError) as e:
        sys.exit(str(e) if not isinstance(e, IndexError) else "Missing arguments: see qb board -h")
    live = {s.session_id for s in idx.all() if actions.is_probably_live(s)}
    v = board.view(idx.all(), state, live, root_of)
    v["projects"] = sorted({r for r in root_of.values() if r})
    v = teamboard.decorate(v, state)
    if args.project:
        proj = _root_of(args.project, groups)
        for col in v["columns"]:
            col["cards"] = [x for x in col["cards"] if x["root"] == proj]
    if args.people:
        lanes = [("me", v["me"]["name"] + " (you)")] + [(p["id"], p["name"]) for p in v["people"]] + [(None, "Nobody yet")]
        for pid, name in lanes:
            cards = [(col, x) for col in v["columns"] for x in col["cards"]
                     if (pid == "me" and x["mine"]) or (pid and pid != "me" and x["assignee"] and x["assignee"]["id"] == pid)
                     or (pid is None and x["team"] and not x["assignee"])]
            if not cards:
                continue
            doing = sum(1 for col, _ in cards if col["key"] == "doing")
            print(f"── {name}: " + (f"{len(cards)} to take" if pid is None else f"{doing} in progress"))
            for col, x in cards:
                print(f"   {x['id'][:6]}  {col['label']:<11} {c.clip(x['title'], 55)}"
                      + (f"   [{x['project']}]" if x["project"] else ""))
        return
    if args.action == "proposals":
        by_session = {}
        for p in v["proposals"]:
            by_session.setdefault(p["session_id"], []).append(p)
        for sid, ps in by_session.items():
            print(f"{sid[:8]}  {c.clip(ps[0]['session_title'], 60)}")
            for i, p in enumerate(ps, 1):
                print(f"   {i}. {p['text']}")
        print("\nAccept one: qb board accept <session> <n> [--col todo]" if v["proposals"] else "No proposals")
        return
    for col in v["columns"]:
        if not col["cards"] and col["key"] in ("blocked",):
            continue
        print(f"── {col['label']} ({len(col['cards'])})")
        for it in col["cards"]:
            extra = []
            if it["project"]:
                extra.append(it["project"])
            if it["live"]:
                extra.append("● live")
            if it["team"]:
                extra.append("team · " + (it["assignee"]["name"] if it["assignee"] else "nobody yet"))
            if it["suggest"]:
                extra.append(f"→ {board.COLUMN_LABELS[it['suggest']['col']]}? ({it['suggest']['reason']})")
            print(f"   {it['id'][:6]}  {c.clip(it['title'], 60)}" + (f"   [{' · '.join(extra)}]" if extra else ""))
    if v["proposals"]:
        print(f"\n{len(v['proposals'])} proposals from your sessions: qb board proposals")


def cmd_private(args):
    from .tasks import State
    c = _cli()
    idx, state = c.load(args), State()
    for ref in args.sessions:
        s = c.get(idx, ref)
        state.set_private(s.session_id, not args.undo)
        print(f"{s.session_id[:8]}  {'shared again' if args.undo else 'private: never shared'}  {s.title}")
    from . import knowledge
    knowledge.auto_sync(_groups(idx, state), state, state.all_links())


def _confirm_prompt(prompt: str, whose: str, yes: bool) -> None:
    """A first message with text written by someone else is shown before Claude gets it:
    it could ask Claude to do things you would not."""
    print(f"The first message contains text written by {whose}:\n")
    print("\n".join("  │ " + line for line in prompt.splitlines()))
    if yes:
        return
    if not sys.stdin.isatty():
        sys.exit("\nNot started: read the message above, then run it again with --yes.")
    if input("\nStart Claude with this message? [y/N] ").strip().lower() not in ("y", "yes"):
        sys.exit("Not started.")


def cmd_continue(args):
    from . import actions, knowledge
    from .tasks import State
    c = _cli()
    idx, state = c.load(args), State()
    groups = _groups(idx, state)
    root = _root_of(args.project, groups)
    card = knowledge.find_card(root, args.session)
    ns = actions.NewSession(cwd=root, name=args.name or f"{card.get('title') or card['session_id'][:8]} – follow-up",
                            prompt=knowledge.handoff_prompt(card, args.extra))
    if args.dry_run:
        print(ns.prompt)
        print("\n" + ns.shell_command())
        return
    if (card.get("machine") or {}).get("id") != knowledge.machine()["id"]:
        where = (card.get("machine") or {}).get("name") or "another machine"
        _confirm_prompt(ns.prompt, f"{card.get('author') or 'someone'} on {where}", args.yes)
    state.add_link(ns.session_id, card["session_id"], "handoff")
    actions.start_session(ns, "interactive")


def cmd_team(args):
    from . import knowledge, projinit
    from .tasks import State
    c = _cli()
    if args.templates is not None:
        dirs = projinit.set_team_template_dirs(args.templates)
        print("Team templates:", ", ".join(dirs) or "(none)")
        return
    idx, state = c.load(args), State()
    root = _root_of(args.project, _groups(idx, state))
    rows = knowledge.team(root)
    if not rows:
        print("No shared session cards yet: qb share on (on every machine and for every person).")
        return
    print(f"{'AUTHOR':20} {'SESS':>4} {'OPEN':>5} {'STEPS':>5} {'COST':>9}  {'LAST':16}  MACHINES")
    for r in rows:
        print(f"{c.clip(r['author'], 20):20} {r['sessions']:>4} {r['in_progress']:>5} {r['open_steps']:>5} "
              f"{r['cost_usd']:>8.2f}$  {c.fmt_ts(r['last_ts']):16}  {', '.join(r['machines'])}")
    dirs = projinit.team_template_dirs()
    if dirs:
        print("\nTeam templates:", ", ".join(map(str, dirs)))


def cmd_machine(args):
    from . import knowledge
    m = knowledge.rename_machine(args.name) if args.name else knowledge.machine()
    print(f"{m['name']}  ({m['id']})")


# --- remote ------------------------------------------------------------------------------

def cmd_remote(args):
    from . import remote
    a = args.action
    if a == "key":
        k = remote.rotate_key() if args.new else remote.key()
        print(k)
        if args.new:
            print("New key: the old one no longer works and every device was signed out "
                  "(restarting qb serve is not needed).", file=sys.stderr)
    elif a == "devices":
        ds = remote.devices()
        if not ds:
            print("No devices signed in.")
        for x in ds:
            print(f"{x['id']}  {x['name'][:24]:24} {(x['agent'] or '')[:20]:20} {x['scope']:4}  signed in {x['created_at'][:10]}  "
                  f"last used {'now' if x['active'] else x['last_used'][:16].replace('T', ' ')}  "
                  f"(until {x['expires_at'][:10]} if unused)")
    elif a == "requests":
        from datetime import datetime
        rs = remote.requests()
        if not rs:
            print("No sign-in requests waiting.")
        for x in rs:
            until = datetime.fromisoformat(x["expires_at"]).astimezone().strftime("%H:%M:%S")
            print(f"{x['code']}  {x['name'][:30]:30} {x['agent'][:24]:24}  until {until}"
                  f"{'' if x['secure'] else '  (plain HTTP: read only)'}")
        if rs:
            print("Approve: qb remote approve CODE [--run]   ·   deny: qb remote deny CODE")
    elif a in ("approve", "deny"):
        if not args.value:
            sys.exit(f"Usage: qb remote {a} CODE" + (" [--run]" if a == "approve" else "") + "   (qb remote requests)")
        try:
            r = remote.decide(args.value, ("run" if args.run else "read") if a == "approve" else None)
        except (LookupError, ValueError) as e:
            sys.exit(str(e))
        print(f"{r['name']} ({r['agent']}): " + ("approved, " + ("read and run" if args.run else "read only")
                                                 if a == "approve" else "denied"))
    elif a == "scope":
        if not args.value or args.url not in ("read", "run"):
            sys.exit("Usage: qb remote scope DEVICE_ID read|run   (qb remote devices)")
        try:
            x = remote.set_scope(args.value, args.url)
        except (LookupError, ValueError) as e:
            sys.exit(str(e))
        print(f"{x['name']}: {'read and run' if x['scope'] == 'run' else 'read only'}")
    elif a == "revoke":
        if not args.all and not args.value:
            sys.exit("Usage: qb remote revoke ID|NAME   or   qb remote revoke --all")
        try:
            gone = remote.revoke(args.value, all=args.all)
        except (LookupError, ValueError) as e:
            sys.exit(str(e))
        print("Signed out:", ", ".join(f"{x['name']} ({x['id']})" for x in gone) or "nobody")
    elif a == "qr":
        try:
            link = remote.signin_link(args.value)
        except (LookupError, ValueError) as e:
            sys.exit(str(e))
        print(remote.qr_text(link["url"]))
        print(f"Scan it with the device, press Request access there, then approve it here: qb remote requests.")
        print(f"It is only the address ({link['url']}): it signs nobody in by itself.")
    elif a == "allow-host":
        print("Allowed host names:", ", ".join(remote.allow_host(args.value)))
    elif a == "deny-host":
        print("Allowed host names:", ", ".join(remote.disallow_host(args.value)) or "(none)")
    elif a == "add":
        if not (args.value and args.url and args.key):
            sys.exit("Usage: qb remote add NAME URL KEY")
        r = remote.add_remote(args.value, args.url, args.key)
        print(f"Added {r['name']} → {r['url']}")
    elif a == "rm":
        remote.remove_remote(args.value)
        print(f"Removed {args.value}")
    elif a == "status":
        rs = remote.remotes()
        if not rs:
            print("No remote servers: qb remote add NAME URL KEY")
        for r in rs:
            o = remote.overview(r)
            if not o["ok"]:
                print(f"{r['name']:12} {r['url']}  ✗ {o['error']}")
                continue
            print(f"{r['name']:12} {r['url']}  ✓ {o['machine'].get('name')}  "
                  f"open {len(o['live'])}, pending {len(o['pending'])}")
            for s in o["live"]:
                print(f"    ● {s['session_id'][:8]}  {_cli().clip(s.get('title') or '', 60)}")
    else:  # ls
        d = remote.load()
        print("Access to this machine:", "key set" if d.get("key") else "no key yet (qb remote key)")
        print(f"Signed-in devices: {len(remote.devices())} (qb remote devices)")
        print("Allowed host names:", ", ".join(d["hosts"]) or "(none)")
        print("Remote servers:")
        for r in d["remotes"]:
            print(f"  {r['name']:12} {r['url']}")


# --- reorganising ------------------------------------------------------------------------

def cmd_reorg(args):
    from . import reorg, tasks, trash
    from .tasks import State
    c = _cli()
    idx, state = c.load(args), State()
    groups = _groups(idx, state)
    statuses = {s.session_id: tasks.effective_status(s, state.get(s.session_id))[0] for s in idx.all()}
    sug = reorg.suggestions(idx.all(), groups, statuses, trash.live_session_ids(), state.assigned())
    if not sug:
        print("Nothing to tidy up.")
        return
    hint = {"trash": "qb rm {ids}", "close_or_handoff": "qb done {id}   or   qb handoff {id}",
            "assign": "qb assign {id} {target}", "archive": "qb archive add {ids}",
            "summarize": "qb summarize {ids}"}
    for x in sug:
        ids = " ".join(s["session_id"][:8] for s in x["sessions"])
        print(f"[{x['kind']}] {x['reason']}")
        for s in x["sessions"][:10]:
            print(f"    {s['session_id'][:8]}  {c.fmt_ts(s['last_ts'])}  {c.clip(s['title'], 60)}")
        if len(x["sessions"]) > 10:
            print(f"    … and {len(x['sessions']) - 10} more")
        print("    → " + hint[x["action"]].format(ids=ids, id=x["sessions"][0]["session_id"][:8],
                                                  target=x.get("target", "")))
        print()


def cmd_assign(args):
    from .tasks import State
    c = _cli()
    idx, state = c.load(args), State()
    s = c.get(idx, args.session)
    if args.project in ("-", "none", ""):
        state.assign(s.session_id, None)
        print(f"{s.session_id[:8]} back in the project of its folder")
        return
    root = str(Path(args.project).expanduser().resolve())
    if not Path(root).is_dir():
        sys.exit(f"The folder {root} does not exist")
    state.assign(s.session_id, root)
    print(f"{s.session_id[:8]} → {root}  (only in Quirebook: resuming still happens in {s.cwd})")


# --- registration --------------------------------------------------------------------------

def register(sub) -> None:
    sp = sub.add_parser("tree", help="session tree: forks, handoffs, sessions started by others, subagents")
    sp.add_argument("session", nargs="?", help="only the family of this session")
    sp.add_argument("--all", action="store_true", help="also sessions without relatives")
    sp.add_argument("-n", "--limit", type=int, default=30)
    sp.set_defaults(func=cmd_tree)

    sp = sub.add_parser("share", help="team sharing of session cards (no transcripts) in the project's .quirebook/")
    sp.add_argument("action", nargs="?", default="status", choices=["status", "on", "off", "sync", "set", "purge"])
    sp.add_argument("project", nargs="?", help="project folder or name (default: current folder)")
    sp.add_argument("--policy", choices=["off", "review", "auto"],
                    help="project rule: review = only what you publish (default), auto = every session")
    sp.add_argument("--costs", choices=["on", "off"], help="show cost and tokens on the cards (set)")
    sp.add_argument("--transcripts", choices=["on", "off"], help="allow sharing whole conversations (set)")
    sp.add_argument("--mine", choices=["follow", "off", "review", "auto"],
                    help="your own limit for this project (stricter than the rule, never looser)")
    sp.add_argument("--wip", type=int, metavar="N",
                    help="team board: cards in progress per person in the project (0 = no limit)")
    sp.add_argument("--storage", choices=["branch", "folder"],
                    help="where cards live: git branch 'quirebook' (synced by Quirebook) or .quirebook/ in the code")
    sp.add_argument("--sync", choices=["auto", "manual"], help="your setting: fetch/push the branch by itself or only on `qb share sync`")
    sp.add_argument("--local", action="store_true", help="sync: no network, only this machine's cards")
    sp.add_argument("--yes", action="store_true", help="sync: confirm sending the cards to the project's remote; purge: do not ask")
    sp.add_argument("--stop-sending", action="store_true",
                    help="set: withdraw your OK to push this project's cards (asked again next time)")
    sp.add_argument("-n", "--limit", type=int, default=30)
    sp.set_defaults(func=cmd_share)

    sp = sub.add_parser("publish", help="share these sessions' cards with the team (review policy)")
    sp.add_argument("sessions", nargs="+")
    sp.add_argument("--preview", action="store_true", help="only show the card that would be shared")
    sp.add_argument("--undo", action="store_true", help="stop sharing them (the card is removed)")
    sp.set_defaults(func=cmd_publish)

    sp = sub.add_parser("board", help="the board: cards in columns, fed by your sessions")
    sp.add_argument("action", nargs="?", default="ls",
                    choices=["ls", "proposals", "accept", "add", "mv", "move", "rm", "start",
                             "claim", "unclaim", "share"])
    sp.add_argument("args", nargs="*", help="add TITLE… | mv CARD COLUMN | rm CARD | accept SESSION N | start CARD "
                                            "| claim CARD | unclaim CARD | share CARD [--undo]")
    sp.add_argument("-p", "--project", help="project of a new card (ls: only this project)")
    sp.add_argument("--team", action=argparse.BooleanOptionalAction, default=None,
                    help="add: on the team board of its project (default: the project's rule)")
    sp.add_argument("--people", action="store_true", help="ls: one lane per person")
    sp.add_argument("--undo", action="store_true", help="share: take the card off the team board")
    sp.add_argument("--force", action="store_true",
                    help="go over the WIP limit / take or start a card someone else has")
    sp.add_argument("-c", "--col", choices=["backlog", "todo", "doing", "blocked", "done"])
    sp.add_argument("--dry-run", action="store_true", help="start: only print the command")
    sp.add_argument("-y", "--yes", action="store_true",
                    help="start: do not ask before a first message with a teammate's text")
    sp.set_defaults(func=cmd_board)

    sp = sub.add_parser("private", help="never share these sessions (--undo to share them again)")
    sp.add_argument("sessions", nargs="+")
    sp.add_argument("--undo", action="store_true")
    sp.set_defaults(func=cmd_private)

    sp = sub.add_parser("continue", help="continue here a shared session from another machine")
    sp.add_argument("session", help="id (or prefix) of the shared card")
    sp.add_argument("project", nargs="?")
    sp.add_argument("-n", "--name")
    sp.add_argument("-x", "--extra", help="additional instructions")
    sp.add_argument("--dry-run", action="store_true", help="only print the first message and the command")
    sp.add_argument("-y", "--yes", action="store_true",
                    help="do not ask: the first message (written on another machine) is still printed")
    sp.set_defaults(func=cmd_continue)

    sp = sub.add_parser("team", help="who works on the project (from the shared cards), team templates")
    sp.add_argument("project", nargs="?")
    sp.add_argument("--templates", nargs="*", metavar="DIR",
                    help="set the folders of shared project templates (none: remove them)")
    sp.set_defaults(func=cmd_team)

    sp = sub.add_parser("machine", help="this machine's name and id (give a name to rename it)")
    sp.add_argument("name", nargs="?")
    sp.set_defaults(func=cmd_machine)

    sp = sub.add_parser("remote", help="remote access: key, allowed hosts, other servers")
    sp.add_argument("action", nargs="?", default="ls",
                    choices=["ls", "key", "qr", "allow-host", "deny-host", "add", "rm", "status", "devices", "revoke",
                             "requests", "approve", "deny", "scope"])
    sp.add_argument("value", nargs="?", help="host name (also for qr), server name for add/rm, device id or name for "
                                             "revoke, device id for scope, request code for approve/deny")
    sp.add_argument("url", nargs="?")
    sp.add_argument("key", nargs="?")
    sp.add_argument("--new", action="store_true", help="with key: create a new key (signs every device out)")
    sp.add_argument("--all", action="store_true", help="with revoke: sign every device out")
    sp.add_argument("--run", action="store_true", help="with approve: let the device run too (terminal, starting Claude)")
    sp.set_defaults(func=cmd_remote)

    sp = sub.add_parser("reorg", help="suggestions to tidy up sessions and projects")
    sp.set_defaults(func=cmd_reorg)

    sp = sub.add_parser("assign", help="put a session in another project ('-' to undo)")
    sp.add_argument("session")
    sp.add_argument("project")
    sp.set_defaults(func=cmd_assign)
