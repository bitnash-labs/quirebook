"""Session tree, sharing in .quirebook/, multiple machines, remote access, team, reorganising."""
import json

import pytest
from fastapi.testclient import TestClient

from conftest import SID_A, SID_B

H = {"X-Quirebook": "1"}
SID_C = "cccccccc-1111-2222-3333-444444444444"
SID_D = "dddddddd-1111-2222-3333-444444444444"


def _derived(sid, entries):
    return {"type": "derived-from", "v": 1, "sessionId": sid, "sessions": entries}


# --- session tree ------------------------------------------------------------------------

def test_tree_from_forks_subprocess_handoff_and_subagents(env):
    from quirebook.index import Index
    from quirebook.tasks import State
    from quirebook import tree
    env.add_session(SID_C, env.proj_a, ["Copia"], minutes_ago=30,
                    extra=[_derived(SID_C, [{"id": SID_A, "via": "fork"}])])
    env.add_session(SID_D, env.proj_a, ["Lanciata"], minutes_ago=20,
                    extra=[_derived(SID_D, [{"id": SID_D, "via": "resume"},
                                            {"id": SID_C, "via": "subprocess", "started": SID_D}])])
    sub = env.path_b.with_suffix("") / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-1.jsonl").write_text("{}\n")
    idx = Index()
    idx.refresh()
    st = State()
    st.add_link(SID_B, SID_A, "handoff")

    forest = tree.build(idx.all(), st.all_links())
    assert len(forest) == 1
    root = forest[0]
    assert root["session_id"] == SID_A and root["size"] == 4
    kids = {c["session_id"]: c for c in root["children"]}
    assert kids[SID_C]["kind"] == "fork" and kids[SID_B]["kind"] == "handoff"
    assert kids[SID_B]["subagents"][0]["name"] == "agent-1"
    assert kids[SID_C]["children"][0]["session_id"] == SID_D
    assert kids[SID_C]["children"][0]["kind"] == "subprocess"

    lin = tree.lineage(SID_D, idx.all(), st.all_links())
    assert [a["session_id"] for a in lin["ancestors"]] == [SID_A, SID_C]


def test_tree_ignores_cycles(env, idx):
    from quirebook.tasks import State
    from quirebook import tree
    st = State()
    st.add_link(SID_A, SID_B, "handoff")
    st.add_link(SID_B, SID_A, "handoff")
    es = tree.edges(idx.all(), st.all_links())
    assert len(es) < 2                             # the cycle is broken


# --- sharing --------------------------------------------------------------------------------

def _init(env, root):
    from quirebook import projinit
    projinit.apply(projinit.plan(str(root), "base", git=False))


def test_share_writes_cards_without_transcripts(env, idx):
    from quirebook import knowledge, projects
    from quirebook.tasks import State
    _init(env, env.proj_a)
    s = idx.find(SID_A)
    s.ai_summary = {"goal": "Login", "summary": "Fatto il login", "status": "in_progress",
                    "next_steps": ["test e2e"], "open_questions": [], "topics": ["auth"]}
    idx.save_summary  # summaries come from the index in real use; here we pass the object
    st = State()
    with pytest.raises(ValueError):
        knowledge.set_shared(env.proj_b, True)     # not initialised: no stable id
    knowledge.set_shared(env.proj_a, True)         # default policy: review
    assert knowledge.sync_project(str(env.proj_a), [s], st, [])["written"] == []   # nothing published
    assert [x.session_id for x in knowledge.to_review(env.proj_a, [s], st)] == [SID_A]
    st.set_published(SID_A)
    res = knowledge.sync_project(str(env.proj_a), [s], st, [])
    assert res["written"] == [SID_A]
    card = json.loads((env.proj_a / ".quirebook" / "sessions" / f"{SID_A}.json").read_text())
    assert card["goal"] == "Login" and card["open_steps"] == ["test e2e"]
    assert card["files"] == ["auth.py"]            # relative to the project
    assert "cost_usd" not in card and "tokens" not in card     # costs hidden by default
    assert knowledge.to_review(env.proj_a, [s], st) == []
    text = json.dumps(card)
    assert "Fix the login" not in text             # no prompts
    assert str(env.tmp) not in text                # no absolute paths
    assert knowledge.machines(env.proj_a)[0]["this"] is True
    # the machine file says which machines use the project, not where (the path holds the user name)
    mfile = next((env.proj_a / ".quirebook" / "machines").glob("*.json"))
    mtext = mfile.read_text()
    assert str(env.tmp) not in mtext and json.loads(mtext)["folder"] == env.proj_a.name
    assert knowledge.machines(env.proj_a)[0]["folder"] == env.proj_a.name
    # one written by an older version (with the path) is rewritten without it at the next sync
    mfile.write_text(json.dumps({**json.loads(mtext), "root": str(env.proj_a)}))
    knowledge.sync_project(str(env.proj_a), [s], st, [])
    assert str(env.tmp) not in mfile.read_text()
    # unchanged: not rewritten
    assert knowledge.sync_project(str(env.proj_a), [s], st, [])["written"] == []
    # private: the card goes away
    st.set_private(SID_A)
    assert knowledge.sync_project(str(env.proj_a), [s], st, [])["removed"] == [SID_A]
    assert not (env.proj_a / ".quirebook" / "sessions" / f"{SID_A}.json").exists()


