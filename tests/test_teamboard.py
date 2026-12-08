"""T3: the team board, synced between two clones through a bare origin."""
import json

import pytest

from tests.test_gitsync import as_machine, git, repos  # noqa: F401  (fixture)


def machine(monkeypatch, tmp_path, name):
    from quirebook import board, knowledge
    knowledge.person.cache_clear()
    st = as_machine(monkeypatch, tmp_path, name)
    board.init(st)
    return st


def sync(root, st):
    from quirebook import knowledge
    res = knowledge.sync_network(str(root), [], st, [])
    assert res["ok"], res
    return res


def team_files(origin):
    import subprocess
    r = subprocess.run(["git", "-C", str(origin), "ls-tree", "-r", "--name-only", "quirebook"],
                       capture_output=True, text=True)
    return [p for p in r.stdout.splitlines() if p.startswith("board/")]


def test_team_cards_claims_and_deletions(env, repos, tmp_path, monkeypatch):
    from quirebook import board, knowledge, teamboard
    a, b, origin = repos
    ra, rb = str(a), str(b)

    # Alice: with the "review" rule a new card is personal until she puts it on the team board
    st_a = machine(monkeypatch, tmp_path, "laptop")
    alice = teamboard.me(ra)
    assert alice["name"] == "Alice" and alice["id"].startswith("p-") and "alice" not in alice["id"]
    assert not teamboard.default_team(ra)
    it = board.add(st_a, "Migrate the database", root=ra, notes="token: abcd1234secret", author=alice)
    knowledge.approve_push(a)
    sync(a, st_a)
    assert team_files(origin) == []                       # personal: nothing left the machine
    it = teamboard.set_team(st_a, it["id"], True)
    sync(a, st_a)
    assert team_files(origin) == [f"board/{it['id']}.json"]
    shared = json.loads(git(origin, "show", f"quirebook:board/{it['id']}.json"))
    assert shared["title"] == "Migrate the database" and "abcd1234secret" not in shared["notes"]
    assert shared["author"] == {"id": alice["id"], "name": "Alice"} and shared["assignee"] is None
    assert "root" not in shared and "cost_usd" not in shared

    # Bob: sees it, takes it, moves it to in progress
    st_b = machine(monkeypatch, tmp_path, "office")
    bob = teamboard.me(rb)
    assert bob["id"] != alice["id"]
    knowledge.approve_push(b)
    assert sync(b, st_b)["board"]["received"] == 1
    got = board.get(st_b, it["id"])
    assert got["team"] and got["root"] == rb and got["author_name"] == "Alice"
    teamboard.assign(st_b, it["id"], bob)
    board.move(st_b, it["id"], "doing", by=bob)
    sync(b, st_b)

    # Alice: sees Bob's claim; taking it needs force; WIP counts Bob's card
    st_a = machine(monkeypatch, tmp_path, "laptop")
    sync(a, st_a)
    got = board.get(st_a, it["id"])
    assert got["assignee_name"] == "Bob" and got["col"] == "doing" and got["updated_by_name"] == "Bob"
    with pytest.raises(teamboard.Taken):
        teamboard.assign(st_a, it["id"], alice)
    assert teamboard.wip(st_a, ra, bob["id"]) == {"count": 1, "limit": 3}

    # both change the card before syncing: the most recent change wins
    st_b = machine(monkeypatch, tmp_path, "office")
    board.update(st_b, it["id"], title="Migrate the DB (Bob)", by=bob)
    st_a = machine(monkeypatch, tmp_path, "laptop")
    board.update(st_a, it["id"], title="Migrate the DB (Alice, later)", by=alice)
    sync(a, st_a)
    st_b = machine(monkeypatch, tmp_path, "office")
    sync(b, st_b)
    assert board.get(st_b, it["id"])["title"] == "Migrate the DB (Alice, later)"
    assert json.loads(git(origin, "show", f"quirebook:board/{it['id']}.json"))["title"] == "Migrate the DB (Alice, later)"

    # Bob deletes it: gone for Alice too, a marker stays on the branch
    board.remove(st_b, it["id"], by=bob)
    sync(b, st_b)
    st_a = machine(monkeypatch, tmp_path, "laptop")
    sync(a, st_a)
    with pytest.raises(LookupError):
        board.get(st_a, it["id"])
    assert json.loads(git(origin, "show", f"quirebook:board/{it['id']}.json"))["deleted"] is True
    # the code branch is untouched
    assert git(a, "status", "--porcelain") == "" and git(a, "branch", "--show-current") == "main"


