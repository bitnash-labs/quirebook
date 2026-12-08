"""Project identity: the id in .quirebook/project.json, not the folder, says which project it is."""
import json
import shutil

import pytest

from tests.conftest import SID_A, SID_B


def initialise(root, pid="11111111-2222-3333-4444-555555555555", name=None):
    (root / ".quirebook").mkdir(exist_ok=True)
    (root / ".quirebook" / "project.json").write_text(json.dumps({"id": pid, "name": name or root.name}))


def test_display_name_and_rename(env):
    from quirebook import identity
    assert identity.display_name(str(env.proj_a)) == "app"            # not initialised: the folder
    with pytest.raises(LookupError):
        identity.rename(str(env.proj_a), "My app")
    initialise(env.proj_a)
    assert identity.rename(str(env.proj_a), "  My   app ") == "My app"
    assert identity.display_name(str(env.proj_a)) == "My app"
    meta = json.loads((env.proj_a / ".quirebook" / "project.json").read_text())
    assert meta["name"] == "My app" and meta["id"]                     # the id never changes
    for bad in ("", "   ", "x" * 81):
        with pytest.raises(ValueError):
            identity.rename(str(env.proj_a), bad)


def test_alias_follows_subfolders():
    from quirebook.identity import alias
    moves = {"/w/old": "/w/new"}
    assert alias("/w/old", moves) == "/w/new"
    assert alias("/w/old/sub", moves) == "/w/new/sub"
    assert alias("/w/older", moves) == "/w/older"                     # a prefix of the name is not the folder


def test_moved_folder_is_the_same_project(env, idx):
    from quirebook import archive, board, knowledge, projects
    from quirebook.tasks import State
    state = State()
    board.init(state)
    old, new = str(env.proj_a), str(env.work / "app-renamed")
    initialise(env.proj_a, name="App")
    state.register_project(old, "11111111-2222-3333-4444-555555555555", "App")
    card = board.add(state, "Ship it", root=old)
    state.assign(SID_B, old)                                           # moved there by hand
    knowledge.set_personal_policy(old, "off")

    shutil.move(old, new)
    env.add_session("cccccccc-1111-2222-3333-444444444444", new, ["Carry on"])
    idx.refresh()
    groups = projects.grouped(idx.all(), state)

    assert old not in groups
    assert {s.session_id for s in groups[new]} == {SID_A, SID_B, "cccccccc-1111-2222-3333-444444444444"}
    assert board.get(state, card["id"])["root"] == new
    assert state.assigned()[SID_B] == new
    assert knowledge.personal_policy(new) == "off" and old not in archive.settings()["share_personal"]
    rows = {r["root"]: r for r in state.registered_projects()}
    assert rows[old]["moved_to"] == new and rows[new]["project_id"] == rows[old]["project_id"]

    # already carried over: a card left on the old path later is not touched again
    board.add(state, "Old one", root=old)
    projects.grouped(idx.all(), state)
    assert sum(c["root"] == old for c in board.all_items(state)) == 1


def test_two_copies_are_not_a_move(env, idx):
    from quirebook import projects
    from quirebook.tasks import State
    state = State()
    old = str(env.proj_a)
    initialise(env.proj_a)
    state.register_project(old, "11111111-2222-3333-4444-555555555555", "app")
    shutil.copytree(old, env.work / "copy1")
    shutil.move(old, env.work / "copy2")
    groups = projects.grouped(idx.all(), state)
    assert old in groups                                               # which copy? we cannot know


def test_cli_rename_and_find_by_name(env, capsys):
    from quirebook import cli
    initialise(env.proj_a)
    cli.main(["project", "app", "--rename", "Quire App"])
    assert "Quire App" in capsys.readouterr().out
    cli.main(["projects"])
    assert "Quire App" in capsys.readouterr().out
    cli.main(["project", "quire app"])                                 # found by its new name
    assert str(env.proj_a) in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["project", "lib", "--rename", "Nope"])               # not initialised


def test_web_rename(env):
    from fastapi.testclient import TestClient
    from quirebook.web import create_app
    initialise(env.proj_a)
    H = {"X-Quirebook": "1"}
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        r = c.post("/api/project/name", json={"root": str(env.proj_a), "name": "Renamed"}, headers=H)
        assert r.status_code == 200 and r.json()["name"] == "Renamed"
        assert c.get("/api/project", params={"root": str(env.proj_a)}).json()["name"] == "Renamed"
        assert c.get("/api/board").json()["project_names"].get(str(env.proj_a), "Renamed") == "Renamed"
        assert c.post("/api/project/name", json={"root": str(env.proj_b), "name": "X"}, headers=H).status_code == 400
