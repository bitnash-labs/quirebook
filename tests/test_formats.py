"""Claude Code's session format: real sessions of several versions (anonymised, tests/fixtures)
must keep giving the same values, and nothing in a file may stop the reading.

New fixture:  python tests/fixtures/anonymize.py <session.jsonl>
then:         QUIREBOOK_UPDATE_FIXTURES=1 pytest tests/test_formats.py   (writes expected.json:
              check the diff, the values must make sense for that session)
"""
import json
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from quirebook import parser
from quirebook.meter import Meter

FIX = Path(__file__).parent / "fixtures"
SESSIONS = sorted((FIX / "sessions").glob("*.jsonl"))
EXPECTED = FIX / "expected.json"


def facts(path: Path) -> dict:
    s = parser.parse_session(path)
    kinds: dict[str, int] = {}
    for e in parser.timeline(path):
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    return {
        "version": s.version, "first_ts": s.first_ts, "last_ts": s.last_ts, "has_title": bool(s.ai_title or s.custom_title),
        "n_prompts": s.n_prompts, "n_assistant": s.n_assistant, "n_compactions": s.n_compactions,
        "tools": s.tools, "models": s.models, "files_edited": len(s.files_edited),
        "tokens": [s.tokens_in, s.tokens_out, s.tokens_cache_read, s.tokens_cache_write], "context_tokens": s.context_tokens,
        "cost_usd": round(s.cost_usd, 6), "cost_estimated": s.cost_estimated, "inherited_cost": round(s.inherited_cost, 6),
        "forked_from": len(s.forked_from), "started_by": bool(s.started_by),
        "fmt_records": s.fmt_records, "fmt_broken": s.fmt_broken, "fmt_unknown": s.fmt_unknown,
        "timeline": kinds,
    }


def test_fixtures_cover_several_versions():
    versions = {parser.parse_session(p).version for p in SESSIONS}
    assert len(SESSIONS) >= 5 and len(versions) >= 4
    assert max(versions, key=parser._version_key) == parser.TESTED_VERSION


@pytest.mark.parametrize("path", SESSIONS, ids=lambda p: p.stem[:8])
def test_fixture_reads_as_expected(path):
    got = facts(path)
    if os.environ.get("QUIREBOOK_UPDATE_FIXTURES"):
        exp = json.loads(EXPECTED.read_text()) if EXPECTED.exists() else {}
        exp[path.stem] = got
        EXPECTED.write_text(json.dumps(exp, indent=1, sort_keys=True) + "\n")
        pytest.skip("expected.json updated")
    # whatever the version, a real session is fully understood
    assert got["fmt_broken"] == 0 and got["fmt_unknown"] == {}
    assert got["n_prompts"] > 0 and got["n_assistant"] > 0 and got["has_title"] and got["timeline"].get("prompt")
    assert got == json.loads(EXPECTED.read_text())[path.stem]


def _mangle(rec: dict, rnd: random.Random) -> dict:
    """The same record with some field turned into something of another shape."""
    junk = [None, 7, "x", [], {}, [1, "a", None], {"text": 5}, True]
    targets = [("message",), ("message", "content"), ("message", "usage"), ("message", "model"), ("message", "id"),
               ("sessions",), ("timestamp",), ("cwd",), ("customTitle",), ("aiTitle",), ("totalCostUSD",),
               ("message", "usage", "input_tokens"), ("message", "usage", "cache_creation"), ("requestSessionId",)]
    path = rnd.choice(targets)
    d = rec
    for k in path[:-1]:
        if not isinstance(d.get(k), dict):
            return rec
        d = d[k]
    d[path[-1]] = rnd.choice(junk)
    if isinstance(rec.get("message"), dict) and isinstance(rec["message"].get("content"), list) and rnd.random() < 0.3:
        rec["message"]["content"].append(rnd.choice(junk + [{"type": "tool_use", "name": 3, "input": "x"},
                                                            {"type": "text", "text": None}]))
    return rec


