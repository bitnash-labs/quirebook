"""Board (T1): cards fed by the sessions, proposals, start, suggested moves; team settings."""
import json

import pytest
from fastapi.testclient import TestClient

from conftest import SID_A, SID_B

H = {"X-Quirebook": "1"}
SUMMARY = {"title": "Login", "goal": "Working login", "summary": "Did the form", "outcome": "Half done",
           "status": "in_progress", "next_steps": ["Write e2e tests", "Handle expired sessions"],
           "open_questions": ["Which provider?"], "topics": ["auth"]}


@pytest.fixture
def state(env):
    from quirebook import board
    from quirebook.tasks import State
    st = State()
    board.init(st)
    return st


def _summarised(idx, sid=SID_A, **over):
    from types import SimpleNamespace
    idx.save_summary(sid, SimpleNamespace(events_count=99, n_prompts=2, model="haiku", cost_usd=0.01,
                                          created_at="2026-12-06T10:00:00+00:00", data={**SUMMARY, **over}))
    return idx.find(sid)


def test_proposals_accept_dismiss_and_cards(env, idx, state):
    from quirebook import board
    s = _summarised(idx)
    props = board.proposals([s], state, {SID_A: str(env.proj_a)})
    assert [p["text"] for p in props] == ["Write e2e tests", "Handle expired sessions"]   # steps only
    card = board.accept(state, s, props[0]["key"], str(env.proj_a), col="todo")
    assert card["col"] == "todo" and card["source_session"] == SID_A
    with pytest.raises(ValueError):
        board.accept(state, s, props[0]["key"], None)                  # already a card
    board.dismiss(state, SID_A, props[1]["key"])
    assert board.proposals([s], state, {}) == []                       # accepted + dismissed
    manual = board.add(state, "  Migrate   the DB ", root=str(env.proj_b))
    assert manual["title"] == "Migrate the DB" and manual["col"] == "backlog"
    with pytest.raises(ValueError):
        board.add(state, "   ")
    with pytest.raises(ValueError):
        board.move(state, manual["id"], "nowhere")
    # ordering inside a column
    other = board.add(state, "Second", col="todo")
    board.move(state, other["id"], "todo", before=card["id"])
    ids = [c["id"] for c in board.view([s], state, set(), {})["columns"][1]["cards"]]
    assert ids == [other["id"], card["id"]]


def test_start_links_session_and_suggests_moves(env, idx, state):
    from quirebook import board
    s = _summarised(idx)
    key = board.proposals([s], state, {})[0]["key"]
    card = board.accept(state, s, key, str(env.proj_a))
    prompt = board.start_prompt(card, [], s, state)
    assert "Write e2e tests" in prompt and "Where this task comes from" in prompt and s.path in prompt
    # a session started on the card: linked, card in progress, live shown
    board.link(state, card["id"], SID_B)
    b = _summarised(idx, SID_B, status="completed", next_steps=[])
    v = board.view([s, b], state, {SID_B}, {})
    doing = v["columns"][2]["cards"]
    assert doing[0]["id"] == card["id"] and doing[0]["live"] and doing[0]["cost_usd"] > 0
    assert doing[0]["suggest"]["col"] == "done"                        # its session is completed
    assert v["columns"][2]["cards"][0]["sessions"][0]["session_id"] == SID_B
    # step ticked off in the source session: also suggests done
    from quirebook.tasks import State
    State().set_done(SID_A, key, "Write e2e tests")
    assert board._suggest(board.get(state, card["id"]), [], state)["col"] == "done"
    board.move(state, card["id"], "done")
    assert board.get(state, card["id"])["done_at"]


