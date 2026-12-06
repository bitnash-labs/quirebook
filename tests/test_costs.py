"""Context and cost optimisation."""
from conftest import SID_A, SID_B


def _groups(idx):
    from quirebook import projects
    return projects.group(idx.all())


def test_overview_totals_and_projects(env, idx):
    from quirebook import costs
    o = costs.overview(idx.all(), _groups(idx))
    assert o["total_usd"] == 2.5 and o["sessions"] == 2
    assert {p["name"] for p in o["projects"]} == {"app", "lib"}
    assert 0 < o["cache_ratio"] < 1


def test_fixed_weight_counts_claude_md_and_memory_index_only(env, idx):
    from quirebook import costs
    from quirebook.paths import encode_cwd
    (env.proj_a / "CLAUDE.md").write_text("x" * 3500)                    # ~1000 tokens
    mem = env.claude / "projects" / encode_cwd(env.proj_a) / "memory"
    mem.mkdir()
    (mem / "MEMORY.md").write_text("y" * 700)                            # ~200 tokens, always included
    (mem / "dettaglio.md").write_text("z" * 35000)                       # read only on request
    fw = costs.fixed_weight(str(env.proj_a), {str(env.proj_a)})
    assert fw["tokens"] == 1200


def test_advice_big_context_heavy_claude_md_and_home(env, idx, monkeypatch):
    from quirebook import costs
    ss = idx.all()
    a = next(s for s in ss if s.session_id == SID_A)
    b = next(s for s in ss if s.session_id == SID_B)
    a.context_tokens = 450_000
    b.cwd, b.cost_usd = str(env.tmp), 40.0                               # HOME = tmp in tests
    (env.proj_a / "CLAUDE.md").write_text("x" * 12_000)
    tips = costs.advice(ss, _groups(idx), {SID_A: "in_progress", SID_B: None})
    kinds = [t["kind"] for t in tips]
    assert kinds[0] == "handoff" and "claude-md" in kinds and "home" in kinds


def test_no_handoff_advice_for_completed_sessions(env, idx):
    from quirebook import costs
    ss = idx.all()
    for s in ss:
        s.context_tokens = 450_000
    tips = costs.advice(ss, _groups(idx), {SID_A: "completed", SID_B: None})
    assert not [t for t in tips if t["kind"] == "handoff"]


def test_costs_api(env):
    from fastapi.testclient import TestClient
    from quirebook.web import create_app
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        r = c.get("/api/costs").json()
        assert r["total_usd"] == 2.5 and "advice" in r


def test_pricing_counts_each_token_kind():
    from quirebook import pricing
    u = {"input_tokens": 1_000_000, "output_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000,
         "cache_creation_input_tokens": 2_000_000,
         "cache_creation": {"ephemeral_5m_input_tokens": 1_000_000, "ephemeral_1h_input_tokens": 1_000_000}}
    # opus 5.5: 4 input + 20 output + 0.20 read + 5 (5m) + 8 (1h)
    assert round(pricing.cost("claude-opus-5-5", u), 2) == 37.20
    assert pricing.cost("<synthetic>", u) is None
    assert round(pricing.cost("claude-opus-5-5", {**u, "speed": "fast"}), 2) == 74.40


def test_open_session_gets_estimated_cost(env):
    import json
    from quirebook.parser import parse_session
    lines = [l for l in env.path_a.read_text().splitlines() if '"cost-state"' not in l]
    lines = [l.replace('"claude-test"', '"claude-opus-5-5"') for l in lines]
    env.path_a.write_text("\n".join(lines) + "\n")
    s = parse_session(env.path_a)
    assert s.cost_estimated and s.cost_usd > 0


def test_meter_is_incremental(env):
    import json
    from quirebook.meter import Meter
    env.path_a.write_text(env.path_a.read_text().replace('"claude-test"', '"claude-opus-5-5"'))
    m = Meter(env.path_a).update()
    before = m.totals()
    assert before["turns"] == 2 and m.context == 1510
    with open(env.path_a, "a") as f:
        f.write(json.dumps({"type": "assistant", "message": {"id": "msg_nuovo", "model": "claude-opus-5-5",
            "content": [], "usage": {"input_tokens": 5, "output_tokens": 50, "cache_read_input_tokens": 2000}}}) + "\n")
        f.write('{"type":"assistant","message":{"id":"msg_a_meta')          # incomplete line
    m.update()
    assert m.totals()["turns"] == 3 and m.context == 2005 and m.cost > before["cost"]


def test_fork_inherited_responses_are_not_counted(env):
    import json
    from quirebook.meter import Meter
    from quirebook.parser import parse_session
    from conftest import SID_A, SID_B
    # SID_A's file becomes a fork of SID_B: the existing responses appear as made by SID_B
    lines = []
    for l in env.path_a.read_text().splitlines():
        d = json.loads(l)
        if d.get("type") == "cost-state":
            continue
        if d.get("type") == "assistant":
            d["requestSessionId"] = SID_B
            d["message"]["model"] = "claude-opus-5-5"
        lines.append(json.dumps(d))
    lines.insert(0, json.dumps({"type": "derived-from", "sessionId": SID_A,
                                "sessions": [{"id": SID_B, "via": "fork"}]}))
    lines.append(json.dumps({"type": "assistant", "sessionId": SID_A, "message": {"id": "msg_mio",
        "model": "claude-opus-5-5", "content": [], "usage": {"input_tokens": 1000, "output_tokens": 1000}}}))
    env.path_a.write_text("\n".join(lines) + "\n")
    s = parse_session(env.path_a)
    assert s.forked_from == [SID_B] and s.inherited_cost > 0
    assert round(s.cost_usd, 6) == round((1000 * 4 + 1000 * 20) / 1e6, 6)   # only its own response
    m = Meter(env.path_a).update()
    assert m.turns == 1 and round(m.cost, 6) == round(s.cost_usd, 6) and m.inherited_cost > 0