def test_cards_from_another_machine_and_continue_prompt(env, monkeypatch):
    from quirebook import knowledge
    _init(env, env.proj_a)
    d = env.proj_a / ".quirebook" / "sessions"
    d.mkdir(parents=True)
    (d / f"{SID_C}.json").write_text(json.dumps({
        "v": 1, "session_id": SID_C, "title": "Deploy", "author": "Collega",
        "machine": {"id": "altra", "name": "server-2"}, "last_ts": "2026-12-01T10:00:00Z",
        "status": "in_progress", "goal": "Mettere online", "open_steps": ["configurare DNS"],
        "cost_usd": 2.5, "files": ["deploy.sh"]}))
    others = knowledge.other_cards(env.proj_a)
    assert [c["session_id"] for c in others] == [SID_C]
    prompt = knowledge.handoff_prompt(knowledge.find_card(env.proj_a, "cccc"))
    assert "server-2" in prompt and "configurare DNS" in prompt and "Collega" in prompt
    team = knowledge.team(env.proj_a)
    assert team[0]["author"] == "Collega" and team[0]["open_steps"] == 1

    # qb continue: the message written on another machine is shown, and asked about, first
    from quirebook import actions, cli
    started = []
    monkeypatch.setattr(actions, "start_session", lambda ns, mode: started.append(ns.prompt))
    with pytest.raises(SystemExit) as e:
        cli.main(["continue", "cccc", str(env.proj_a)])             # not a terminal: needs --yes
    assert "--yes" in str(e.value) and started == []
    cli.main(["continue", "cccc", str(env.proj_a), "--yes"])
    assert len(started) == 1 and "configurare DNS" in started[0]


def test_share_api_and_card_handoff(env):
    from quirebook.web import create_app
    _init(env, env.proj_a)
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        root = str(env.proj_a)
        assert c.post("/api/project/share", json={"root": root, "on": True, "policy": "auto"},
                      headers=H).status_code == 200
        assert (env.proj_a / ".quirebook" / "sessions" / f"{SID_A}.json").exists()
        k = c.get("/api/project/knowledge", params={"root": root}).json()
        assert k["shared"] and k["cards"] == 1 and k["others"] == []
        r = c.get("/api/project/handoff", params={"root": root, "id": SID_A[:6]})
        assert r.status_code == 200 and r.json()["parent_remote"] == SID_A
        new = c.post("/api/new", headers=H, json={"cwd": root, "prompt": "x", "mode": "command",
                                                  "parent_remote": "zzzz-remote"}).json()
        assert "--session-id" in new["command"]


# --- remote access -----------------------------------------------------------------------

def test_local_mode_unchanged_and_rejects_other_clients(env):
    from quirebook.web import create_app
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        assert c.get("/api/machine").status_code == 200
    # a LAN client with a forged local Host header
    with TestClient(create_app(), base_url="http://127.0.0.1:8765", client=("192.168.1.9", 5000)) as c:
        assert c.get("/api/sessions").status_code == 401