def test_board_api_and_start_from_new(env, idx):
    from quirebook.web import create_app
    _summarised(idx)
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        v = c.get("/api/board").json()
        assert [col["key"] for col in v["columns"]] == ["backlog", "todo", "doing", "blocked", "done"]
        p = v["proposals"][0]
        card = c.post("/api/board/proposals/accept", headers=H,
                      json={"session_id": p["session_id"], "key": p["key"], "col": "todo"}).json()
        assert card["root"] == str(env.proj_a)
        st = c.get(f"/api/board/cards/{card['id']}/start").json()
        assert st["cwd"] == str(env.proj_a) and st["work_item"] == card["id"]
        new = c.post("/api/new", headers=H, json={"cwd": st["cwd"], "prompt": st["prompt"], "mode": "command",
                                                  "work_item": card["id"]}).json()
        v = c.get("/api/board").json()
        doing = v["columns"][2]["cards"]
        assert doing and doing[0]["sessions"] == [] and doing[0]["id"] == card["id"]   # session file not there yet
        from quirebook import board
        from quirebook.tasks import State
        assert board.links(State())[card["id"]] == [new["session_id"]]
        m = c.post("/api/board/cards", headers=H, json={"title": "Manual", "col": "blocked"}).json()
        assert c.post(f"/api/board/cards/{m['id']}/move", headers=H, json={"col": "zzz"}).status_code == 400
        assert c.post(f"/api/board/cards/{m['id']}", headers=H, json={"notes": "why"}).json()["notes"] == "why"
        assert c.post(f"/api/board/cards/{m['id']}/delete", headers=H).status_code == 200
        assert c.post("/api/board/cards/nope/move", headers=H, json={"col": "todo"}).status_code == 404


def test_team_settings_personal_limit_and_publish(env, idx):
    from quirebook import knowledge
    from quirebook.web import create_app
    root = str(env.proj_a)
    (env.proj_a / ".quirebook").mkdir()
    (env.proj_a / ".quirebook" / "project.json").write_text(json.dumps({"id": "p1", "name": "app"}))
    assert knowledge.team_settings(root) == {"share_policy": "review", "show_costs": False,
                                             "allow_transcripts": False,
                                             "storage": "folder", "wip_limit": 3}   # not a git repository
    # legacy flag
    (env.proj_a / ".quirebook" / "project.json").write_text(json.dumps({"id": "p1", "share": True}))
    assert knowledge.team_settings(root)["share_policy"] == "auto"
    knowledge.set_team_settings(root, share_policy="review")
    assert "share" not in json.loads((env.proj_a / ".quirebook" / "project.json").read_text())
    with pytest.raises(ValueError):
        knowledge.set_team_settings(root, share_policy="everything")
    # personal limit: stricter wins, never looser
    knowledge.set_personal_policy(root, "auto")
    assert knowledge.effective_policy(root) == "review"
    knowledge.set_personal_policy(root, "off")
    assert knowledge.effective_policy(root) == "off"
    knowledge.set_personal_policy(root, None)
    _summarised(idx)
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        k = c.get("/api/project/knowledge", params={"root": root}).json()
        assert k["effective"] == "review" and [x["session_id"] for x in k["to_review"]] == [SID_A]
        prev = c.get(f"/api/sessions/{SID_A}/card").json()
        assert prev["card"]["goal"] == "Working login" and "cost_usd" not in prev["card"]
        assert c.post(f"/api/sessions/{SID_A}/publish", headers=H, json={"published": True}).json()["written"] == [SID_A]
        card = json.loads((env.proj_a / ".quirebook" / "sessions" / f"{SID_A}.json").read_text())
        assert "cost_usd" not in card
        r = c.post("/api/project/team", headers=H, json={"root": root, "show_costs": True}).json()
        assert r["settings"]["show_costs"] and r["written"] == [SID_A]
        card = json.loads((env.proj_a / ".quirebook" / "sessions" / f"{SID_A}.json").read_text())
        assert card["cost_usd"] > 0
        assert c.post(f"/api/sessions/{SID_A}/publish", headers=H, json={"published": False}).json()["removed"] == [SID_A]
        assert c.post("/api/project/team", headers=H, json={"root": root, "share_policy": "x"}).status_code == 400
        r = c.post("/api/project/team", headers=H, json={"root": root, "personal": "off"}).json()
        assert r["effective"] == "off"
        assert c.post(f"/api/sessions/{SID_A}/publish", headers=H, json={"published": True}).status_code == 409