@pytest.mark.parametrize("path", SESSIONS, ids=lambda p: p.stem[:8])
def test_nothing_in_a_file_stops_the_reading(path, tmp_path):
    rnd = random.Random(path.stem)                   # the same mangling at every run
    out = []
    for line in path.read_text().splitlines():
        rec = json.loads(line)
        out.append(json.dumps(_mangle(rec, rnd) if rnd.random() < 0.5 else rec))
        if rnd.random() < 0.02:
            out.append(rnd.choice(['{"type": "user", "message"', "[1, 2]", "null", '"text"', "{}", "\x00\x01"]))
    bad = tmp_path / path.name
    bad.write_text("\n".join(out) + '\n{"type":"assistant","message":{"id":"half')     # unfinished last line
    s = parser.parse_session(bad)
    parser.timeline(bad)
    Meter(bad).update()
    assert s.fmt_records > 0 and s.fmt_broken > 0
    assert s.fmt_broken < s.fmt_records                     # the rest is still read


def test_new_record_types_are_counted_not_errors(tmp_path):
    src = SESSIONS[0].read_text()
    p = tmp_path / "s.jsonl"
    p.write_text(src + '{"type":"brand-new-thing","x":1}\n' * 3)
    s = parser.parse_session(p)
    assert s.fmt_unknown == {"brand-new-thing": 3} and s.fmt_broken == 0


def _summary(n, **kw):
    ts = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    base = dict(session_id=f"s{n}", path="", project="p", last_ts=ts, fmt_records=100, n_prompts=3,
                n_assistant=10, version=parser.TESTED_VERSION)
    return parser.SessionSummary(**{**base, **kw})


def test_format_health():
    ok = parser.format_health([_summary(i) for i in range(5)])
    assert ok["ok"] and ok["sessions"] == 5 and ok["problems"] == []
    # unknown types alone: information, not a problem
    assert parser.format_health([_summary(0, fmt_unknown={"new": 40})])["ok"]
    # many unreadable records
    h = parser.format_health([_summary(i, fmt_broken=10) for i in range(3)])
    assert not h["ok"] and "could not be read" in h["problems"][0]
    # conversations no longer recognised, with a newer Claude Code
    h = parser.format_health([_summary(i, n_prompts=0, n_assistant=0, version="9.0.0") for i in range(3)]
                             + [_summary(9)])
    assert not h["ok"] and any("no conversation" in p for p in h["problems"])
    assert any("9.0.0 is newer" in p for p in h["problems"])
    # old sessions do not count
    old = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    assert parser.format_health([_summary(i, fmt_broken=50, last_ts=old) for i in range(3)])["ok"]


def test_doctor_and_api(env):
    from fastapi.testclient import TestClient
    from quirebook.web import create_app
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as c:
        h = c.get("/api/format-health").json()
    assert h["ok"] and h["tested_version"] == parser.TESTED_VERSION


@pytest.mark.parametrize("value, expected", [
    (200000, 200000), ("auto", None), ("200000", None), (True, None), (0, None)])
def test_compact_threshold_per_model_values(env, value, expected):
    """Issue #1: Claude Code writes "autoCompactWindow": "auto" per model; that is no threshold,
    and the terminal stats must not fail on it."""
    from quirebook import meter
    from quirebook.paths import claude_dir
    (claude_dir() / "settings.json").write_text(json.dumps(
        {"modelSettings": {"claude-fable-5-2": {"autoCompactWindow": value}}}))
    assert meter.compact_threshold("claude-fable-5-2") == expected
    assert meter.compact_threshold("claude-opus-5-5") is None       # other models: untouched


def test_compact_threshold_top_level(env):
    from quirebook import meter
    from quirebook.paths import claude_dir
    (claude_dir() / "settings.json").write_text(json.dumps({"autoCompactWindow": 150000}))
    assert meter.compact_threshold("claude-opus-5-5") == 150000
    (claude_dir() / "settings.json").write_text(json.dumps({"autoCompactWindow": "auto"}))
    assert meter.compact_threshold("claude-opus-5-5") is None
