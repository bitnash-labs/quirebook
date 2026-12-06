"""Usage page: Claude Code's local caches, read defensively, never exposing secrets."""
import json
from datetime import date

from quirebook import claude_status as cs

CFG = {"cachedUsageUtilization": {"fetchedAtMs": 1796581585582, "utilization": {
           "five_hour": {"utilization": 7, "utilization_precise": 6.8, "resets_at": "2026-12-06T22:39:59+00:00"},
           "seven_day": {"utilization": 29, "resets_at": "2026-12-09T15:59:59+00:00"},
           "seven_day_opus": None, "something_new": {"utilization": 1}}},
       "oauthAccount": {"organizationType": "claude_pro", "emailAddress": "someone@example.com", "fullName": "X"},
       "installMethod": "native"}
STATS = {"lastComputedDate": "2026-12-05", "totalSessions": 31, "totalMessages": 100,
         "firstSessionDate": "2026-12-01T10:00:00Z",
         "dailyActivity": [{"date": d, "messageCount": n, "sessionCount": 1, "toolCallCount": 2}
                           for d, n in [("2026-12-01", 5), ("2026-12-02", 50), ("2026-12-04", 9), ("2026-12-05", 1)]],
         "modelUsage": {"claude-a": {"inputTokens": 1, "outputTokens": 2, "cacheReadInputTokens": 3, "cacheCreationInputTokens": 4},
                        "claude-b": {"inputTokens": 100, "outputTokens": 0}},
         "longestSession": {"sessionId": "abc", "duration": 3600000, "messageCount": 9}}


def test_plan_usage():
    p = cs.plan_usage(CFG)
    assert [l["key"] for l in p["limits"]] == ["five_hour", "seven_day"]
    assert p["limits"][0]["used_pct"] == 6.8 and p["plan"] == "Claude Pro"
    assert "example.com" not in json.dumps(p)
    assert cs.plan_usage({}) == {"limits": [], "as_of": None, "plan": None, "extra_usage": None}


def test_activity():
    a = cs.activity(STATS, today=date(2026, 12, 6))
    assert a["active_days"] == 4 and a["span_days"] == 6
    assert a["longest_streak"] == 2 and a["current_streak"] == 2
    assert a["busiest_day"] == "2026-12-02"
    assert a["favorite_model"] == "claude-b" and a["total_tokens"] == 110
    assert cs.activity({}, today=date(2026, 12, 6))["daily"] == []
    assert cs.activity({"dailyActivity": [{"bad": 1}], "modelUsage": {"x": 3}})["daily"] == []


def test_environment_hides_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "claude_dir", lambda: tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps(
        {"model": "opus", "env": {"API_KEY": "sk-1"}, "apiKeyHelper": "/x", "permissions": {"allow": []}}))
    e = cs.environment(CFG)
    assert e["model"] == "opus" and e["settings"]["env"] == "(hidden)" and e["settings"]["apiKeyHelper"] == "(hidden)"
    assert "sk-1" not in json.dumps(e) and e["settings"]["permissions"] == "1 entries"


def test_api(env):
    from fastapi.testclient import TestClient
    from quirebook.web import create_app
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        r = c.get("/api/claude-status", headers={"X-Quirebook": "1"})
        assert r.status_code == 200 and set(r.json()) == {"plan", "activity", "environment"}
        assert c.get("/api/claude-status/plan", headers={"X-Quirebook": "1"}).status_code == 200


def test_old_folders_are_renamed_once(tmp_path, monkeypatch):
    from quirebook import paths
    base = tmp_path / "share"
    (base / "claudebooksession" / "trash").mkdir(parents=True)
    (base / "claudebooksession" / "state.db").write_text("x")
    monkeypatch.setenv("XDG_DATA_HOME", str(base))
    monkeypatch.setattr(paths, "_old_server_running", lambda: True)
    assert paths.data_dir() == base / "claudebooksession"         # old server running: leave it
    monkeypatch.setattr(paths, "_old_server_running", lambda: False)
    assert paths.data_dir() == base / "quirebook"
    assert (base / "quirebook" / "state.db").read_text() == "x" and not (base / "claudebooksession").exists()
    assert paths.data_dir() == base / "quirebook"
    # the short-lived "quire" name is migrated too
    cfg = tmp_path / "cfg"; (cfg / "quire").mkdir(parents=True); (cfg / "quire" / "remote.json").write_text("{}")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    assert paths.config_dir() == cfg / "quirebook" and (cfg / "quirebook" / "remote.json").exists()