def test_remote_mode_needs_allowed_host_and_key(env):
    from quirebook import remote
    from quirebook.web import create_app
    key = remote.key()
    remote.allow_host("box.tailnet.ts.net")
    app = create_app(remote_mode=True)
    with TestClient(app, base_url="http://evil.example", client=("100.64.0.2", 1)) as c:
        assert c.get("/api/sessions").status_code == 403              # host not allowed
    with TestClient(app, base_url="http://box.tailnet.ts.net:8765", client=("100.64.0.2", 1)) as c:
        assert c.get("/api/sessions").status_code == 401
        assert c.get("/", follow_redirects=False).headers["location"] == "/login"
        assert c.get("/api/sessions", headers={"Authorization": "Bearer nope"}).status_code == 401
        assert c.get("/api/sessions", headers={"Authorization": f"Bearer {key}"}).status_code == 200
        assert c.post("/login", data={"key": "nope"}).status_code == 401
        r = c.post("/login", data={"key": key}, follow_redirects=False)
        assert r.status_code == 303 and remote.COOKIE in r.cookies
        assert c.get("/api/sessions").status_code == 200              # cookie set
        # changes still need the X-Quirebook header; key management only from the machine itself
        assert c.post(f"/api/sessions/{SID_A}/title", json={"title": "x"}).status_code == 403
        assert c.post("/api/remote-access/key", headers=H).status_code == 403
        assert c.get("/api/remote-access").json()["key"] is None


def test_remote_overview_uses_key(env, monkeypatch):
    from quirebook import remote
    remote.add_remote("office", "https://office.example:8765/", "k1")
    seen = []

    def fake_fetch(r, path, timeout=8.0):
        seen.append((r["key"], path))
        return {"/api/machine": {"name": "office"},
                "/api/sessions": [{"session_id": "a1b2c3d4-0000", "title": "T", "live": True},
                                  {"session_id": 'x" onmouseover="alert(1)', "title": "evil", "live": True}],
                "/api/tasks": {"pending": [{"session_id": "a1b2c3d4-0000", "title": "T", "status": "blocked",
                                            "open_items": 2},
                                           {"session_id": "a1b2c3d4-0001", "status": "<img src=x>"}]}}[path]
    monkeypatch.setattr(remote, "fetch", fake_fetch)
    o = remote.overview(remote.get_remote("office"))
    assert o["ok"] and o["live"][0]["session_id"] == "a1b2c3d4-0000" and o["pending"][0]["open_items"] == 2
    assert len(o["live"]) == 1                          # the malformed id is dropped
    assert o["pending"][1]["status"] is None            # unknown statuses never reach the page
    assert all(k == "k1" for k, _ in seen)
    assert remote.remotes()[0]["url"] == "https://office.example:8765"
    with pytest.raises(ValueError):
        remote.add_remote("bad", "file:///etc/passwd", "k")


def test_remote_fetch_reports_unreachable(env):
    from quirebook import remote
    with pytest.raises(ConnectionError, match="not reachable"):
        remote.fetch({"name": "x", "url": "http://127.0.0.1:9", "key": "k"}, "/api/machine", timeout=1)


# --- team and reorganising ------------------------------------------------------------------

def test_team_templates_folder(env, tmp_path):
    from quirebook import projinit
    team = tmp_path / "team-tpl" / "azienda"
    (team / "files").mkdir(parents=True)
    (team / "template.json").write_text(json.dumps({"description": "Standard aziendale"}))
    (team / "files" / "CLAUDE.md").write_text("# {{name}}")
    projinit.set_team_template_dirs([str(tmp_path / "team-tpl")])
    tpls = projinit.list_templates()
    assert tpls["azienda"]["origin"] == "team"
    projinit.apply(projinit.plan(str(env.work / "nuovo"), "azienda", git=False))
    assert (env.work / "nuovo" / "CLAUDE.md").read_text() == "# nuovo"


