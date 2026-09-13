"""Trust boundary for tool calls: strict argument validation, loopback bind,
shared bearer token. Every hostile argument must be cleanly rejected."""
import asyncio

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from mcp.server.fastmcp.exceptions import ToolError
from starlette.testclient import TestClient as StarletteClient

import mcp_server
import server
from fakes import ARGS, ScriptedChatModel, tool_call
from graph import LOCAL_TOOLS, build_graph
from tools import InvalidToolArgs, validate_tool_args

HOSTILE = {
    "path traversal in service_tag": {**ARGS, "service_tag": "../../etc/passwd"},
    "path traversal in visit_id": {**ARGS, "visit_id": "../../../root/.ssh/id_rsa"},
    "absolute path": {**ARGS, "visit_id": "/etc/passwd"},
    "shell metacharacters": {**ARGS, "visit_id": "v1; rm -rf /"},
    "command substitution": {**ARGS, "service_tag": "$(id)"},
    "url": {**ARGS, "visit_id": "http://169.254.169.254/latest"},
    "newline injection": {**ARGS, "service_tag": "ABC123\n"},
    "null byte": {**ARGS, "visit_id": "v-1\x00"},
    "oversized string": {**ARGS, "visit_id": "v" * 1_000_000},
    "oversized service_tag": {**ARGS, "service_tag": "A" * 10_000},
    "int instead of str": {**ARGS, "service_tag": 1234567},
    "null": {**ARGS, "visit_id": None},
    "list": {**ARGS, "begin_date": ["2026-07-01"]},
    "dict": {**ARGS, "end_date": {"$gt": ""}},
    "empty string": {**ARGS, "service_tag": ""},
    "whitespace only": {**ARGS, "service_tag": "       "},
    "missing argument": {k: v for k, v in ARGS.items() if k != "end_date"},
    "extra argument": {**ARGS, "path": "/etc/passwd"},
    "not a date": {**ARGS, "begin_date": "yesterday!"},
    "impossible date": {**ARGS, "begin_date": "2026-02-30"},
    "datetime not date": {**ARGS, "end_date": "2026-08-14T00:00"},
    "reversed window": {**ARGS, "begin_date": "2026-08-15"},
    "window too long": {**ARGS, "begin_date": "2020-01-01"},
}


@pytest.mark.parametrize("args", HOSTILE.values(), ids=HOSTILE.keys())
def test_validator_rejects_hostile_args(args):
    with pytest.raises(InvalidToolArgs) as exc:
        validate_tool_args(args)
    # The rejection never echoes the hostile value back.
    assert "passwd" not in str(exc.value)
    assert len(str(exc.value)) < 500


def test_validator_rejects_non_object():
    with pytest.raises(InvalidToolArgs):
        validate_tool_args(["ABC1234"])


def test_validator_accepts_valid_args():
    assert validate_tool_args(ARGS).service_tag == "ABC1234"


@pytest.mark.parametrize("tool", ["context_store", "search"])
@pytest.mark.parametrize("args", HOSTILE.values(), ids=HOSTILE.keys())
def test_mcp_server_rejects_hostile_args(tool, args):
    with pytest.raises(ToolError, match=f"Invalid arguments for {tool}"):
        asyncio.run(mcp_server.mcp.call_tool(tool, args))


@pytest.mark.parametrize("tool", ["context_store", "search"])
def test_mcp_server_runs_valid_call(tool):
    result = asyncio.run(mcp_server.mcp.call_tool(tool, dict(ARGS)))
    assert "FAKE" in str(result)


# LangChain drops keys outside a local tool's schema before the function
# runs, so "extra argument" never reaches the stub; the graph's tools node
# rejects it before calling (see the graph test below).
LOCAL_HOSTILE = {k: v for k, v in HOSTILE.items() if k != "extra argument"}


