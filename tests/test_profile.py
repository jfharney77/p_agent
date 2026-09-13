"""What the agent retains about a customer: inspection, per-field removal,
full deletion, and retention, end to end through the API."""
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import server
from fakes import ARGS, ScriptedChatModel, happy_script
from graph import LOCAL_TOOLS
from profile_store import ProfileStore, drop_fields, parse_profile_fields
from tools import InvalidToolArgs, context_store_blob

CONTEXT = context_store_blob(**ARGS)


def test_parse_profile_fields_reads_only_profile_sections():
    fields = parse_profile_fields(CONTEXT)
    assert fields["preferred_channel"] == "chat"
    assert fields["repeat_contact_risk"] == "medium-high"
    assert len(fields) == 13
    # Journey lines and headers are not profile fields.
    assert not any(name.startswith("journey") for name in fields)


def test_drop_fields_removes_only_named_lines():
    out = drop_fields(CONTEXT, {"preferred_channel", "csat_last_survey"})
    assert "preferred_channel" not in out
    assert "csat_last_survey" not in out
    assert "customer_tenure_days: 412" in out
    assert "Journey so far" in out


def test_store_file_is_named_by_hash_not_service_tag(tmp_path):
    store = ProfileStore(tmp_path)
    store.record("ABC1234", "v-1", CONTEXT)
    files = list(tmp_path.iterdir())
    assert len(files) == 1
    assert "ABC1234" not in files[0].name


@pytest.mark.parametrize("tag", ["../../etc/passwd", "ABC 123", "", "A" * 100, 1234567])
def test_store_rejects_bad_service_tags(tmp_path, tag):
    with pytest.raises(InvalidToolArgs):
        ProfileStore(tmp_path).view(tag)


def test_remove_field_rejects_bad_names(tmp_path):
    with pytest.raises(InvalidToolArgs):
        ProfileStore(tmp_path).remove_field("ABC1234", "../x")


def test_learned_fields_expire_after_retention(tmp_path):
    now = datetime(2026, 9, 1, tzinfo=UTC)
    clock = {"now": now}
    store = ProfileStore(tmp_path, retention=30, clock=lambda: clock["now"])
    store.record("ABC1234", "v-1", CONTEXT)
    store.remove_field("ABC1234", "preferred_channel")
    assert store.view("ABC1234")["expires_at"] == (now + timedelta(days=30)).isoformat()

    clock["now"] = now + timedelta(days=31)
    assert store.purge_expired() == 1
    view = store.view("ABC1234")
    assert view["fields"] == []
    # The customer's "don't use this" choice outlives retention.
    assert view["suppressed"] == ["preferred_channel"]


def test_expired_profile_without_suppressions_is_removed_from_disk(tmp_path):
    clock = {"now": datetime(2026, 9, 1, tzinfo=UTC)}
    store = ProfileStore(tmp_path, retention=30, clock=lambda: clock["now"])
    store.record("ABC1234", "v-1", CONTEXT)
    clock["now"] += timedelta(days=31)
    store.purge_expired()
    assert list(tmp_path.iterdir()) == []


def stream_run(client) -> dict:
    events = []
    with client.stream("POST", "/api/run/stream", json={"message": "Help", **ARGS}) as res:
        for line in res.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    assert events[-1]["type"] == "done", events[-1]
    return events[-1]


def test_customer_can_see_and_delete_everything_end_to_end(tmp_path):
    store = ProfileStore(tmp_path)
    model = ScriptedChatModel(responses=happy_script())
    app = server.create_app(model=model, tools=LOCAL_TOOLS, warm_up=False, profile_store=store)
    with TestClient(app) as client:
        # Nothing is retained before the first run.
        assert client.get("/api/profile/ABC1234").json()["fields"] == []

        stream_run(client)
        profile = client.get("/api/profile/abc1234").json()
        names = {f["name"]: f for f in profile["fields"]}
        assert names["preferred_channel"]["value"] == "chat"
        assert names["preferred_channel"]["visit_id"] == ARGS["visit_id"]
        assert profile["retention_days"] == 30
        assert profile["expires_at"]

        # Remove one field.
        res = client.delete("/api/profile/ABC1234/fields/preferred_channel").json()
        assert res["removed"] is True
        assert "preferred_channel" not in {f["name"] for f in res["profile"]["fields"]}

        # A later run neither shows the field to the model nor re-learns it.
        model.calls = 0
        done = stream_run(client)
        tool_output = next(m for m in done["transcript"] if m.get("name") == "context_store")
        assert "preferred_channel" not in tool_output["content"]
        assert "customer_tenure_days: 412" in tool_output["content"]
        profile = client.get("/api/profile/ABC1234").json()
        assert "preferred_channel" not in {f["name"] for f in profile["fields"]}
        assert profile["suppressed"] == ["preferred_channel"]

        # Delete everything.
        res = client.delete("/api/profile/ABC1234").json()
        assert res["deleted"] is True
        assert res["profile"]["fields"] == [] and res["profile"]["suppressed"] == []
        assert list(tmp_path.iterdir()) == []


def test_profile_api_rejects_bad_input(tmp_path):
    app = server.create_app(
        model=ScriptedChatModel(responses=happy_script()), tools=LOCAL_TOOLS,
        warm_up=False, profile_store=ProfileStore(tmp_path),
    )
    with TestClient(app) as client:
        assert client.get("/api/profile/ABC%2F..%2F..").status_code in (404, 422)
        assert client.get("/api/profile/toolongservicetag").status_code == 422
        assert client.delete("/api/profile/ABC1234/fields/Bad-Name").status_code == 422
    assert list(tmp_path.iterdir()) == []
