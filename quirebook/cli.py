"""Command line: Quirebook <command>. Run `qb -h` for the list."""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from . import actions
from .index import Index, search
from .parser import SessionSummary, timeline


# --- formatting ----------------------------------------------------------------

def project_name(s: SessionSummary) -> str:
    return Path(s.cwd).name if s.cwd else s.project


def fmt_ts(ts: str | None) -> str:
    if not ts:
        return "-"
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone() \
            .strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return ts[:16]


def fmt_size(n: int) -> str:
    for unit in ("B", "K", "M", "G"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.0f}T"


def fmt_tokens(n: int) -> str:
    return f"{n/1_000_000:.1f}M" if n >= 1_000_000 else f"{n/1000:.0f}k" if n >= 1000 else str(n)


def clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


STATUS_ICON = {"completed": "✓", "in_progress": "…", "blocked": "✗", "abandoned": "~",
               "exploratory": "?"}


def status_mark(s: SessionSummary) -> str:
    if not s.ai_summary:
        return " "
    return STATUS_ICON.get(s.ai_summary.get("status"), " ") + ("*" if s.ai_summary.get("stale") else "")


def _expiry_text(s: SessionSummary) -> str | None:
    from . import retention
    days = retention.info()["days"]
    exp = retention.expiry(s.path, days)
    if not exp:
        return None
    left = retention.days_left(exp)
    warn = "  ⚠ archive it or renew it" if left < 7 and not s.archive_state else ""
    return f"{fmt_ts(exp)[:10]} (in {max(0, int(left))} days, cleanupPeriodDays={days}){warn}"


def cmd_retention(args):
    from . import retention
    if args.action == "set":
        r = retention.set_days(args.days)
        print(f"cleanupPeriodDays = {r['days']} in {r['settings_path']} (backup copy: settings.json.bak-quirebook)")
        return
    r = retention.info()
    if r["error"]:
        print(f"⚠ {r['error']}")
    src = "set by you" if r["explicit"] else "default value"
    print(f"Claude Code keeps transcripts for {r['days']} days ({src}).")
    print(f"Last cleanup: {fmt_ts(r['last_cleanup'])}   ·   settings: {r['settings_path']}")
    sessions = [s for s in load(args).all() if retention.expiry(s.path, r["days"])]
    sessions.sort(key=lambda s: retention.expiry(s.path, r["days"]))
    print("\nUpcoming expiries:")
    for s in sessions[:8]:
        exp = retention.expiry(s.path, r["days"])
        print(f"  {fmt_ts(exp)[:10]}  in {max(0, int(retention.days_left(exp))):>4} days  "
              f"{s.session_id[:8]}  {clip(s.title, 55)}{'  🗄' if s.archive_state else ''}")


def archive_mark(s: SessionSummary) -> str:
    return {"archive_only": "  🗄 archive only", "synced": "  🗄",
            "stale": "  🗄*"}.get(s.archive_state or "", "")


def load(args) -> Index:
    idx = Index()
    def progress(f: Path):
        if sys.stderr.isatty():
            print(f"\r\033[Kindexing {f.parent.name}/{f.name[:8]} ({fmt_size(f.stat().st_size)})",
                  end="", file=sys.stderr, flush=True)
    idx.refresh(progress)
    if sys.stderr.isatty():
        print("\r\033[K", end="", file=sys.stderr)
    from . import archive, trash
    res = archive.auto_run(idx.all(), trash.live_session_ids())
    if res["archived"] or res["synced"]:
        print(f"Auto-archive: {len(res['archived'])} new, {len(res['synced'])} updated",
              file=sys.stderr)
    if getattr(args, "func", None) is not cmd_doctor:
        from .parser import format_health
        h = format_health(idx.all())
        if not h["ok"]:
            print("Warning: Claude Code's session format seems to have changed: some information may be "
                  "missing (qb doctor)", file=sys.stderr)
    return idx


def get(idx: Index, ref: str) -> SessionSummary:
    try:
        return idx.find(ref)
    except LookupError as e:
        sys.exit(str(e))


# --- commands ------------------------------------------------------------------

def cmd_scan(args):
    idx = Index()
    stats = idx.refresh(lambda f: print(f"  {f.parent.name}/{f.name}"))
    print(f"New {stats['new']}, updated {stats['updated']}, "
          f"removed {stats['removed']}, unchanged {stats['unchanged']}")


def cmd_ls(args):
    sessions = load(args).all()
    if args.project:
        sessions = [s for s in sessions if args.project.lower() in project_name(s).lower()
                    or args.project.lower() in s.project.lower()]
    if args.tag:
        sessions = [s for s in sessions if (s.tag or "") == args.tag]
    if args.search:
        sessions = search(sessions, args.search)
    if args.status:
        sessions = [s for s in sessions if s.ai_summary and s.ai_summary.get("status") == args.status]
    if not args.all:
        sessions = [s for s in sessions if s.n_prompts > 0]
    sessions = sessions[: args.limit]
    if not sessions:
        print("No sessions.")
        return
    print(f"{'ID':8}  {'LAST':16}  {'PROJECT':18}  {'PROMPT':>6}  {'COST':>7}  "
          f"{'CONTEXT':>8}  ST  TITLE")
    for s in sessions:
        tag = f" [{s.tag}]" if s.tag else ""
        print(f"{s.session_id[:8]}  {fmt_ts(s.last_ts):16}  {clip(project_name(s), 18):18}  "
              f"{s.n_prompts:>6}  {s.cost_usd:>6.2f}$  {fmt_tokens(s.context_tokens):>8}  "
              f"{status_mark(s):2}  {clip(s.title, 60)}{tag}{archive_mark(s)}")