def test_reorg_suggestions_and_assign(env):
    from quirebook import projects, reorg
    from quirebook.index import Index
    from quirebook.tasks import State
    home = env.tmp
    env.add_session(SID_C, home, ["Sistema il login"], minutes_ago=10,
                    edits=[str(env.proj_a / "auth.py")])
    env.add_session(SID_D, env.proj_b, ["Publish the library"], minutes_ago=5)   # duplicate of B
    empty = "eeeeeeee-1111-2222-3333-444444444444"
    env.add_session(empty, env.proj_b, [], minutes_ago=600)
    import os, time
    old = time.time() - 600 * 60
    os.utime(env.claude / "projects" / env.path_b.parent.name / f"{empty}.jsonl", (old, old))
    idx = Index()
    idx.refresh()
    st = State()
    groups = projects.group(idx.all(), [], st.assigned())
    sug = reorg.suggestions(idx.all(), groups, {SID_A: "in_progress"}, set())
    kinds = {x["kind"]: x for x in sug}
    assert kinds["empty"]["sessions"][0]["session_id"] == empty
    assert kinds["duplicate"]["sessions"][0]["session_id"] == SID_B and kinds["duplicate"]["keep"] == SID_D
    assert kinds["misplaced"]["target"] == str(env.proj_a)

    st.assign(SID_C, str(env.proj_a))
    groups = projects.group(idx.all(), [], st.assigned())
    assert SID_C in {s.session_id for s in groups[str(env.proj_a)]}
    assert "misplaced" not in {x["kind"] for x in reorg.suggestions(idx.all(), groups, {}, set(), st.assigned())}


def test_resume_with_remote_control_flag(env, idx):
    from quirebook import actions
    cmd = actions.resume_command(idx.find(SID_A), remote=True)
    assert "--remote-control" in cmd and "--resume" in cmd


def test_new_api_endpoints(env):
    from quirebook.web import create_app
    env.add_session(SID_C, env.proj_a, ["Copy"], extra=[_derived(SID_C, [{"id": SID_A, "via": "fork"}])])
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        tree = c.get("/api/tree").json()
        assert tree[0]["session_id"] == SID_A and tree[0]["children"][0]["kind"] == "fork"
        assert c.get(f"/api/sessions/{SID_C}/lineage").json()["ancestors"][0]["session_id"] == SID_A
        assert c.post(f"/api/sessions/{SID_A}/private", json={"private": True}, headers=H).status_code == 200
        d = c.get(f"/api/sessions/{SID_A}").json()
        assert d["private"] is True and "--remote-control" in d["remote_command"]
        assert c.post(f"/api/sessions/{SID_A}/assign", json={"root": str(env.proj_b)}, headers=H).status_code == 200
        groups = {r["root"]: r for r in c.get("/api/project-groups").json()}
        assert groups[str(env.proj_b)]["sessions"] == 2
        assert isinstance(c.get("/api/reorg").json(), list)
        assert c.get("/api/machine").json()["remote_mode"] is False
        assert c.post("/api/remotes", headers=H, json={"name": "x", "url": "http://h:1", "key": "k"}).status_code == 200
        assert c.get("/api/remotes").json() == [{"name": "x", "url": "http://h:1"}]   # key never returned


def test_just_closed_session_is_not_live(tmp_path):
    """Closing writes the session file once more: that write must not look like activity."""
    import os
    import time as _t
    from types import SimpleNamespace
    from quirebook import actions, live
    f = tmp_path / "s.jsonl"
    f.write_text("{}\n")
    s = SimpleNamespace(session_id="sid-closed", path=str(f))
    live._seen.clear(); live._closed_at.clear()
    live._track({"sid-closed"})                       # seen open in the registry
    assert actions.is_probably_live(s, live={"sid-closed"})
    live._track(set())                                # gone from the registry
    assert not actions.is_probably_live(s, live=set())    # recent closing write ignored
    later = _t.time() + 5
    os.utime(f, (later, later))                       # written again after closing
    assert actions.is_probably_live(s, live=set())    # a process the registry misses
    unknown = SimpleNamespace(session_id="never-seen", path=str(f))
    assert actions.is_probably_live(unknown, live=set())  # fallback unchanged
    live._seen.clear(); live._closed_at.clear()
