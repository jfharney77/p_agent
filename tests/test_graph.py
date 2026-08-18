import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.errors import GraphRecursionError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from graph import build_graph  # noqa: E402

ARGS = {
    "service_tag": "ABC1234",
    "visit_id": "v-20260814-001",
    "begin_date": "2026-07-01",
    "end_date": "2026-08-14",
}


class ScriptedChatModel(BaseChatModel):
    """Returns a fixed sequence of AIMessages; repeats the last one when exhausted."""

    responses: list[AIMessage]
    calls: int = 0

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        base = self.responses[min(self.calls, len(self.responses) - 1)]
        # Fresh message id per turn, as a real model would produce — otherwise
        # add_messages dedupes repeated turns instead of appending them.
        msg = base.model_copy(deep=True, update={"id": f"scripted-{self.calls}"})
        self.calls += 1
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(self, tools, **kwargs) -> "ScriptedChatModel":
        return self

    @property
    def _llm_type(self) -> str:
        return "scripted"


def tool_call(name: str, call_id: str, args: dict[str, Any] | None = None) -> dict:
    return {"name": name, "id": call_id, "args": dict(args or ARGS)}


def initial_state() -> dict:
    return {
        "messages": [HumanMessage("My laptop won't power on after the update")],
        **ARGS,
        "customer_context": "",
        "search_results": "",
        "action_taken": False,
        "context_store_calls": 0,
        "search_calls": 0,
        "agent_done": False,
    }


def invoke(model: ScriptedChatModel) -> dict:
    return asyncio.run(build_graph(model).ainvoke(initial_state(), {"recursion_limit": 10}))


def test_happy_path():
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "c1")]),
            AIMessage("", tool_calls=[tool_call("search", "s1")]),
            AIMessage("Here is your personalized answer."),
        ]
    )
    result = invoke(model)
    assert result["context_store_calls"] == 1
    assert result["search_calls"] == 1
    assert result["agent_done"] is True
    final = result["messages"][-1]
    assert isinstance(final, AIMessage)
    assert not final.tool_calls
    # Tool outputs are also captured in their own state keys.
    assert "FAKE CONTEXT STORE DATA" in result["customer_context"]
    assert "FAKE SEARCH RESULTS" in result["search_results"]
    assert result["action_taken"] is True


def test_action_prints_once_after_both_tools(capsys):
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "c1")]),
            AIMessage("", tool_calls=[tool_call("search", "s1")]),
            AIMessage("Answer."),
        ]
    )
    result = invoke(model)
    assert result["action_taken"] is True
    out = capsys.readouterr().out
    # Both blobs printed, and the action ran exactly once.
    assert out.count("=== ACTION: customer_context ===") == 1
    assert out.count("=== ACTION: search_results ===") == 1
    assert "FAKE CONTEXT STORE DATA" in out
    assert "FAKE SEARCH RESULTS" in out


def test_action_does_not_fire_with_only_one_tool(capsys):
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "c1")]),
            AIMessage("Answering without ever searching."),
        ]
    )
    result = invoke(model)
    assert result["action_taken"] is False
    assert "=== ACTION:" not in capsys.readouterr().out


def test_duplicate_search_call_is_rejected():
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "c1")]),
            AIMessage("", tool_calls=[tool_call("search", "s1"), tool_call("search", "s2")]),
            AIMessage("Final answer."),
        ]
    )
    result = invoke(model)
    assert result["context_store_calls"] == 1
    assert result["search_calls"] == 1
    assert result["agent_done"] is True
    rejected = [m for m in result["messages"] if getattr(m, "tool_call_id", None) == "s2"]
    assert len(rejected) == 1
    assert rejected[0].content.startswith("ERROR: search may only be called once per session")
    # The first search in the same message was executed normally.
    executed = [m for m in result["messages"] if getattr(m, "tool_call_id", None) == "s1"]
    assert "FAKE SEARCH RESULTS" in executed[0].content


def test_duplicate_across_turns_leaves_counters_unchanged():
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "c1")]),
            AIMessage("", tool_calls=[tool_call("context_store", "c2")]),
            AIMessage("Giving up gracefully.", tool_calls=[]),
        ]
    )
    result = invoke(model)
    assert result["context_store_calls"] == 1
    assert result["search_calls"] == 0
    assert result["agent_done"] is False
    rejected = [m for m in result["messages"] if getattr(m, "tool_call_id", None) == "c2"]
    assert rejected[0].content.startswith("ERROR: context_store may only be called once")


def test_input_strings_arrive_verbatim_in_tools():
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "c1")]),
            AIMessage("", tool_calls=[tool_call("search", "s1")]),
            AIMessage("Done."),
        ]
    )
    result = invoke(model)
    # The AI tool-call args recorded in the transcript are exactly the inputs.
    ai_calls = [c for m in result["messages"] if isinstance(m, AIMessage) for c in m.tool_calls]
    assert all(c["args"] == ARGS for c in ai_calls)
    # And the stubs echo the args they actually received into their output.
    tool_msgs = [m for m in result["messages"] if getattr(m, "tool_call_id", None) in ("c1", "s1")]
    assert len(tool_msgs) == 2
    for msg in tool_msgs:
        for value in ARGS.values():
            assert value in msg.content


def test_agent_done_requires_both_counters():
    model = ScriptedChatModel(
        responses=[
            AIMessage("", tool_calls=[tool_call("context_store", "c1")]),
            AIMessage("Answering without ever searching."),
        ]
    )
    result = invoke(model)
    assert result["context_store_calls"] == 1
    assert result["search_calls"] == 0
    assert result["agent_done"] is False


def test_recursion_limit_stops_misbehaving_model():
    # Always emits a (rejected) duplicate context_store call, so agent_done
    # never becomes True and the graph would loop forever without the limit.
    model = ScriptedChatModel(
        responses=[AIMessage("", tool_calls=[tool_call("context_store", "c1")])]
    )
    with pytest.raises(GraphRecursionError):
        invoke(model)


def test_tool_stub_validates_empty_args():
    from tools import context_store

    out = context_store.invoke({**ARGS, "service_tag": "  "})
    assert out.startswith("ERROR:")
    assert "service_tag" in out
