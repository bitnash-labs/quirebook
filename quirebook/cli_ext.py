"""Commands for the session tree, sharing, machines, remote access, team and reorganising."""
from __future__ import annotations

import sys
from pathlib import Path


def _cli():
    from . import cli
    return cli


def _groups(idx, state):
    from . import projects
    registered = [p["root"] for p in state.registered_projects()]
    return projects.group(idx.all(), registered, state.assigned())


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

def cmd_share(args):
    from . import knowledge
    from .tasks import State
    c = _cli()
    idx, state = c.load(args), State()
    groups = _groups(idx, state)
    root = _root_of(args.project, groups)
    if args.action in ("on", "off"):
        knowledge.set_shared(root, args.action == "on")
        print(f"Sharing {'ON' if args.action == 'on' else 'OFF'} for {root}")
        if args.action == "off":
            print("The cards already in .quirebook/sessions stay: delete them by hand if you want.")
            return
    if args.action in ("on", "sync"):
        if not knowledge.is_shared(root):
            sys.exit(f"Sharing is off for {root}: qb share on {root}")
        res = knowledge.sync_project(root, groups.get(root, []), state, state.all_links())
        print(f"Cards written: {len(res['written'])}, removed (private): {len(res['removed'])}")
        print(f"Next: git -C {root} add .quirebook && git -C {root} commit -m 'Quirebook: session cards'")
        return
    # status
    me = knowledge.machine()
    print(f"Project:  {root}")
    print(f"Sharing:  {'on' if knowledge.is_shared(root) else 'off'}   "
          f"(this machine: {me['name']}, {me['id'][:8]})")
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
            print("New key: the old one no longer works (restart qb serve is not needed).", file=sys.stderr)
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

    sp = sub.add_parser("share", help="share session cards (no transcripts) in the project's .quirebook/")
    sp.add_argument("action", nargs="?", default="status", choices=["status", "on", "off", "sync"])
    sp.add_argument("project", nargs="?", help="project folder or name (default: current folder)")
    sp.add_argument("-n", "--limit", type=int, default=30)
    sp.set_defaults(func=cmd_share)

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
                    choices=["ls", "key", "allow-host", "deny-host", "add", "rm", "status"])
    sp.add_argument("value", nargs="?", help="host name, or server name for add/rm")
    sp.add_argument("url", nargs="?")
    sp.add_argument("key", nargs="?")
    sp.add_argument("--new", action="store_true", help="with key: create a new key")
    sp.set_defaults(func=cmd_remote)

    sp = sub.add_parser("reorg", help="suggestions to tidy up sessions and projects")
    sp.set_defaults(func=cmd_reorg)

    sp = sub.add_parser("assign", help="put a session in another project ('-' to undo)")
    sp.add_argument("session")
    sp.add_argument("project")
    sp.set_defaults(func=cmd_assign)
