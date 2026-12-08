"""qb share purge: the branch "quirebook" without its history, on the remote too."""
import json
import subprocess

import pytest

from tests.test_gitsync import as_machine, git, repos, session  # noqa: F401  (fixture)


def reachable_text(repo, ref="quirebook") -> str:
    """Every version of every file reachable from the branch."""
    return git(repo, "log", "-p", "--format=%H", ref)


def test_purge_removes_history_everywhere(env, repos, tmp_path, monkeypatch):
    from quirebook import gitsync, knowledge
    a, b, origin = repos
    sa = "aaaa0000-0000-0000-0000-000000000001"
    sb = "bbbb0000-0000-0000-0000-000000000002"

    # Alice shares a card that says too much, then fixes it: the old text stays in the history
    st = as_machine(monkeypatch, tmp_path, "laptop")
    st.set_published(sa)
    knowledge.approve_push(a)
    assert knowledge.sync_network(str(a), [session(sa, a, outcome="password is hunter2-oops")], st, [])["ok"]
    assert knowledge.sync_network(str(a), [session(sa, a, outcome="Done")], st, [])["ok"]
    # a machine that no longer syncs left a file of an older version, with the project's path
    mid = "0ld0machine0id"
    old_path = "/home/someone/work/app"
    gitsync.write(a, {f"machines/{mid}.json": json.dumps({"id": mid, "name": "old-pc", "root": old_path}).encode()})
    gitsync.push(a)
    assert "hunter2-oops" in reachable_text(origin) and old_path in reachable_text(origin)

    # Bob has fetched it and shares his own card
    st_b = as_machine(monkeypatch, tmp_path, "office")
    st_b.set_published(sb)
    knowledge.approve_push(b)
    assert knowledge.sync_network(str(b), [session(sb, b)], st_b, [])["ok"]

    # Alice purges
    st = as_machine(monkeypatch, tmp_path, "laptop")
    plan = knowledge.purge_plan(str(a))
    assert plan["commits"] >= 3 and plan["remote"] == "origin"   # (Bob's commit is not fetched yet)
    head = git(a, "rev-parse", "HEAD")
    res = knowledge.purge_history(str(a), [session(sa, a, outcome="Done")], st, [])
    assert res["purged"] and res["pushed"] and res["commits_removed"] >= 3 and res["paths_removed"] == 1
    assert git(origin, "rev-list", "--count", "quirebook") == "1"
    text = reachable_text(origin)
    assert "hunter2-oops" not in text and old_path not in text and str(a) not in text
    # every current card is kept, Bob's included; the code is untouched
    names = git(origin, "ls-tree", "-r", "--name-only", "quirebook").splitlines()
    assert f"sessions/{sa}.json" in names and f"sessions/{sb}.json" in names
    assert json.loads(git(origin, "show", f"quirebook:machines/{mid}.json"))["folder"] == "app"
    assert git(a, "rev-parse", "HEAD") == head and git(a, "status", "--porcelain") == ""
    assert git(origin, "rev-list", "--count", "main") == "1"

    # Bob still has the old history locally: his next sync goes on top of the new one, and
    # does not bring the old versions back
    st_b = as_machine(monkeypatch, tmp_path, "office")
    assert "hunter2-oops" in reachable_text(b)
    assert knowledge.sync_network(str(b), [session(sb, b, outcome="Bob again")], st_b, [])["ok"]
    assert int(git(origin, "rev-list", "--count", "quirebook")) == 2
    assert "hunter2-oops" not in reachable_text(origin) and "hunter2-oops" not in reachable_text(b)
    assert json.loads(git(origin, "show", f"quirebook:sessions/{sb}.json"))["outcome"] == "Bob again"


def test_purge_never_overwrites_what_someone_just_sent(env, repos, tmp_path, monkeypatch):
    from quirebook import gitsync, knowledge
    a, b, origin = repos
    sa, sb = "aaaa0000-0000-0000-0000-000000000001", "bbbb0000-0000-0000-0000-000000000002"
    st = as_machine(monkeypatch, tmp_path, "laptop")
    st.set_published(sa)
    knowledge.approve_push(a)
    knowledge.sync_network(str(a), [session(sa, a)], st, [])
    knowledge.sync_network(str(a), [session(sa, a, outcome="v2")], st, [])
    # Bob pushes after Alice's last fetch
    st_b = as_machine(monkeypatch, tmp_path, "office")
    st_b.set_published(sb)
    knowledge.approve_push(b)
    knowledge.sync_network(str(b), [session(sb, b)], st_b, [])
    bob_tip = git(origin, "rev-parse", "quirebook")
    # Alice's purge without a new fetch (the lease is the old remote tip): refused, nothing moves
    st = as_machine(monkeypatch, tmp_path, "laptop")
    local = gitsync.local_tip(a)
    with pytest.raises(gitsync.GitError, match="run it again"):
        gitsync.purge(a)
    assert git(origin, "rev-parse", "quirebook") == bob_tip and gitsync.local_tip(a) == local


def test_purge_cases_without_a_branch(env, repos, tmp_path, monkeypatch):
    from quirebook import knowledge
    a, b, origin = repos
    assert knowledge.purge_plan(str(a))["commits"] == 0              # nothing shared yet
    knowledge.set_team_settings(a, storage="folder")
    with pytest.raises(ValueError, match="folder"):
        knowledge.purge_plan(str(a))
    # not confirmed sending yet: the sync before the purge would push, so it stops
    knowledge.set_team_settings(a, storage="branch")
    st = as_machine(monkeypatch, tmp_path, "laptop")
    st.set_published("aaaa0000-0000-0000-0000-000000000001")
    knowledge.sync_project(str(a), [session("aaaa0000-0000-0000-0000-000000000001", a)], st, [])
    with pytest.raises(ValueError, match="not confirmed"):
        knowledge.purge_history(str(a), [session("aaaa0000-0000-0000-0000-000000000001", a)], st, [])
    assert subprocess.run(["git", "-C", str(origin), "rev-parse", "--verify", "-q", "quirebook"]).returncode != 0
