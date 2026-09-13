"""Cold-model handling in the agent service: warm-up, streamed status, timeouts."""
import json

import pytest
from fastapi.testclient import TestClient

import server
from fakes import SlowChatModel, happy_script
from graph import LOCAL_TOOLS

BODY = {"message": "My laptop won't power on after the update"}


@pytest.fixture(autouse=True)
def fast_heartbeat(monkeypatch):
    monkeypatch.setattr(server, "HEARTBEAT_SECONDS", 0.05)


def stream_events(client) -> list[dict]:
    events = []
    with client.stream("POST", "/api/run/stream", json=BODY) as res:
        assert res.status_code == 200
        for line in res.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def phases(events) -> list[str]:
    out = []
    for e in events:
        if e["type"] == "status":
            label = e["phase"] + (f":{e['tool']}" if e.get("tool") else "")
            if not out or out[-1] != label:
                out.append(label)
    return out


def test_cold_first_request_streams_progress():
    model = SlowChatModel(responses=happy_script(), warmup_delay=0.4)
    app = server.create_app(model=model, tools=LOCAL_TOOLS, warm_up=True)
    with TestClient(app) as client:
        assert client.get("/api/health").json()["model_status"]["state"] == "loading"
        events = stream_events(client)
        health = client.get("/api/health").json()["model_status"]

    assert phases(events) == [
        "queued",
        "loading_model",
        "thinking",
        "calling_tool:context_store",
        "thinking",
        "calling_tool:search",
        "thinking",
        "done",
    ]
    elapsed = [e["elapsed"] for e in events if e["type"] == "status"]
    assert elapsed == sorted(elapsed)
    # Heartbeats repeat loading_model while the warm-up runs.
    assert sum(1 for e in events if e.get("phase") == "loading_model") >= 2
    assert events[-1]["type"] == "done"
    assert events[-1]["agent_done"] is True
    assert health["state"] == "ready"
    assert health["load_seconds"] >= 0.3


def test_warm_model_skips_loading_phase():
    model = SlowChatModel(responses=happy_script())
    app = server.create_app(model=model, tools=LOCAL_TOOLS, warm_up=False)
    with TestClient(app) as client:
        events = stream_events(client)
    assert "loading_model" not in phases(events)
    assert events[-1]["type"] == "done"


def test_model_still_loading_has_its_own_error(monkeypatch):
    monkeypatch.setenv("MODEL_LOAD_TIMEOUT", "0.2")
    model = SlowChatModel(responses=happy_script(), warmup_delay=5)
    app = server.create_app(model=model, tools=LOCAL_TOOLS, warm_up=True)
    with TestClient(app) as client:
        events = stream_events(client)
        health = client.get("/api/health").json()["model_status"]
    error = events[-1]
    assert error["type"] == "error"
    assert error["code"] == "model_loading"
    assert "still loading" in error["detail"]
    assert health["state"] == "unavailable"


def test_model_not_responding_has_its_own_error(monkeypatch):
    monkeypatch.setenv("LLM_CALL_TIMEOUT", "0.2")
    # Loaded fine, then the first agent call hangs.
    model = SlowChatModel(responses=happy_script(), call_delays=[5])
    app = server.create_app(model=model, tools=LOCAL_TOOLS, warm_up=True)
    with TestClient(app) as client:
        events = stream_events(client)
    error = events[-1]
    assert error["type"] == "error"
    assert error["code"] == "model_not_responding"
    assert "did not respond" in error["detail"]
    assert "thinking" in phases(events)


def test_unreachable_model_is_reported():
    model = SlowChatModel(responses=happy_script(), warmup_error="connection refused")
    app = server.create_app(model=model, tools=LOCAL_TOOLS, warm_up=True)
    with TestClient(app) as client:
        events = stream_events(client)
        res = client.post("/api/run", json=BODY)
    assert events[-1]["code"] == "model_unavailable"
    assert "connection refused" in events[-1]["detail"]
    assert res.status_code == 503


def test_blocking_run_waits_for_warm_up():
    model = SlowChatModel(responses=happy_script(), warmup_delay=0.2)
    app = server.create_app(model=model, tools=LOCAL_TOOLS, warm_up=True)
    with TestClient(app) as client:
        res = client.post("/api/run", json=BODY)
    assert res.status_code == 200
    assert res.json()["agent_done"] is True
