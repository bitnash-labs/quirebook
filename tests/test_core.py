"""Reading sessions, index, basic actions, tasks, handoff, summaries, retention."""
import json
from pathlib import Path

import pytest

from conftest import SID_A, SID_B


# --- parser -------------------------------------------------------------------------------

def test_parser_counts_only_human_prompts_and_dedups_messages(env):
    from quirebook.parser import parse_session
    s = parse_session(env.path_a)
    assert s.n_prompts == 2                      # isMeta records don't count
    assert s.n_assistant == 2                    # same id on two lines = one message
    assert s.tokens_out == 200                   # usage counted once per message
    assert s.cwd == str(env.proj_a)
    assert s.files_edited == [str(env.proj_a / "auth.py")]
    assert s.title == f"AI title {SID_A[:4]}"
    assert s.cost_usd == 1.25
    assert s.tools == {"Edit": 2}


def test_parser_tolerates_truncated_last_line(env):
    from quirebook.parser import parse_session
    with open(env.path_a, "a") as f:
        f.write('{"type":"user","message":{"cont')          # session being written
    assert parse_session(env.path_a).n_prompts == 2


def test_custom_title_wins_over_ai_title(env):
    from quirebook import actions
    from quirebook.parser import parse_session
    actions.set_title(parse_session(env.path_a), "Il mio titolo")
    assert parse_session(env.path_a).title == "Il mio titolo"


def test_timeline_has_prompts_answers_tools(env):
    from quirebook.parser import timeline
    kinds = [e["kind"] for e in timeline(env.path_a)]
    assert kinds.count("prompt") == 2 and "answer" in kinds and "tool" in kinds


# --- paths --------------------------------------------------------------------------------

def test_encode_and_decode_dir(env):
    from quirebook.paths import encode_cwd
    from quirebook.projects import decode_dir
    weird = env.work / "my-app_v2"
    weird.mkdir()
    enc = encode_cwd(weird)
    assert "/" not in enc and "_" not in enc
    decode_dir.cache_clear()
    assert decode_dir(enc) == str(weird.resolve())


# --- index ----------------------------------------------------------------------------------

def test_index_refresh_is_incremental(env):
    from quirebook.index import Index
    i = Index()
    assert i.refresh()["new"] == 2
    assert i.refresh()["unchanged"] == 2
    with open(env.path_b, "a") as f:
        f.write(json.dumps({"type": "tag", "tag": "x", "sessionId": SID_B}) + "\n")
    assert i.refresh()["updated"] == 1
    env.path_b.unlink()
    assert i.refresh()["removed"] == 1


def test_find_by_prefix_and_search(idx):
    from quirebook.index import search
    assert idx.find(SID_A[:6]).session_id == SID_A
    with pytest.raises(LookupError):
        idx.find("zzzz")
    assert [s.session_id for s in search(idx.all(), "login")] == [SID_A]


# --- actions --------------------------------------------------------------------------------

def test_set_title_only_appends(env, idx):
    from quirebook import actions
    before = env.path_a.read_bytes()
    actions.set_title(idx.find(SID_A), "Nuovo")
    after = env.path_a.read_bytes()
    assert after.startswith(before)              # the file is never rewritten
    assert json.loads(after.splitlines()[-1]) == {"type": "custom-title", "customTitle": "Nuovo",
                                                  "sessionId": SID_A}


def test_append_adds_missing_newline(env, idx):
    from quirebook import actions
    env.path_a.write_bytes(env.path_a.read_bytes().rstrip(b"\n"))
    actions.set_tag(idx.find(SID_A), "lavoro")
    last_two = env.path_a.read_text().splitlines()[-2:]
    assert all(json.loads(l) for l in last_two)


def test_resume_blocked_on_copied_data(env):
    from quirebook import actions
    with pytest.raises(RuntimeError, match="QUIREBOOK_CLAUDE_DIR"):
        actions.require_real_data()


# --- tasks ----------------------------------------------------------------------------------

def test_manual_status_expires_when_session_moves_on():
    from quirebook.parser import SessionSummary
    from quirebook.tasks import effective_status
    s = SessionSummary("x", "p", "proj", last_ts="2026-12-01T10:00:00.000Z", ai_summary={"status": "in_progress"})
    manual = {"status": "completed", "status_at": "2026-12-02T09:00:00+00:00"}
    assert effective_status(s, manual) == ("completed", "manual")
    s.last_ts = "2026-12-03T10:00:00.000Z"
    assert effective_status(s, manual) == ("in_progress", "summary")