def cmd_show(args):
    idx = load(args)
    s = get(idx, args.session)
    if args.timeline:
        for ev in timeline(Path(s.path), include_tools=args.tools):
            when = fmt_ts(ev["ts"])
            k = ev["kind"]
            if k == "prompt":
                print(f"\n\033[1m▶ {when}  YOU\033[0m\n{ev['text']}")
            elif k == "answer":
                print(f"\n◀ {when}  CLAUDE\n{ev['text'] if args.full else clip(ev['text'], 800)}")
            elif k == "tool":
                print(f"   · {ev['name']}: {ev['text']}")
            elif k == "compact":
                print(f"\n── context compacted {when} ──")
            else:
                print(f"\n── {k}: {ev['text']} ──")
        return
    print(f"\033[1m{s.title}\033[0m")
    rows = [
        ("ID", s.session_id),
        ("Folder", s.cwd or s.project),
        ("Branch", s.git_branch),
        ("Period", f"{fmt_ts(s.first_ts)} → {fmt_ts(s.last_ts)}"),
        ("AI title", s.ai_title),
        ("Custom title", s.custom_title),
        ("Tag", s.tag),
        ("Prompts / replies", f"{s.n_prompts} / {s.n_assistant}"),
        ("Compactions", s.n_compactions or None),
        ("Current context", f"{fmt_tokens(s.context_tokens)} tokens"),
        ("Tokens", f"in {fmt_tokens(s.tokens_in)}, out {fmt_tokens(s.tokens_out)}, "
                  f"cache r {fmt_tokens(s.tokens_cache_read)} / w {fmt_tokens(s.tokens_cache_write)}"),
        ("Cost", f"{s.cost_usd:.2f}$  (+{s.lines_added} / -{s.lines_removed} lines)"),
        ("Models", ", ".join(f"{m} ×{n}" for m, n in s.models.items())),
        ("Tools", ", ".join(f"{t} ×{n}" for t, n in list(s.tools.items())[:10])),
        ("File", f"{fmt_size(s.size)}  {s.path}"),
        ("Expiry", _expiry_text(s)),
        ("Archive", {"archive_only": "ARCHIVE ONLY: the original has been deleted "
                                       f"(qb archive restore {s.session_id[:8]})",
                      "synced": "copy up to date",
                      "stale": "copy out of date (qb archive sync)"}.get(s.archive_state or "")),
        ("Resume", actions.resume_command(s)),
    ]
    for k, v in rows:
        if v:
            print(f"  {k:18} {v}")
    print_summary(s)
    from .tasks import State
    links = State().links_of(s.session_id)
    known = {x.session_id: x for x in idx.all()}
    for label, key in (("Continues from", "parents"), ("Continued in", "children")):
        for l in links[key]:
            other = known.get(l["id"])
            name = other.title if other else "(not yet created or deleted)"
            print(f"  {label:18} {l['id'][:8]}  {clip(name, 60)}  [{l['kind']}]")
    if s.files_edited:
        print(f"\n  Edited files ({len(s.files_edited)}):")
        for f in s.files_edited[:15]:
            print(f"    {f}")
    if s.prompts:
        print(f"\n  Prompts ({s.n_prompts}):")
        for p in s.prompts[: args.prompts]:
            print(f"    • {clip(p, 150)}")
    if s.last_assistant_text:
        print(f"\n  Last reply:\n    {clip(s.last_assistant_text, 400)}")


def print_summary(s: SessionSummary):
    sm = s.ai_summary
    if not sm:
        print(f"\n  No summary: qb summarize {s.session_id[:8]}")
        return
    stale = "  ⚠ out of date: there are new prompts" if sm.get("stale") else ""
    print(f"\n  \033[1mSummary\033[0m  [{sm.get('status')}]  "
          f"{fmt_ts(sm.get('created_at'))}, {sm.get('model')}{stale}")
    print(f"    Suggested title: {sm.get('title')}")
    print(f"    Goal: {sm.get('goal')}")
    print(f"    {sm.get('summary')}")
    print(f"    Outcome: {sm.get('outcome')}")
    for label, key in (("Next steps", "next_steps"), ("Open questions", "open_questions")):
        if sm.get(key):
            print(f"    {label}:")
            for x in sm[key]:
                print(f"      - {x}")
    if sm.get("topics"):
        print(f"    Topics: {', '.join(sm['topics'])}")


def cmd_summarize(args):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from . import summarizer
    args.model = args.model or summarizer.DEFAULT_MODEL
    idx = load(args)
    if args.sessions:
        targets = [get(idx, r) for r in args.sessions]
    elif args.all or args.stale:
        targets = [s for s in idx.all() if s.n_prompts >= args.min_prompts]
        if args.stale:
            targets = [s for s in targets if not s.ai_summary or s.ai_summary.get("stale")]
        elif not args.force:
            targets = [s for s in targets if not s.ai_summary or s.ai_summary.get("stale")]
        targets = targets[: args.limit]
    else:
        sys.exit("Specify one or more sessions, or --all / --stale")
    if not targets:
        print("Nothing to summarise: all summaries are up to date.")
        return
    if args.dry_run:
        from .parser import timeline
        for s in targets:
            prev = idx.get_summary(s.session_id)
            evs = timeline(Path(s.path))
            inc = prev and not args.force and prev["events_count"] < len(evs)
            text = summarizer.build_transcript(evs[prev["events_count"]:] if inc else evs)
            print(f"{s.session_id[:8]}  {'incremental' if inc else 'full':12}  "
                  f"{len(text):>7} characters  {clip(s.title, 50)}")
            if args.transcript:
                print(text)
        return

    def job(s):
        prev = None if args.force else idx.get_summary(s.session_id)
        return s, summarizer.summarize(s, prev, model=args.model, force=args.force)

    total, done = 0.0, 0
    print(f"Summarising {len(targets)} sessions with {args.model}…", file=sys.stderr)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(job, s) for s in targets]
        for fut in as_completed(futures):
            try:
                s, res = fut.result()
            except Exception as e:              # a failed session does not stop the others
                print(f"  ✗ {e}", file=sys.stderr)
                continue
            idx.save_summary(s.session_id, res)
            total += res.cost_usd
            done += 1
            mode = "upd." if res.incremental else "new"
            print(f"  ✓ {s.session_id[:8]}  [{res.data['status']}]  {res.data['title']}  "
                  f"({mode}, {res.cost_usd:.3f}$)")
            if args.apply_title and (args.force_title or not s.custom_title):
                actions.set_title(s, res.data["title"])
                idx.reindex(s)
    print(f"{done}/{len(targets)} summaries, cost {total:.3f}$", file=sys.stderr)
    if len(targets) == 1 and done == 1:
        print_summary(idx.find(targets[0].session_id))


# --- pending tasks ---------------------------------------------------------------

def ago(ts: str | None) -> str:
    if not ts:
        return "-"
    try:
        d = datetime.now().astimezone() - datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return ts[:10]
    if d.days >= 1:
        return f"{d.days} d ago"
    h = d.seconds // 3600
    return f"{h} h ago" if h else f"{max(1, d.seconds // 60)} min ago"


def cmd_todo(args):
    from . import tasks
    idx, state = load(args), tasks.State()
    sessions = idx.all()
    statuses = tasks.OPEN_STATUSES + (("abandoned",) if args.abandoned else ())
    views = tasks.pending(sessions, state, statuses)
    if args.project:
        views = [v for v in views if args.project.lower() in (v["cwd"] or v["project"]).lower()]
    if not views:
        print("Nothing pending. 🎉")
    for v in views:
        icon = "✗" if v["status"] == "blocked" else "~" if v["status"] == "abandoned" else "…"
        manual = " (manual)" if v["status_source"] == "manual" else ""
        stale = "  ⚠ old summary" if v["stale"] else ""
        proj = Path(v["cwd"]).name if v["cwd"] else v["project"]
        print(f"\n\033[1m{icon} {clip(v['title'], 70)}\033[0m   {proj} · {ago(v['last_ts'])} · "
              f"{v['session_id'][:8]} · {v['status']}{manual}{stale}")
        if v["goal"]:
            print(f"    {clip(v['goal'], 110)}")
        if v["note"]:
            print(f"    📝 {v['note']}")
        for it in v["items"]:
            if it["done"] and not args.all_items:
                continue
            box = "[x]" if it["done"] else "[ ]" if it["kind"] == "step" else " ? "
            print(f"    {box} {it['id']:>3}. {clip(it['text'], 100)}")
    missing = tasks.needs_summary(sessions)
    if missing:
        print(f"\n{len(missing)} sessions without an up-to-date summary do not appear here: "
              f"qb summarize --all")
    if views:
        print("\nTick off a step: qb done <id> 1 q2   ·   close the session: qb done <id>")


