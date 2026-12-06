"""T2: cards on the git branch "quirebook", synced between two clones through a bare origin."""
import json
import subprocess

import pytest

from quirebook.parser import SessionSummary

SUMMARY = {"title": "T", "goal": "G", "summary": "S", "outcome": "O", "status": "in_progress",
           "next_steps": ["step one"], "open_questions": [], "topics": []}


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repos(env, tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    a = tmp_path / "clones" / "a"
    a.mkdir(parents=True)
    git(a, "init", "-q", "-b", "main")
    git(a, "config", "user.name", "Alice"); git(a, "config", "user.email", "alice@example.com")
    (a / "app.py").write_text("print(1)\n")
    (a / ".quirebook").mkdir()
    (a / ".quirebook" / "project.json").write_text(json.dumps({"id": "proj-1", "name": "app"}))
    git(a, "add", "."); git(a, "commit", "-q", "-m", "init")
    git(a, "remote", "add", "origin", str(origin)); git(a, "push", "-q", "origin", "main")
    b = tmp_path / "clones" / "b"
    subprocess.run(["git", "clone", "-q", str(origin), str(b)], check=True)
    git(b, "config", "user.name", "Bob"); git(b, "config", "user.email", "bob@example.com")
    return a, b, origin


def session(sid, root, **over):
    return SessionSummary(session_id=sid, path=f"/x/{sid}.jsonl", project="p", cwd=str(root), n_prompts=3,
                          last_ts="2026-12-06T10:00:00Z", ai_title=f"Title {sid[:4]}", ai_summary={**SUMMARY, **over},
                          files_edited=[str(root / "app.py")])


def as_machine(monkeypatch, tmp_path, name):
    """Switch to the data folder of another machine (its id, its published sessions)."""
    from quirebook import knowledge
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / f"data-{name}"))
    knowledge.git_author.cache_clear()
    knowledge.rename_machine(name)
    from quirebook.tasks import State
    return State()


def test_branch_sync_between_two_clones(env, repos, tmp_path, monkeypatch):
    from quirebook import gitsync, knowledge
    a, b, origin = repos
    sa = "aaaa0000-0000-0000-0000-000000000001"
    sb = "bbbb0000-0000-0000-0000-000000000002"
    assert knowledge.team_settings(a)["storage"] == "branch"

    st = as_machine(monkeypatch, tmp_path, "laptop")
    st.set_published(sa)
    head, status_before = git(a, "rev-parse", "HEAD"), git(a, "status", "--porcelain")
    # first time: nothing leaves the machine until you confirm the remote
    res = knowledge.sync_network(str(a), [session(sa, a)], st, [])
    assert res["needs_approval"] and not res["pushed"] and res["remote_url"] == str(origin)
    assert subprocess.run(["git", "-C", str(origin), "rev-parse", "--verify", "-q", "quirebook"]).returncode != 0
    assert knowledge.push_target(a)["approved"] is False
    assert knowledge.approve_push(a) == str(origin)
    res = knowledge.sync_network(str(a), [session(sa, a)], st, [])
    assert res["ok"] and res["pushed"] and not res.get("needs_approval")
    # the code branch, the index and the working tree are untouched
    assert git(a, "rev-parse", "HEAD") == head and git(a, "status", "--porcelain") == status_before
    assert git(a, "branch", "--show-current") == "main"
    assert not (a / ".quirebook" / "sessions").exists()
    assert git(origin, "ls-tree", "-r", "--name-only", "quirebook").splitlines() == \
        [f"machines/{knowledge.machine()['id']}.json", f"sessions/{sa}.json"]
    author = git(origin, "log", "-1", "--format=%an", "quirebook")
    assert author == "Alice"                                   # the repo's own git identity

    # machine B: publishes its own session, and sees A's after syncing
    st_b = as_machine(monkeypatch, tmp_path, "office")
    st_b.set_published(sb)
    assert knowledge.cards(b) == []                            # nothing fetched yet
    knowledge.approve_push(b)
    res = knowledge.sync_network(str(b), [session(sb, b)], st_b, [])
    assert res["ok"] and res["fetched"] and res["written"] == [sb]
    ids = {c["session_id"] for c in knowledge.cards(b)}
    assert ids == {sa, sb}
    other = knowledge.other_cards(b, {sb})
    assert [c["session_id"] for c in other] == [sa] and other[0]["machine"]["name"] == "laptop"
    assert {m["name"] for m in knowledge.machines(b)} == {"laptop", "office"}

    # back on A: A changes its card while B's push is not fetched yet → still no conflict
    st = as_machine(monkeypatch, tmp_path, "laptop")
    res = knowledge.sync_network(str(a), [session(sa, a, outcome="Done now")], st, [])
    assert res["ok"] and res["written"] == [sa]
    tree = git(origin, "ls-tree", "-r", "--name-only", "quirebook").splitlines()
    assert f"sessions/{sb}.json" in tree and f"sessions/{sa}.json" in tree
    card = json.loads(git(origin, "show", f"quirebook:sessions/{sa}.json"))
    assert card["outcome"] == "Done now" and "cost_usd" not in card

    # unpublish on A: only A's card goes away, B's stays
    st.set_published(sa, False)
    res = knowledge.sync_network(str(a), [session(sa, a)], st, [])
    assert res["removed"] == [sa]
    tree = git(origin, "ls-tree", "-r", "--name-only", "quirebook").splitlines()
    assert f"sessions/{sa}.json" not in tree and f"sessions/{sb}.json" in tree

    # nothing changed: no new commit
    tip = git(origin, "rev-parse", "quirebook")
    assert knowledge.sync_network(str(a), [session(sa, a)], st, [])["ok"]
    assert git(origin, "rev-parse", "quirebook") == tip
    assert gitsync.status(a)["ahead"] == 0

    # the remote address changes: asked again before sending anywhere new
    other = tmp_path / "other.git"
    subprocess.run(["git", "init", "-q", "--bare", str(other)], check=True)
    git(a, "remote", "set-url", "origin", str(other))
    st.set_published(sa)
    res = knowledge.sync_network(str(a), [session(sa, a)], st, [])
    assert res["needs_approval"] and res["remote_url"] == str(other)
    assert subprocess.run(["git", "-C", str(other), "rev-parse", "--verify", "-q", "quirebook"]).returncode != 0