def test_items_done_and_links(env, idx):
    from quirebook.tasks import State, items
    s = idx.find(SID_A)
    s.ai_summary = {"next_steps": ["one", "two"], "open_questions": ["why?"]}
    st = State()
    its = items(s, set())
    assert [i["id"] for i in its] == ["1", "2", "q1"]
    st.set_done(SID_A, its[0]["key"], "one")
    assert [i["done"] for i in items(s, st.done_keys(SID_A))] == [True, False, False]
    st.add_link(SID_B, SID_A, "handoff")
    assert st.links_of(SID_A)["children"][0]["id"] == SID_B


# --- summaries and handoff (with the fake claude) ---------------------------------------------

def test_summarize_uses_fake_claude_without_persisting(env, idx):
    from quirebook import summarizer
    res = summarizer.summarize(idx.find(SID_A))
    assert res.data["status"] == "in_progress" and res.cost_usd == 0.001
    args = env.claude_calls()[-1]
    assert "-p" in args and "--no-session-persistence" in args and "--safe-mode" in args


def test_build_transcript_respects_budget():
    from quirebook.summarizer import build_transcript
    events = []
    for i in range(400):
        events.append({"kind": "prompt", "ts": "2026-12-01T10:00:00Z", "text": f"domanda {i} " + "x" * 200})
        events.append({"kind": "answer", "ts": "2026-12-01T10:00:00Z", "text": "y" * 3000})
    text = build_transcript(events, max_chars=20_000)
    assert len(text) <= 21_000 and "domanda 0" in text and "domanda 399" in text


def test_handoff_prompt_has_only_open_steps(env, idx):
    from quirebook import handoff
    from quirebook.tasks import State, items
    s = idx.find(SID_A)
    s.ai_summary = {"goal": "G", "summary": "S", "outcome": "O", "title": "T",
                    "next_steps": ["already done", "still to do"], "open_questions": []}
    st = State()
    st.set_done(SID_A, items(s, set())[0]["key"], "already done")
    prompt = handoff.build_prompt(s, st)
    assert "still to do" in prompt and "already done" not in prompt
    assert str(env.path_a) in prompt                 # path of the original transcript


# --- retention (cleanupPeriodDays) --------------------------------------------------------

def test_retention_writes_only_its_key_with_backup(env):
    from quirebook import retention
    settings = env.claude / "settings.json"
    settings.write_text(json.dumps({"model": "opus", "permissions": {"allow": ["Bash(ls)"]}}))
    retention.set_days(3650)
    data = json.loads(settings.read_text())
    assert data == {"model": "opus", "permissions": {"allow": ["Bash(ls)"]}, "cleanupPeriodDays": 3650}
    assert (env.claude / "settings.json.bak-quirebook").exists()
    with pytest.raises(ValueError):
        retention.set_days(0)


def test_retention_refuses_broken_json(env):
    from quirebook import retention
    settings = env.claude / "settings.json"
    settings.write_text("{rotto")
    with pytest.raises(ValueError, match="JSON"):
        retention.set_days(90)
    assert settings.read_text() == "{rotto"


# --- external terminal -------------------------------------------------------------------------

def test_launch_script_quotes_hostile_arguments(env):
    from quirebook import terminal
    p = terminal._script(str(env.proj_a), ["claude", "-n", "a'b; rm -rf /", "riga1\nriga2"])
    body = p.read_text()
    assert "'a'\"'\"'b; rm -rf /'" in body           # stays a single quoted argument
    assert body.splitlines()[1].startswith("cd ")


def test_legacy_italian_statuses_are_migrated(env):
    import json, sqlite3
    from quirebook.index import Index
    from quirebook.paths import cache_dir, data_dir
    from quirebook.tasks import State
    i = Index()
    i.db.execute("INSERT INTO summaries VALUES ('x', 1, 1, 'm', 0, 't', ?)", (json.dumps({"status": "in corso"}),))
    i.db.commit()
    st = State()
    st.db.execute("INSERT INTO session_state VALUES ('x', 'bloccata', 't', NULL)")
    st.db.commit()
    assert Index().get_summary("x")["data"]["status"] == "in_progress"
    assert State().get("x")["status"] == "blocked"