def _items_by_id(s, state, ids):
    from . import tasks
    its = {i["id"]: i for i in tasks.items(s, state.done_keys(s.session_id))}
    bad = [i for i in ids if i not in its]
    if bad:
        raise LookupError(f"Steps not found: {', '.join(bad)}. Available: {', '.join(its) or 'none'}")
    return [its[i] for i in ids]


def cmd_done(args):
    from . import tasks
    idx, state = load(args), tasks.State()
    s = get(idx, args.session)
    if not args.items:
        state.set_status(s.session_id, "completed")
        print(f"{s.session_id[:8]} marked as completed")
        return
    for it in _items_by_id(s, state, args.items):
        state.set_done(s.session_id, it["key"], it["text"], True)
        print(f"[x] {it['id']}. {clip(it['text'], 90)}")


def cmd_undo(args):
    from . import tasks
    idx, state = load(args), tasks.State()
    s = get(idx, args.session)
    if not args.items:
        state.set_status(s.session_id, None)
        print(f"{s.session_id[:8]}: manual status removed, the summary decides")
        return
    for it in _items_by_id(s, state, args.items):
        state.set_done(s.session_id, it["key"], it["text"], False)
        print(f"[ ] {it['id']}. {clip(it['text'], 90)}")


def cmd_status(args):
    from . import tasks
    idx, state = load(args), tasks.State()
    s = get(idx, args.session)
    state.set_status(s.session_id, None if args.status == "auto" else args.status)
    status, source = tasks.effective_status(s, state.get(s.session_id))
    print(f"{s.session_id[:8]}: {status or '-'} ({source})")


def cmd_doctor(args):
    from .parser import format_health
    idx = load(args)
    h = format_health(idx.all())
    print(f"Sessions of the last {h['days']} days: {h['sessions']}, records read: {h['records']}, "
          f"unreadable: {h['broken']}")
    print(f"Claude Code version: {h['newest_version'] or '-'} (newest tested with Quirebook: {h['tested_version']})")
    if h["unknown_types"]:
        print("New kinds of records (ignored, usually harmless): "
              + ", ".join(f"{k} ×{n}" for k, n in h["unknown_types"].items()))
    if h["ok"]:
        print("✓ Sessions are read as expected.")
        return
    for p in h["problems"]:
        print("✗ " + p)
    print("Claude Code's format seems to have changed: titles, prompts, costs or summaries may be "
          "incomplete. Update Quirebook, or report it with the output of this command.")
    sys.exit(1)


def cmd_note(args):
    from . import tasks
    idx, state = load(args), tasks.State()
    s = get(idx, args.session)
    state.set_note(s.session_id, " ".join(args.text))
    print(f"{s.session_id[:8]}: note {'saved' if ' '.join(args.text).strip() else 'removed'}")


# --- deletion ----------------------------------------------------------------------

def confirm(question: str, yes: bool, word: str | None = None) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        sys.exit("Confirmation required: rerun with -y (no interactive terminal).")
    if word:
        return input(f"{question} Type '{word}' to confirm: ").strip() == word
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def cmd_rm(args):
    from . import tasks, trash
    idx, state = load(args), tasks.State()
    live = trash.live_session_ids()
    if args.sessions:
        targets = [get(idx, r) for r in args.sessions]
        bulk = False
    elif args.empty or args.older_than is not None:
        targets = idx.all()
        if args.empty:
            targets = [s for s in targets if s.n_prompts == 0]
        if args.older_than is not None:
            limit = datetime.now().astimezone().timestamp() - args.older_than * 86400
            targets = [s for s in targets if s.last_ts and datetime.fromisoformat(
                s.last_ts.replace("Z", "+00:00")).timestamp() < limit]
        if args.project:
            targets = [s for s in targets if args.project.lower() in project_name(s).lower()]
        bulk = True
    else:
        sys.exit("Specify the sessions, or --empty / --older-than DAYS")

    ok, skipped = [], []
    for s in targets:
        info = trash.check(s, tasks.task_view(s, state), live)
        if info["blocked"] or (bulk and info["warnings"] and not args.include_warned):
            skipped.append((s, info))
        else:
            ok.append((s, info))

    for s, info in skipped:
        why = info["blocked"] or info["warnings"]
        print(f"  skipping {s.session_id[:8]}  {clip(s.title, 50)}  — {why[0]}")
    if not ok:
        print("Nothing to delete." + (" Use --include-warned to include those with warnings."
                                         if bulk and skipped else ""))
        return
    print(f"\nTo be moved to the trash ({len(ok)}):")
    for s, info in ok:
        print(f"  {s.session_id[:8]}  {fmt_ts(s.last_ts)}  {clip(project_name(s), 16):16}  "
              f"{s.n_prompts:>4} prompts  {fmt_size(info['size']):>6}  {clip(s.title, 50)}")
        for w in info["warnings"]:
            print(f"      ⚠ {w}")
        if args.verbose:
            for p in info["paths"]:
                print(f"      · {p['path']}  ({fmt_size(p['size'])})")
    total = sum(i["size"] for _, i in ok)
    print(f"\nTotal {fmt_size(total)}. They can be recovered with 'qb trash restore <id>'.")
    if not confirm("Proceed?", args.yes):
        print("Cancelled.")
        return
    for s, _ in ok:
        try:
            trash.move_to_trash(s, idx, state, tasks.task_view(s, state))
            print(f"  🗑  {s.session_id[:8]}  {clip(s.title, 60)}")
        except (PermissionError, FileExistsError, OSError) as e:
            print(f"  ✗ {s.session_id[:8]}: {e}", file=sys.stderr)


def cmd_trash(args):
    from . import tasks, trash
    if args.action == "ls":
        items = trash.list_trash()
        if not items:
            print(f"The trash is empty ({trash.trash_dir()})")
            return
        print(f"{'ID':8}  {'DELETED':16}  {'PROJECT':16}  {'SIZE':>6}  TITLE")
        for m in items:
            proj = Path(m["cwd"]).name if m.get("cwd") else m["project"]
            print(f"{m['session_id'][:8]}  {fmt_ts(m['deleted_at']):16}  {clip(proj, 16):16}  "
                  f"{fmt_size(m['size']):>6}  {clip(m['title'], 60)}")
        print(f"\nTotal {fmt_size(sum(m['size'] for m in items))} in {trash.trash_dir()}")
    elif args.action == "restore":
        m = trash.restore(args.session, Index(), tasks.State())
        print(f"Restored {m['session_id'][:8]}  {m['title']}")
    elif args.action == "purge":
        items = [m for m in trash.list_trash()
                 if (not args.session or m["session_id"].startswith(args.session))]
        if args.older_than is not None:
            limit = datetime.now().astimezone().timestamp() - args.older_than * 86400
            items = [m for m in items if datetime.fromisoformat(m["deleted_at"]).timestamp() < limit]
        if not items:
            print("Nothing to delete.")
            return
        for m in items:
            print(f"  {m['session_id'][:8]}  {fmt_size(m['size']):>6}  {clip(m['title'], 60)}")
        if not confirm(f"Permanently delete {len(items)} sessions? They cannot be recovered.",
                       args.yes, word="delete"):
            print("Cancelled.")
            return
        for m in items:
            trash.purge(m["session_id"])
        print(f"Deleted {len(items)} sessions.")