def test_remote_url_hides_credentials(env, repos):
    from quirebook import gitsync
    a, b, origin = repos
    git(a, "remote", "set-url", "origin", "https://bob:ghp_secret123@github.com/acme/app.git")
    assert gitsync.remote_url(a) == "https://github.com/acme/app.git"


def test_no_remote_and_unreachable_remote(env, repos, tmp_path, monkeypatch):
    from quirebook import knowledge
    a, b, origin = repos
    sa = "aaaa0000-0000-0000-0000-000000000001"
    st = as_machine(monkeypatch, tmp_path, "laptop")
    st.set_published(sa)
    git(a, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    knowledge.approve_push(a)
    res = knowledge.sync_network(str(a), [session(sa, a)], st, [])
    assert not res["ok"] and res["error"]
    assert knowledge.sync_status(str(a))["error"]
    # the card is still committed locally, on the branch only
    assert [c["session_id"] for c in knowledge.cards(a)] == [sa]
    git(a, "remote", "remove", "origin")
    res = knowledge.sync_network(str(a), [session(sa, a)], st, [])
    assert res["ok"] and not res["pushed"]


def test_folder_storage_and_legacy_cards_still_read(env, repos, tmp_path, monkeypatch):
    from quirebook import knowledge
    a, b, origin = repos
    sa = "aaaa0000-0000-0000-0000-000000000001"
    # a card left in the working tree by an older version is still shown
    d = a / ".quirebook" / "sessions"
    d.mkdir()
    (d / "cccc0000-0000-0000-0000-000000000003.json").write_text(json.dumps(
        {"session_id": "cccc0000-0000-0000-0000-000000000003", "title": "old", "machine": {"id": "zz"}}))
    assert [c["title"] for c in knowledge.cards(a)] == ["old"]
    # storage folder: cards in .quirebook/sessions, nothing on the branch
    knowledge.set_team_settings(a, storage="folder")
    st = as_machine(monkeypatch, tmp_path, "laptop")
    st.set_published(sa)
    assert knowledge.sync_project(str(a), [session(sa, a)], st, [])["written"] == [sa]
    assert (d / f"{sa}.json").exists()
    assert subprocess.run(["git", "-C", str(a), "rev-parse", "--verify", "-q", "refs/heads/quirebook"]).returncode != 0
    assert not knowledge.sync_network(str(a), [session(sa, a)], st, [])["ok"]
    with pytest.raises(ValueError):
        knowledge.set_team_settings(env.proj_a.parent, storage="branch")     # not initialised / not a repo

