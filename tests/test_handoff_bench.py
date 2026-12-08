"""qb costs --handoff: the estimate of what handing off would have saved."""
from pathlib import Path

import pytest

from quirebook import handoff_bench as hb, pricing
from quirebook.parser import SessionSummary

MODEL = "claude-opus-5-5"
FIX = Path(__file__).parent / "fixtures" / "sessions"


def turn(ctx, *, write=2_000, out=500, after_compaction=False):
    """An answer that reads `ctx - write` from the cache and writes `write` new tokens."""
    return {"model": MODEL, "ctx": ctx, "after_compaction": after_compaction, "ts": None,
            "usage": {"input_tokens": 0, "cache_read_input_tokens": ctx - write,
                      "cache_creation_input_tokens": write, "output_tokens": out}}


def summary(cost=0.01):
    return SessionSummary(session_id="s1", path="/x/s1.jsonl", project="p", ai_title="T",
                          ai_summary={"cost_usd": cost} if cost is not None else None)


def test_lighter_takes_from_reads_then_writes():
    u = {"input_tokens": 10, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 50, "output_tokens": 7}
    assert hb._lighter(u, 120) == {"input_tokens": 10, "cache_read_input_tokens": 0,
                                   "cache_creation_input_tokens": 30, "output_tokens": 7}
    assert hb._lighter(u, 1000)["input_tokens"] == 0                   # never below zero


def test_simulate_hands_off_whenever_the_threshold_is_passed():
    turns = [turn(40_000)] + [turn(c) for c in range(42_000, 400_001, 2_000)]
    r = hb.simulate(summary(), handoff_tokens=1_000, at=200_000, turns=turns, base=40_000)
    # first at 200k; the new one starts at 41k (159k lighter) → past 200k again when the real one is at 359k
    assert r["context_at_handoff"] == 200_000 and r["new_session_context"] == 41_000
    assert r["handoffs"] == 2 and r["summary_usd"] == pytest.approx(0.02)
    after = [t for t in turns if t["ctx"] > 200_000 and t["ctx"] != 360_000]
    assert r["answers_after"] == len(after)
    assert 0 < r["with_handoff_usd"] < r["actual_usd"] and r["saving_usd"] > 0
    # nothing before the first handoff is counted, and outputs are paid the same
    paid = sum(pricing.cost(MODEL, t["usage"]) for t in after)
    assert r["actual_usd"] == pytest.approx(paid, abs=1e-3)
    assert r["rereading_breakeven"] > 0


def test_simulate_edge_cases():
    assert hb.simulate(summary(), 1_000, 200_000, [turn(40_000), turn(150_000)], 40_000) is None   # never got there
    # handing off right before the end: the summary and the new start cost more than they save
    r = hb.simulate(summary(cost=0.5), 1_000, 200_000, [turn(40_000), turn(200_000), turn(210_000)], 40_000)
    assert r["handoffs"] == 1 and r["answers_after"] == 1 and r["saving_usd"] < 0 and r["rereading_breakeven"] == 0
    # no recorded summary: estimated from the size of the context
    r = hb.simulate(summary(cost=None), 1_000, 200_000, [turn(40_000), turn(200_000), turn(220_000)], 40_000)
    assert r["summary_estimated"] and r["summary_usd"] > 0
    # a compaction: Claude Code restarted by itself, so does the simulated session (no drop after it)
    turns = [turn(40_000), turn(200_000), turn(230_000), turn(60_000, after_compaction=True), turn(80_000)]
    r = hb.simulate(summary(), 1_000, 200_000, turns, 40_000)
    after = [t for t in turns[3:]]
    assert r["handoffs"] == 1 and r["answers_after"] == 3
    same = sum(pricing.cost(MODEL, t["usage"]) for t in after)
    lighter = pricing.cost(MODEL, hb._lighter(turns[2]["usage"], 200_000 - 41_000))
    assert r["with_handoff_usd"] == pytest.approx(lighter + same + 0.01 + 41_000 * 4.0 * 1.25 / 1e6, abs=1e-4)


def test_answers_read_from_real_sessions():
    from quirebook.parser import parse_session
    for p in sorted(FIX.glob("*.jsonl")):
        s = parse_session(p)
        a = hb.answers(p, s.session_id)
        assert a and all(t["ctx"] > 0 for t in a) and len(a) <= s.n_assistant
        if s.inherited_cost:                     # a fork: the copied answers are not its own
            assert len(a) < s.n_assistant


def test_cli_and_measured_handoffs(env, capsys):
    from quirebook import cli
    cli.main(["costs", "--handoff"])
    assert "No session passed 200k" in capsys.readouterr().out          # the test sessions are tiny
    with pytest.raises(SystemExit):
        cli.main(["costs", "--handoff", "--at", "5"])
    from quirebook.index import Index
    from quirebook.tasks import State
    from tests.conftest import SID_A, SID_B
    st = State()
    st.add_link(SID_B, SID_A, "handoff")
    m = hb.measured(Index().all(), st.all_links())
    assert len(m) == 1 and m[0]["parent"] == SID_A and m[0]["child"] == SID_B and m[0]["child_first_context"]