# --- context handoff ------------------------------------------------------------------

def ensure_summary(idx, s: SessionSummary, refresh: bool, model: str | None = None) -> SessionSummary:
    """Generate or update the summary if it is missing or old (refresh=False: only if missing)."""
    from . import summarizer
    if s.ai_summary and not (refresh and s.ai_summary.get("stale")):
        return s
    what = "Updating" if s.ai_summary else "Generating"
    print(f"{what} the summary of {s.session_id[:8]}…", file=sys.stderr)
    res = summarizer.summarize(s, idx.get_summary(s.session_id),
                               model=model or summarizer.DEFAULT_MODEL)
    idx.save_summary(s.session_id, res)
    return idx.find(s.session_id)


def cmd_handoff(args):
    from . import handoff, tasks
    idx, state = load(args), tasks.State()
    parent = ensure_summary(idx, get(idx, args.session), refresh=not args.no_refresh)
    ns = handoff.prepare(parent, state, name=args.name, cwd=args.cwd, extra=args.message,
                         model=args.model)
    mode = "bg" if args.bg else "print" if args.print else "interactive"
    if args.show:
        print(f"Title: {ns.name}\nFolder: {ns.cwd}\n\n{ns.prompt}")
        return
    if args.dry_run:
        print(ns.shell_command(mode))
        return
    state.add_link(ns.session_id, parent.session_id, "handoff")
    if args.close_parent:
        state.set_status(parent.session_id, "completed")
    print(f"New session {ns.session_id[:8]} «{ns.name}» ← {parent.session_id[:8]}",
          file=sys.stderr)
    res = actions.start_session(ns, mode)          # interactive: does not return
    if res is not None:
        sys.stdout.write(res.stdout)
        sys.stderr.write(res.stderr)
        sys.exit(res.returncode)


# --- projects -----------------------------------------------------------------------

def _project_data(args):
    from . import projects, tasks, trash
    idx, state = load(args), tasks.State()
    sessions = idx.all()
    live = trash.live_session_ids()
    views = {s.session_id: tasks.task_view(s, state) for s in sessions}
    pending_ids = {k for k, v in views.items() if v["status"] in tasks.OPEN_STATUSES}
    return projects.grouped(sessions, state), live, views, pending_ids


def cmd_handoff_estimate(args):
    from . import handoff_bench, tasks
    idx = load(args)
    if not 20 <= args.at <= 2000:
        sys.exit("--at is in thousands of tokens, between 20 and 2000")
    print(f"Reading the sessions whose context passed {args.at}k tokens…", file=sys.stderr)
    r = handoff_bench.report(idx.all(), tasks.State(), args.at * 1000)
    if not r["sessions"]:
        print(f"No session passed {args.at}k tokens of context: nothing to estimate (try a lower --at).")
        return
    print(f"If you had handed off whenever the context passed {args.at}k tokens (a new session here starts "
          f"from ~{r['new_session_base'] // 1000}k: system prompt, tools, CLAUDE.md):\n")
    print(f"{'SESSION':10} {'HANDOFFS':>8} {'ANSWERS':>7} {'PAID':>9} {'WITH HANDOFF':>13} {'SAVED':>9} {'REREAD':>7}  TITLE")
    for x in r["sessions"][: args.limit]:
        print(f"{x['session_id'][:8]:10} {x['handoffs']:>8} {x['answers_after']:>7} {x['actual_usd']:>8.2f}$ "
              f"{x['with_handoff_usd']:>12.2f}$ {x['saving_usd']:>8.2f}$ {fmt_tokens(x['rereading_breakeven']):>7}  "
              f"{clip(x['title'], 36)}")
    with_ = round(sum(x["with_handoff_usd"] for x in r["sessions"]), 2)
    print(f"\nTotal on these answers: paid {r['actual_usd']:.2f}$, with handoffs ~{with_:.2f}$ "
          f"(summaries included): ~{r['saving_usd']:.2f}$ less ({r['saving_pct']:.0f}%)"
          + (f"; {r['losing']} session(s) would have cost more" if r["losing"] else "") + ".")
    print("\nAn estimate, not a measurement: the same answers (subagents excluded) priced again with a lighter")
    print("context. It cannot tell whether the work would have gone as well: the new session knows only the")
    print("summary and may read files again. REREAD: how many tokens each new session could read again")
    print("(and then carry along) before the saving is gone.")
    if r["measured"]:
        print(f"\nHandoffs you really made with Quirebook: {len(r['measured'])}")
        for m in r["measured"][: args.limit]:
            first = f"{m['child_first_context'] // 1000}k" if m["child_first_context"] else "–"
            print(f"  {m['parent'][:8]} ({(m['parent_context'] or 0) // 1000}k) → {m['child'][:8]} started at {first}, "
                  f"cost {m['child_cost_usd']:.2f}$  {clip(m['title'], 40)}")


def cmd_costs(args):
    if args.handoff:
        return cmd_handoff_estimate(args)
    from . import costs
    from .index import Index
    groups, live, views, _ = _project_data(args)
    sessions = Index().all()
    o = costs.overview(sessions, groups)
    cr = f"{o['cache_ratio'] * 100:.0f}%" if o["cache_ratio"] is not None else "–"
    print(f"Total {o['total_usd']:.2f}$ across {o['sessions']} sessions · last 7 days {o['last_7_usd']:.2f}$ · "
          f"last 30 days {o['last_30_usd']:.2f}$ · input from cache {cr}")
    print("(costs recorded by Claude Code, attributed to the day of each session's last activity)\n")
    print(f"{'PROJECT':22} {'SESS':>4} {'COST':>9}  {'FIXED/REQUEST':>15}")
    for p in o["projects"][: args.limit]:
        print(f"{clip(p['name'], 22):22} {p['sessions']:>4} {p['cost_usd']:>8.2f}$  {'~' + fmt_tokens(p['fixed']['tokens']):>15}")
    print("\nMONTHS: " + "   ".join(f"{m} {v:.2f}$" for m, v in o["by_month"].items()))
    tips = costs.advice(sessions, groups, {k: v["status"] for k, v in views.items()})
    print(f"\nTIPS ({len(tips)})")
    for t in tips[: args.limit]:
        ref = t.get("session_id", "")[:8] or Path(t.get("root", "")).name   # the folder: what qb project accepts
        print(f"  • {t['title']}  [{ref}]\n    {t['detail']}")
    if not tips:
        print("  Nothing to report.")


