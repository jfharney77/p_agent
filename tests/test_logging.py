"""Structured run logs: every entry tagged, full redacted prompts, and a run
reconstructable from the log alone with scripts/replay.py."""
import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import server
from agent_logging import log_file_path, purge_subject
from fakes import ARGS, ScriptedChatModel, SlowChatModel, happy_script
from graph import LOCAL_TOOLS
from profile_store import ProfileStore, subject_id

_REPLAY = Path(__file__).resolve().parent.parent / "scripts" / "replay.py"
_spec = importlib.util.spec_from_file_location("replay", _REPLAY)
replay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(replay)

MESSAGE = "My laptop won't power on after the update"


def run_stream(client, service_tag="ABC1234") -> tuple[str, list[dict]]:
    events = []
    body = {"message": MESSAGE, **ARGS, "service_tag": service_tag}
    with client.stream("POST", "/api/run/stream", json=body) as res:
        for line in res.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events[0]["run_id"], events


@pytest.fixture
def client(tmp_path):
    app = server.create_app(
        model=ScriptedChatModel(responses=happy_script()), tools=LOCAL_TOOLS,
        warm_up=False, profile_store=ProfileStore(tmp_path),
    )
    with TestClient(app) as c:
        yield c


def entries_for(run_id):
    return replay.load_run(run_id, log_file_path())


def test_every_entry_is_structured_and_tagged(client):
    run_id, _ = run_stream(client)
    entries = entries_for(run_id)
    assert entries[0]["event"] == "run_start"
    assert entries[-1]["event"] == "run_end"
    assert [e["seq"] for e in entries] == list(range(1, len(entries) + 1))
    subject = subject_id("ABC1234")
    for e in entries:
        assert e["run_id"] == run_id
        assert e["subject"] == subject
        assert e["ts"] and e["level"] and e["event"]
    graph_events = [e for e in entries if e["event"] in ("llm_call", "tool_call", "tools_done", "route", "action")]
    assert graph_events
    for e in graph_events:
        assert e["node"] in ("agent", "tools", "action")
        assert isinstance(e["step"], int)
    steps = [e["step"] for e in graph_events]
    assert steps == sorted(steps)


def test_llm_calls_record_full_prompt_and_response_redacted(client):
    run_id, events = run_stream(client)
    entries = entries_for(run_id)
    calls = [e for e in entries if e["event"] == "llm_call"]
    assert len(calls) == 3
    final = calls[-1]["data"]
    roles = [m["role"] for m in final["prompt"]]
    assert roles[0] == "system" and roles[1] == "human"
    assert roles.count("tool") == 2
    assert final["prompt"][1]["content"] == MESSAGE
    assert final["response"]["content"] == "Here is your personalized answer."
    context_msg = next(m for m in final["prompt"] if m.get("tool_name") == "context_store")
    # Full tool output is kept, with profile values and the service tag masked.
    assert "Journey so far" in context_msg["content"]
    assert "preferred_channel: [redacted]" in context_msg["content"]
    assert "preferred_channel: chat" not in context_msg["content"]
    raw = json.dumps(entries)
    assert "ABC1234" not in raw
    assert "ProSupport, expires 2027-03-02" not in raw.split("FAKE SEARCH")[0]
    # Console messages carry no customer content.
    for e in entries:
        assert MESSAGE not in e["message"]


def test_replay_reconstructs_the_run_from_the_log_alone(client):
    run_id, events = run_stream(client)
    done = events[-1]
    entries = entries_for(run_id)

    text = replay.render(entries)
    order = [
        "Run " + run_id,
        f"Customer message: {MESSAGE}",
        "[step 1 agent] llm_call",
        "-> context_store(",
        "[step 1 agent] route: agent -> tools",
        "[step 2 tools] context_store(",
        "result (",
        "-> search(",
        "[step 4 tools] search(",
        "[step 5 action] action:",
        "Here is your personalized answer.",
        "END after",
        "Final response:",
    ]
    positions = [text.index(marker) for marker in order]
    assert positions == sorted(positions)

    state = replay.to_state_json(entries, "qwen2.5")
    assert state["context_window_tokens"] == 32_768
    # System prompt + the exact transcript the UI received.
    assert [m["role"] for m in state["messages"][1:]] == [
        {"user": "human", "assistant": "ai", "tool": "tool"}[m["role"]] for m in done["transcript"]
    ]


def test_replay_cli(client, tmp_path, capsys):
    run_id, _ = run_stream(client)
    assert replay.main([run_id, "--log", str(log_file_path())]) == 0
    assert f"Run {run_id}" in capsys.readouterr().out
    assert replay.main(["--list", "--log", str(log_file_path())]) == 0
    assert run_id in capsys.readouterr().out
    out = tmp_path / "state.json"
    assert replay.main([run_id, "--log", str(log_file_path()), "--state-json", str(out)]) == 0
    assert json.loads(out.read_text())["messages"][0]["role"] == "system"
    assert replay.main(["nope", "--log", str(log_file_path())]) == 1


def test_failed_run_is_reconstructable(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_CALL_TIMEOUT", "0.2")
    model = SlowChatModel(responses=happy_script(), call_delays=[0, 5])
    app = server.create_app(model=model, tools=LOCAL_TOOLS, warm_up=False, profile_store=ProfileStore(tmp_path))
    with TestClient(app) as c:
        run_id, events = run_stream(c)
    assert events[-1]["code"] == "model_not_responding"
    entries = entries_for(run_id)
    kinds = [e["event"] for e in entries]
    assert "llm_timeout" in kinds and kinds[-1] == "run_error"
    text = replay.render(entries)
    assert "llm_timeout" in text and "FAILED" in text


def test_replay_reads_rotated_files_in_order(tmp_path):
    base = tmp_path / "agent.jsonl"
    older = {"run_id": "r1", "seq": 1, "ts": "2026-09-01T00:00:00+00:00", "event": "run_start",
             "message": "", "data": {}}
    newer = {"run_id": "r1", "seq": 2, "ts": "2026-09-01T00:00:01+00:00", "event": "run_end", "message": "",
             "data": {"elapsed": 1.0, "agent_done": True, "counters": {}, "response": "ok"}}
    (tmp_path / "agent.jsonl.1").write_text(json.dumps(older) + "\n")
    base.write_text(json.dumps(newer) + "\n")
    assert [e["event"] for e in replay.load_run("r1", base)] == ["run_start", "run_end"]


def test_profile_deletion_purges_that_customers_log_entries(client):
    mine, _ = run_stream(client, "ABC1234")
    other, _ = run_stream(client, "XYZ9876")
    assert entries_for(mine) and entries_for(other)
    res = client.delete("/api/profile/ABC1234").json()
    assert res["log_entries_removed"] >= 10
    assert entries_for(mine) == []
    assert entries_for(other)
    # Logging keeps working after the file was rewritten.
    again, _ = run_stream(client, "XYZ9876")
    assert entries_for(again)


def test_purge_subject_covers_rotated_files(tmp_path, monkeypatch):
    rotated = log_file_path().with_name(log_file_path().name + ".1")
    rotated.write_text(
        json.dumps({"subject": "gone", "run_id": "x"}) + "\n" + json.dumps({"subject": "kept", "run_id": "y"}) + "\n"
    )
    try:
        assert purge_subject("gone") == 1
        assert "gone" not in rotated.read_text()
        assert "kept" in rotated.read_text()
    finally:
        rotated.unlink()