@pytest.mark.parametrize("tool", LOCAL_TOOLS, ids=lambda t: t.name)
@pytest.mark.parametrize("args", LOCAL_HOSTILE.values(), ids=LOCAL_HOSTILE.keys())
def test_local_tools_return_error_for_hostile_args(tool, args):
    try:
        out = tool.invoke(args)
    except Exception:
        # LangChain's own input schema may reject wrong types or missing keys
        # before our validator runs; that is also a clean rejection.
        return
    assert out.startswith("ERROR: invalid tool arguments")


@pytest.mark.parametrize("args", HOSTILE.values(), ids=HOSTILE.keys())
def test_graph_rejects_hostile_args_without_running_or_counting(args):
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "bad", args)]),
            AIMessage("Giving up."),
        ]
    )
    executed = []

    class SpyTool:
        name = "context_store"

        async def ainvoke(self, call_args):
            executed.append(call_args)
            return "should not run"

    graph = build_graph(model, tools=[SpyTool(), LOCAL_TOOLS[1]])
    state = {
        "messages": [],
        **ARGS,
        "customer_context": "",
        "search_results": "",
        "action_taken": False,
        "context_store_calls": 0,
        "search_calls": 0,
        "agent_done": False,
    }
    result = asyncio.run(graph.ainvoke(state, {"recursion_limit": 10}))
    assert executed == []
    assert result["context_store_calls"] == 0
    rejected = [m for m in result["messages"] if getattr(m, "tool_call_id", None) == "bad"]
    assert rejected[0].content.startswith("ERROR: invalid arguments for context_store")


def test_graph_lets_model_retry_after_invalid_args():
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "bad", {**ARGS, "service_tag": "../x"})]),
            AIMessage("", tool_calls=[tool_call("context_store", "c1"), tool_call("search", "s1")]),
            AIMessage("Answer."),
        ]
    )
    state = {
        "messages": [],
        **ARGS,
        "customer_context": "",
        "search_results": "",
        "action_taken": False,
        "context_store_calls": 0,
        "search_calls": 0,
        "agent_done": False,
    }
    result = asyncio.run(build_graph(model).ainvoke(state, {"recursion_limit": 10}))
    assert result["agent_done"] is True


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::", "example.com"])
def test_mcp_server_refuses_non_loopback_bind(host):
    with pytest.raises(ValueError, match="loopback"):
        mcp_server.check_bind_host(host)


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_mcp_server_allows_loopback_bind(host):
    assert mcp_server.check_bind_host(host) == host


def test_default_bind_is_loopback():
    assert mcp_server.mcp.settings.host == "127.0.0.1"


def test_token_is_required_and_long_enough():
    with pytest.raises(ValueError):
        mcp_server.BearerTokenMiddleware(lambda *a: None, "")
    with pytest.raises(ValueError):
        mcp_server.BearerTokenMiddleware(lambda *a: None, "short")


def test_http_requests_need_the_bearer_token():
    token = "t" * 32

    async def inner(scope, receive, send):
        from starlette.responses import PlainTextResponse

        await PlainTextResponse("reached")(scope, receive, send)

    client = StarletteClient(mcp_server.BearerTokenMiddleware(inner, token))
    assert client.post("/mcp").status_code == 401
    assert client.post("/mcp", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post("/mcp", headers={"Authorization": token}).status_code == 401
    ok = client.post("/mcp", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200 and ok.text == "reached"


def test_real_mcp_app_rejects_missing_token():
    token = "s" * 32
    with StarletteClient(mcp_server.build_http_app(token)) as client:
        res = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert res.status_code == 401


@pytest.mark.parametrize(
    "field,value",
    [("service_tag", "../../etc"), ("visit_id", "a b"), ("begin_date", "2026-09-99"), ("message", "")],
)
def test_run_endpoint_rejects_bad_session_params(field, value):
    app = server.create_app(model=ScriptedChatModel(responses=[AIMessage("x")]), tools=LOCAL_TOOLS, warm_up=False)
    with TestClient(app) as client:
        res = client.post("/api/run/stream", json={"message": "hi", field: value})
    assert res.status_code == 422