def find_project(groups: dict, ref: str) -> str:
    from .identity import display_name
    ref_l = ref.lower().rstrip("/")
    for pick in (lambda r: r.lower() == ref_l or str(Path(ref).expanduser().resolve()) == r,
                 lambda r: Path(r).name.lower() == ref_l or (display_name(r) or "").lower() == ref_l,
                 lambda r: ref_l in r.lower() or ref_l in (display_name(r) or "").lower()):
        hits = [r for r in groups if pick(r)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise LookupError(f"'{ref}' is ambiguous: {', '.join(Path(h).name for h in hits[:5])}")
    raise LookupError(f"No project for '{ref}'")


def cmd_projects(args):
    from . import projects
    groups, live, views, pending_ids = _project_data(args)
    from .tasks import State
    registered = {p["root"] for p in State().registered_projects()}
    rows = [projects.summary_row(r, ss, live, pending_ids) for r, ss in groups.items()]
    if not args.all:     # hide only projects left with memory alone
        rows = [r for r in rows if r["sessions"] or r["root"] in registered]
    rows.sort(key=lambda r: r["last_ts"] or "", reverse=True)
    print(f"{'PROJECT':20} {'SESS':>4} {'OPEN':>6} {'PENDING':>7} {'COST':>9}  {'LAST':16}  FOLDER")
    for r in rows:
        print(f"{clip(r['name'], 20):20} {r['sessions']:>4} {r['live'] or '':>6} {r['pending'] or '':>7} "
              f"{r['cost_usd']:>8.2f}$  {fmt_ts(r['last_ts']):16}  {r['root']}"
              + ("" if r["exists"] else "  (no longer exists)"))
    hidden = sum(1 for r, ss in groups.items() if not ss and r not in registered)
    if hidden and not args.all:
        print(f"\n{hidden} projects have only memory (sessions already deleted): qb projects --all")


def cmd_project(args):
    from . import projects
    groups, live, views, _ = _project_data(args)
    root = find_project(groups, args.project)
    if args.rename is not None:
        from . import identity
        try:
            print(f"Renamed to «{identity.rename(root, args.rename)}» (in .quirebook/project.json; the folder is untouched)")
        except (ValueError, LookupError) as e:
            sys.exit(str(e))
        return
    d = projects.detail(root, groups[root], live, views)
    print(f"\033[1m{d['name']}\033[0m  {d['root']}" + (f"  (branch {d['branch']})" if d["branch"] else ""))
    if len(d["worktrees"]) > 1:
        print("\n  Worktrees:")
        for w in d["worktrees"]:
            print(f"    {w.get('branch', '?'):24} {w['path']}")
    if d["conflicts"]:
        print("\n  \033[1mFiles modified by multiple sessions\033[0m (Edit/Write only, not changes made via Bash):")
        for c in d["conflicts"]:
            who = ", ".join(f"{x['session_id'][:8]}{' (open)' if x['live'] else ''}" for x in c["sessions"])
            print(f"    {'⚠ HIGH ' if c['level'] == 'high' else '· medium'} {c['file']}  ← {who}")
    for g in d["groups"]:
        where = "" if g["cwd"] == root else f"  ({Path(g['cwd']).relative_to(root) if g['cwd'].startswith(root) else g['cwd']})"
        print(f"\n  Sessions{where}:")
        for x in g["sessions"]:
            flags = " ".join(filter(None, ["● open" if x["live"] else "",
                                           x["status"] or "", f"{x['open_items']} steps" if x["open_items"]
                                           and x["status"] in ("in_progress", "blocked") else ""]))
            print(f"    {x['session_id'][:8]}  {fmt_ts(x['last_ts']):16}  {x['n_prompts']:>4} prompts  "
                  f"{x['cost_usd']:>7.2f}$  {clip(x['title'], 50)}  {flags}")
    if not d["groups"]:
        print("\n  No sessions left (deleted by automatic cleanup or by you).")
    print("\n  Shared context (read by every session of this project):")
    if not d["context"]:
        print("    no CLAUDE.md or memory")
    for c in d["context"]:
        label = {"claude-md": "CLAUDE.md", "claude-md-global": "Global CLAUDE.md",
                 "memory": "memory"}[c["kind"]]
        desc = f" — {clip(c['description'], 70)}" if c.get("description") else ""
        name = c["path"] if c["kind"] != "memory" else c["name"]
        print(f"    {label:18} {name}{desc}  ({fmt_size(c['size'])}, {fmt_ts(c['mtime'])})")


# --- archive --------------------------------------------------------------------------

def cmd_archive(args):
    from . import archive, trash
    act = args.action
    if act == "ls":
        items = archive.list_archive()
        cfg = archive.settings().get("auto_archive") or {}
        print(f"Auto-archive: {'ON' if cfg.get('enabled') else 'off'}"
              f"  ({archive.archive_dir()})\n")
        if not items:
            print("The archive is empty: qb archive add <id>  or  qb archive add --all")
            return
        print(f"{'ID':8}  {'STATE':14}  {'LAST':16}  {'SIZE':>6}  TITLE")
        for m in items:
            print(f"{m['session_id'][:8]}  {m['state']:14}  {fmt_ts(m.get('last_ts')):16}  "
                  f"{fmt_size(m['size']):>6}  {clip(m['title'], 60)}{'  (auto)' if m.get('auto') else ''}")
        print(f"\nTotal {fmt_size(sum(m['size'] for m in items))}")
        return
    if act == "auto":
        archive.set_auto(args.state == "on", args.min_prompts)
        print(f"Auto-archive {'enabled' if args.state == 'on' else 'disabled'}"
              + (f": every session with at least {args.min_prompts} prompts is copied and kept "
                 "up to date when you use Quirebook." if args.state == "on" else "."))
        return
    if act == "rm":
        m = archive.load_manifest(get(Index(), args.session).session_id) if args.session else None
        if not m:
            sys.exit("Not in the archive")
        warn = (" It is the ONLY copy left: the original no longer exists."
                if archive.state_of(m) == "archive_only" else " The original stays where it is.")
        if not confirm(f"Remove {m['session_id'][:8]} «{m['title']}» from the archive?{warn}",
                       args.yes, word="delete" if "ONLY" in warn else None):
            print("Cancelled.")
            return
        archive.remove(m["session_id"])
        Index().refresh()
        print("Removed from the archive.")
        return
    idx = load(args)
    if act == "add":
        live = trash.live_session_ids()
        if args.all:
            targets = [s for s in idx.all() if s.n_prompts >= args.min_prompts
                       and s.archive_state != "archive_only"]
        elif args.sessions:
            targets = [get(idx, r) for r in args.sessions]
        else:
            sys.exit("Specify the sessions or --all")
        total = 0
        for s in targets:
            try:
                m = archive.archive(s)
            except ValueError as e:
                print(f"  skipping {s.session_id[:8]}: {e}")
                continue
            total += m["size"]
            note = "  (open: the copy will be updated once the session is closed)" if s.session_id in live else ""
            print(f"  🗄 {s.session_id[:8]}  {fmt_size(m['size']):>6}  {clip(s.title, 60)}{note}")
        print(f"Archived {len(targets)} sessions, {fmt_size(total)}")
    elif act == "sync":
        done = archive.sync(idx.all(), trash.live_session_ids())
        print(f"Copies updated: {len(done)}" + (f" ({', '.join(d[:8] for d in done)})" if done else ""))
    elif act == "restore":
        s = get(idx, args.session)
        m = archive.restore(s.session_id)
        idx.refresh()
        if m["restored"]:
            print(f"Restored {s.session_id[:8]} «{m['title']}»: {len(m['restored'])} items put back in place.")
            print(f"Resume it with: {actions.resume_command(idx.find(s.session_id))}")
        else:
            print("The original was already there: nothing to restore (date renewed).")


# --- project initialisation -------------------------------------------------------------

def cmd_init(args):
    from . import projinit, tasks
    if args.list:
        for name, t in projinit.list_templates().items():
            print(f"{name:12} [{t['origin']}] {t['description']}")
            print(f"{'':12} files: {', '.join(t['files'])}")
        print(f"\nYour templates go in {projinit.user_templates_dir()}/<name>/ "
              "(template.json + files/ folder).")
        return
    p = projinit.plan(args.dir, args.template, args.name, args.description or "", not args.no_git)
    print(f"Project «{p.values['name']}» in {p.target}  (template {p.template}, id {p.project_id[:8]})\n")
    for st in projinit.public_steps(p):
        mark = {"create": "+", "merge": "~", "skip": "·"}[st["action"]]
        print(f"  {mark} {st['action']:8} {st['path']:28} {st['detail']}")
    if args.dry_run:
        print("\n(preview: nothing was created)")
        return
    if not confirm("\nProceed?", args.yes):
        print("Cancelled.")
        return
    projinit.apply(p)
    tasks.State().register_project(p.target, p.project_id, p.values["name"])
    print(f"\nDone. First session: qb new -C {p.target} -n \"{p.values['name']} – start\" -m \"…\"")
    if args.start:
        ns = actions.NewSession(cwd=p.target, name=f"{p.values['name']} – start", prompt=p.first_prompt)
        actions.start_session(ns, "interactive")


def _warn_live(s: SessionSummary):
    actions.require_original(s)       # the real error first, then any warnings
    if actions.is_probably_live(s):
        print("Warning: the session seems to be open right now. Claude Code might "
              "rewrite the old title; in that case use /rename inside the session.",
              file=sys.stderr)


def cmd_rename(args):
    idx = load(args)
    s = get(idx, args.session)
    _warn_live(s)
    actions.set_title(s, " ".join(args.title))
    s = idx.reindex(s)
    print(f"{s.session_id[:8]} → {s.title}")


def cmd_tag(args):
    idx = load(args)
    s = get(idx, args.session)
    _warn_live(s)
    actions.set_tag(s, args.tag)
    s = idx.reindex(s)
    print(f"{s.session_id[:8]} tag: {s.tag or '(none)'}")


def cmd_new(args):
    if args.template:
        ns = actions.from_template(args.template, cwd=args.cwd, name=args.name,
                                   prompt=args.prompt, model=args.model,
                                   append_system_prompt=args.append_system_prompt)
    else:
        ns = actions.NewSession(cwd=args.cwd or ".", name=args.name, prompt=args.prompt,
                                model=args.model, permission_mode=args.permission_mode,
                                append_system_prompt=args.append_system_prompt)
    ns.cwd = str(Path(ns.cwd).expanduser().resolve())
    mode = "bg" if args.bg else "print" if args.print else "interactive"
    if args.dry_run:
        print(ns.shell_command(mode))
        return
    print(f"Session {ns.session_id}  ({mode})", file=sys.stderr)
    res = actions.start_session(ns, mode)
    if res is not None:
        sys.stdout.write(res.stdout)
        sys.stderr.write(res.stderr)
        sys.exit(res.returncode)


def cmd_resume(args):
    idx = load(args)
    s = get(idx, args.session)
    if args.dry_run:
        print(actions.resume_command(s, args.fork, args.remote))
        return
    actions.resume(s, args.fork, args.remote)


def cmd_template(args):
    if args.action == "ls":
        tpls = actions.load_templates()
        if not tpls:
            print(f"No templates. File: {actions.templates_path()}")
        for k, t in tpls.items():
            print(f"{k}:")
            for kk, vv in t.items():
                print(f"    {kk}: {clip(str(vv), 100)}")
    elif args.action == "add":
        actions.save_template(args.key, {
            "cwd": str(Path(args.cwd).expanduser().resolve()) if args.cwd else None,
            "name": args.name, "prompt": args.prompt, "model": args.model,
            "append_system_prompt": args.append_system_prompt})
        print(f"Template '{args.key}' saved in {actions.templates_path()}")
    elif args.action == "rm":
        actions.delete_template(args.key)
        print(f"Template '{args.key}' removed")


def cmd_stats(args):
    sessions = [s for s in load(args).all() if s.n_prompts > 0]
    groups: dict[str, list[SessionSummary]] = defaultdict(list)
    for s in sessions:
        if args.by == "project":
            key = project_name(s)
        elif args.by == "month":
            key = (s.last_ts or "")[:7] or "?"
        elif args.by == "day":
            key = (s.last_ts or "")[:10] or "?"
        else:  # model
            key = next(iter(s.models), "?")
        groups[key].append(s)
    print(f"{args.by.upper():24} {'SESS':>5} {'PROMPT':>7} {'COST':>9} {'OUTPUT':>8}")
    rows = sorted(groups.items(), key=lambda kv: -sum(x.cost_usd for x in kv[1]))
    for key, ss in rows:
        print(f"{clip(key, 24):24} {len(ss):>5} {sum(x.n_prompts for x in ss):>7} "
              f"{sum(x.cost_usd for x in ss):>8.2f}$ "
              f"{fmt_tokens(sum(x.tokens_out for x in ss)):>8}")
    print(f"{'TOTAL':24} {len(sessions):>5} {sum(x.n_prompts for x in sessions):>7} "
          f"{sum(x.cost_usd for x in sessions):>8.2f}$")


def cmd_serve(args):
    import uvicorn
    from . import remote
    from .web import create_app
    if args.host not in ("127.0.0.1", "localhost", "::1") and not args.remote:
        sys.exit("Listening beyond this machine needs --remote (access key required).")
    if bool(args.tls_cert) != bool(args.tls_key):
        sys.exit("HTTPS needs both --tls-cert and --tls-key (e.g. from `tailscale cert NAME`).")
    if (args.allow_http_run or args.tls_cert) and not args.remote:
        sys.exit("--allow-http-run and --tls-cert/--tls-key go with --remote.")
    scheme = "https" if args.tls_cert else "http"
    if args.remote:
        remote.key()                        # make sure there is one
        for h in args.allow_host or []:
            remote.allow_host(h)
        hosts = remote.load()["hosts"]
        print(f"Quirebook web UI at {scheme}://{args.host}:{args.port}  (remote access ON)")
        if args.host in ("127.0.0.1", "localhost", "::1"):
            print("  Note: listening on this computer only, so no other device can reach it. Add --host with "
                  "this machine's private-network address (with Tailscale: --host \"$(tailscale ip -4)\").")
        print(f"  allowed host names: {', '.join(hosts) or '(none: qb serve --remote --allow-host NAME)'}")
        remote.set_serving(scheme, args.port)
        # No key here: what a start prints ends up in scrollback, logs and copy-pastes. The QR is only
        # the address (a device that opens it still has to be approved).
        if hosts and args.qr:
            link = remote.signin_link()
            print("\n  Scan this QR code with the device, press Request access there, then approve it "
                  "(Machines, or qb remote requests):")
            print(remote.qr_text(link["url"]))
        elif hosts:
            print("  To sign in a device: open the address on it and press Request access, then approve it in "
                  "Machines (or qb remote requests). qb remote qr shows the address as a QR code.")
        if args.tls_cert:
            print("  Other devices can sign in to read, or to read and run (terminal, starting Claude).")
        elif args.allow_http_run:
            print("  Plain HTTP with running allowed: only on a network that is already encrypted "
                  "(Tailscale, WireGuard, SSH tunnel).")
        else:
            print("  Plain HTTP: other devices can only read. To run from them too, use HTTPS "
                  "(--tls-cert/--tls-key) or, on an already encrypted network, --allow-http-run.")
        print(f"  Devices are signed out after {remote.DEVICE_IDLE_DAYS} days without use: qb remote devices / revoke.")
    else:
        print(f"Quirebook web UI at http://{args.host}:{args.port}")
    tls = {"ssl_certfile": args.tls_cert, "ssl_keyfile": args.tls_key} if args.tls_cert else {}
    uvicorn.run(create_app(remote_mode=args.remote, allow_http_run=args.allow_http_run), host=args.host,
                port=args.port, log_level="warning", proxy_headers=False,
                # Ctrl+C must stop it even when a device keeps an HTTPS connection open and never
                # answers the close (phones do): after a few seconds the rest is cut.
                timeout_graceful_shutdown=3, **tls)


# --- parser --------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="qb", description="Claude Code session management")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("scan", help="update the index").set_defaults(func=cmd_scan)

    sp = sub.add_parser("ls", help="list sessions")
    sp.add_argument("-p", "--project", help="filter by project (substring)")
    sp.add_argument("-s", "--search", help="search in titles and prompts")
    sp.add_argument("-t", "--tag", help="filter by tag")
    sp.add_argument("-n", "--limit", type=int, default=40)
    sp.add_argument("-a", "--all", action="store_true", help="include sessions without prompts")
    sp.add_argument("--status", choices=list(STATUS_ICON), help="filter by summary status")
    sp.set_defaults(func=cmd_ls)

    sp = sub.add_parser("show", help="details of a session")
    sp.add_argument("session", help="id, id prefix or title")
    sp.add_argument("-T", "--timeline", action="store_true", help="show the conversation")
    sp.add_argument("--tools", action="store_true", help="with --timeline, show the tools")
    sp.add_argument("--full", action="store_true", help="full replies")
    sp.add_argument("--prompts", type=int, default=10, help="how many prompts to show")
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("summarize", help="automatic summary with Claude")
    sp.add_argument("sessions", nargs="*", help="ids or prefixes")
    sp.add_argument("--all", action="store_true",
                    help="all sessions without a summary or with an old summary")
    sp.add_argument("--stale", action="store_true", help="only those to be updated")
    sp.add_argument("--min-prompts", type=int, default=2,
                    help="with --all, skip sessions with fewer prompts (default 2)")
    sp.add_argument("-n", "--limit", type=int, default=50)
    sp.add_argument("--model", default=None, help="haiku (default), sonnet, opus…")
    sp.add_argument("--force", action="store_true", help="redo from scratch, not incrementally")
    sp.add_argument("-j", "--jobs", type=int, default=2, help="summaries in parallel")
    sp.add_argument("--apply-title", action="store_true",
                    help="use the suggested title if the session has no custom one")
    sp.add_argument("--force-title", action="store_true",
                    help="with --apply-title, overwrite custom titles too")
    sp.add_argument("--dry-run", action="store_true", help="show what would be sent, without calling Claude")
    sp.add_argument("--transcript", action="store_true", help="with --dry-run, print the transcript")
    sp.set_defaults(func=cmd_summarize)

    sp = sub.add_parser("todo", help="pending tasks")
    sp.add_argument("-p", "--project")
    sp.add_argument("--abandoned", action="store_true", help="include abandoned ones")
    sp.add_argument("--all-items", action="store_true", help="also show completed steps")
    sp.set_defaults(func=cmd_todo)

    sp = sub.add_parser("done", help="tick off steps (1 2 q1) or close the session")
    sp.add_argument("session")
    sp.add_argument("items", nargs="*")
    sp.set_defaults(func=cmd_done)

    sp = sub.add_parser("undo", help="untick steps or remove the manual status")
    sp.add_argument("session")
    sp.add_argument("items", nargs="*")
    sp.set_defaults(func=cmd_undo)

    from .tasks import ALL_STATUSES
    sp = sub.add_parser("status", help="set the status manually ('auto' = from the summary)")
    sp.add_argument("session")
    sp.add_argument("status", choices=[*ALL_STATUSES, "auto"])
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("note", help="personal note on the session ('' to remove it)")
    sp.add_argument("session")
    sp.add_argument("text", nargs="+")
    sp.set_defaults(func=cmd_note)

    sp = sub.add_parser("projects", help="list of projects")
    sp.add_argument("-a", "--all", action="store_true", help="also those with memory only")
    sp.set_defaults(func=cmd_projects)

    sp = sub.add_parser("project", help="details of a project")
    sp.add_argument("project", help="name, part of the name or path")
    sp.add_argument("--rename", metavar="NAME",
                    help="change the project's display name (initialised projects: kept in .quirebook/project.json)")
    sp.set_defaults(func=cmd_project)

    sp = sub.add_parser("costs", help="costs, context and tips to spend less")
    sp.add_argument("-n", "--limit", type=int, default=12)
    sp.add_argument("--handoff", action="store_true",
                    help="estimate, on your sessions, what handing off past a context size would have saved")
    sp.add_argument("--at", type=int, default=200, metavar="K",
                    help="with --handoff: hand off whenever the context passes K thousand tokens (default 200)")
    sp.set_defaults(func=cmd_costs)

    sp = sub.add_parser("init", help="initialise a project from a template")
    sp.add_argument("dir", nargs="?", default=".", help="folder (can be new)")
    sp.add_argument("-n", "--name")
    sp.add_argument("-t", "--template", default="base")
    sp.add_argument("-d", "--description", help="project goal")
    sp.add_argument("--no-git", action="store_true")
    sp.add_argument("--dry-run", action="store_true", help="preview only")
    sp.add_argument("--start", action="store_true", help="open the first session right away")
    sp.add_argument("-y", "--yes", action="store_true")
    sp.add_argument("--list", action="store_true", help="list the templates")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("handoff", help="continue a session in a new one, with its context")
    sp.add_argument("session")
    sp.add_argument("-n", "--name", help="title (default: «<title> – follow-up»)")
    sp.add_argument("-C", "--cwd", help="folder (default: the session's one)")
    sp.add_argument("-m", "--message", help="additional instructions appended to the context")
    sp.add_argument("--model")
    sp.add_argument("--no-refresh", action="store_true",
                    help="do not update the summary if it is old")
    sp.add_argument("--close-parent", action="store_true",
                    help="mark the starting session as completed")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--bg", action="store_true")
    g.add_argument("--print", action="store_true")
    g.add_argument("--dry-run", action="store_true", help="only print the command")
    g.add_argument("--show", action="store_true", help="show the initial message")
    sp.set_defaults(func=cmd_handoff)

    sp = sub.add_parser("retention", help="transcript retention (cleanupPeriodDays)")
    rsub = sp.add_subparsers(dest="action")
    rset = rsub.add_parser("set", help="set the retention days")
    rset.add_argument("days", type=int)
    sp.set_defaults(func=cmd_retention)

    sp = sub.add_parser("archive", help="backup copies outside ~/.claude")
    asub = sp.add_subparsers(dest="action", required=True)
    asub.add_parser("ls", help="list and state of the copies")
    aa = asub.add_parser("add", help="archive sessions (or --all)")
    aa.add_argument("sessions", nargs="*")
    aa.add_argument("--all", action="store_true")
    aa.add_argument("--min-prompts", type=int, default=1)
    asub.add_parser("sync", help="update the copies of changed sessions")
    ar = asub.add_parser("restore", help="put the session back into Claude Code")
    ar.add_argument("session")
    ad = asub.add_parser("rm", help="remove from the archive")
    ad.add_argument("session")
    ad.add_argument("-y", "--yes", action="store_true")
    au = asub.add_parser("auto", help="automatically archive every session")
    au.add_argument("state", choices=["on", "off"])
    au.add_argument("--min-prompts", type=int, default=1)
    sp.set_defaults(func=cmd_archive)

    sp = sub.add_parser("rm", help="move sessions to the trash")
    sp.add_argument("sessions", nargs="*")
    sp.add_argument("--empty", action="store_true", help="all sessions without prompts")
    sp.add_argument("--older-than", type=float, metavar="DAYS",
                    help="all those unused for more than N days")
    sp.add_argument("-p", "--project", help="with --empty/--older-than, only this project")
    sp.add_argument("--include-warned", action="store_true",
                    help="with --empty/--older-than, also include those with warnings")
    sp.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    sp.add_argument("-v", "--verbose", action="store_true", help="list the files")
    sp.set_defaults(func=cmd_rm)

    sp = sub.add_parser("trash", help="trash: ls, restore, purge")
    tsub = sp.add_subparsers(dest="action", required=True)
    tsub.add_parser("ls")
    tr = tsub.add_parser("restore")
    tr.add_argument("session")
    tp = tsub.add_parser("purge", help="delete permanently")
    tp.add_argument("session", nargs="?")
    tp.add_argument("--older-than", type=float, metavar="DAYS")
    tp.add_argument("-y", "--yes", action="store_true")
    sp.set_defaults(func=cmd_trash)

    sp = sub.add_parser("rename", help="change the title")
    sp.add_argument("session")
    sp.add_argument("title", nargs="+")
    sp.set_defaults(func=cmd_rename)

    sp = sub.add_parser("tag", help="set the tag ('' to remove it)")
    sp.add_argument("session")
    sp.add_argument("tag")
    sp.set_defaults(func=cmd_tag)

    def new_opts(sp):
        sp.add_argument("-C", "--cwd", help="working folder (default: current)")
        sp.add_argument("-n", "--name", help="session title")
        sp.add_argument("-m", "--prompt", help="first message")
        sp.add_argument("--model")
        sp.add_argument("--append-system-prompt", help="extra system instructions")

    sp = sub.add_parser("new", help="create a new session")
    new_opts(sp)
    sp.add_argument("-t", "--template", help="use a saved template")
    sp.add_argument("--permission-mode")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--bg", action="store_true", help="start in the background")
    g.add_argument("--print", action="store_true", help="run with -p and print the reply")
    sp.add_argument("--dry-run", action="store_true", help="only print the command")
    sp.set_defaults(func=cmd_new)

    sp = sub.add_parser("resume", help="resume a session")
    sp.add_argument("session")
    sp.add_argument("--fork", action="store_true", help="restart in a copy")
    sp.add_argument("--remote", action="store_true",
                    help="Remote Control: also usable from claude.ai/code and the Claude app")
    sp.add_argument("--dry-run", action="store_true", help="only print the command")
    sp.set_defaults(func=cmd_resume)

    sp = sub.add_parser("template", help="manage session templates")
    tsub = sp.add_subparsers(dest="action", required=True)
    tsub.add_parser("ls")
    ta = tsub.add_parser("add")
    ta.add_argument("key")
    new_opts(ta)
    tr = tsub.add_parser("rm")
    tr.add_argument("key")
    sp.set_defaults(func=cmd_template)

    sp = sub.add_parser("doctor", help="check that Claude Code's sessions are read correctly")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("stats", help="aggregate statistics")
    sp.add_argument("--by", choices=["project", "month", "day", "model"], default="project")
    sp.set_defaults(func=cmd_stats)

    from .cli_ext import register
    register(sub)

    sp = sub.add_parser("serve", help="start the web UI")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--remote", action="store_true",
                    help="also reachable from other machines, with the access key (qb remote key)")
    sp.add_argument("--allow-host", action="append", metavar="NAME",
                    help="host name used to reach this machine (e.g. myserver.tailnet.ts.net)")
    sp.add_argument("--tls-cert", metavar="FILE", help="HTTPS certificate (with --tls-key)")
    sp.add_argument("--tls-key", metavar="FILE", help="HTTPS private key (with --tls-cert)")
    sp.add_argument("--qr", action="store_true",
                    help="with --remote: also print the sign-in address as a QR code (otherwise: qb remote qr)")
    sp.add_argument("--allow-http-run", action="store_true",
                    help="let devices signed in over plain HTTP run commands too: only on a network "
                         "that is already encrypted (Tailscale, WireGuard, SSH tunnel)")
    sp.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except (ValueError, LookupError, FileNotFoundError, FileExistsError, PermissionError,
            RuntimeError) as e:
        sys.exit(f"Error: {e}")
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    main()