def test_wip_limit_and_policies(env, repos, tmp_path, monkeypatch):
    from quirebook import board, knowledge, teamboard
    a, b, origin = repos
    ra = str(a)
    st = machine(monkeypatch, tmp_path, "laptop")
    me = teamboard.me(ra)
    knowledge.set_team_settings(a, share_policy="auto", wip_limit=2)
    assert teamboard.default_team(ra)
    ids = [board.add(st, f"Task {i}", root=ra, team=True, author=me)["id"] for i in range(3)]
    for i in ids[:2]:
        teamboard.assign(st, i, me)
        assert teamboard.wip_warning(st, i, "doing") is None
        board.move(st, i, "doing", by=me)
    teamboard.assign(st, ids[2], me)
    assert "team limit: 2" in teamboard.wip_warning(st, ids[2], "doing")
    assert teamboard.wip_warning(st, ids[0], "doing") is None          # already in progress
    knowledge.set_team_settings(a, wip_limit=0)
    assert teamboard.wip_warning(st, ids[2], "doing") is None
    with pytest.raises(ValueError):
        knowledge.set_team_settings(a, wip_limit=-1)

    # a team card cannot change project, and personal cards cannot be team cards without one
    with pytest.raises(ValueError):
        board.update(st, ids[0], root=str(b))
    with pytest.raises(ValueError):
        board.add(st, "No project", team=True)

    # off the team board: the others get a deletion marker, the card stays here as personal
    sync_ok = knowledge.sync_project(ra, [], st, [])
    assert sync_ok["board"]["sent"] == 3
    mine = teamboard.set_team(st, ids[0], False)
    assert not mine["team"] and mine["title"] == "Task 0"
    knowledge.sync_project(ra, [], st, [])
    from quirebook import gitsync
    raw = gitsync.read_files(a)
    assert json.loads(raw[f"board/{ids[0]}.json"])["deleted"] is True

    # sharing off: nothing more is written or read
    knowledge.set_team_settings(a, share_policy="off")
    board.update(st, ids[1], title="Changed", by=me)
    assert knowledge.sync_project(ra, [], st, [])["board"] == {"received": 0, "sent": 0}
    with pytest.raises(ValueError):
        teamboard.set_team(st, mine["id"], True)


def test_untrusted_board_cards_are_sanitized():
    from quirebook import safe
    assert safe.board_card({"id": "../../x", "title": "t", "updated_at": "2026"}) is None
    assert safe.board_card({"id": "abcdef1234", "updated_at": "2026"}) is None           # no title
    c = safe.board_card({"id": "abcdef1234", "title": "<b>x</b>" * 100, "col": "evil", "updated_at": "2026",
                         "assignee": {"id": "p-1", "name": {"x": 1}}, "sessions": ["ok-session-1", "../bad", 3]})
    assert c["col"] == "backlog" and len(c["title"]) == 300 and c["assignee"] == {"id": "p-1", "name": None}
    assert c["sessions"] == ["ok-session-1"]
    assert safe.board_card({"id": "abcdef1234", "deleted": True, "updated_at": "2026"})["deleted"]


def test_board_api_claim_and_wip(env, repos, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from quirebook import knowledge, teamboard
    from quirebook.web import create_app
    a, b, origin = repos
    knowledge.person.cache_clear()
    knowledge.set_team_settings(a, share_policy="auto", wip_limit=1)
    c = TestClient(create_app(), base_url="http://127.0.0.1:8765", headers={"X-Quirebook": "1"})
    x = c.post("/api/board/cards", json={"title": "One", "root": str(a)}).json()
    y = c.post("/api/board/cards", json={"title": "Two", "root": str(a)}).json()
    assert x["team"] == 1 and x["author_name"] == "Alice"
    assert c.post(f"/api/board/cards/{x['id']}/claim", json={}).json()["assignee_name"] == "Alice"
    assert c.post(f"/api/board/cards/{x['id']}/move", json={"col": "doing"}).status_code == 200
    c.post(f"/api/board/cards/{y['id']}/claim", json={})
    r = c.post(f"/api/board/cards/{y['id']}/move", json={"col": "doing"})
    assert r.status_code == 409 and "limit" in r.json()["detail"]["ask"] and r.json()["detail"]["flag"] == "over_wip"
    assert c.post(f"/api/board/cards/{y['id']}/move", json={"col": "doing", "over_wip": True}).status_code == 200
    # give it to someone else (dropped in their lane)
    bob = {"id": "p-bob", "name": "Bob"}
    r = c.post(f"/api/board/cards/{y['id']}/move", json={"col": "doing", "assign": True, "assignee": bob})
    assert r.status_code == 200 and r.json()["assignee_name"] == "Bob"
    r = c.post(f"/api/board/cards/{y['id']}/claim", json={})
    assert r.status_code == 409 and "Bob" in r.json()["detail"]["ask"] and r.json()["detail"]["flag"] == "force"
    # taking Bob's card does not also skip the limit: that is asked on its own
    r = c.post(f"/api/board/cards/{y['id']}/claim", json={"force": True})
    assert r.status_code == 409 and r.json()["detail"]["flag"] == "over_wip"
    r = c.post(f"/api/board/cards/{y['id']}/claim", json={"force": True, "over_wip": True})
    assert r.status_code == 200 and r.json()["assignee_name"] == "Alice"
    r = c.post(f"/api/board/cards/{y['id']}/move", json={"col": "todo", "assign": True, "assignee": bob})
    assert r.status_code == 200                       # it was mine: giving it away is not asked
    v = c.get("/api/board").json()
    cards = {k["id"]: k for col in v["columns"] for k in col["cards"]}
    assert cards[x["id"]]["mine"] and cards[y["id"]]["taken_by_other"]
    assert v["people"] == [bob] and v["team_limits"][str(a)] == 1
    assert teamboard.me(str(a))["id"] in v["me"]["ids"]
