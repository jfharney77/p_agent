import asyncio
import time

from langchain_core.messages import SystemMessage, ToolMessage
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from agent_logging import get_agent_logger, preview
from llm import get_model
from profile_store import drop_fields, text_of
from model_status import ModelNotRespondingError, llm_call_timeout, not_responding_message

log = get_agent_logger()
from state import AgentState
from tools import InvalidToolArgs, context_store, search, validate_tool_args

SYSTEM_PROMPT = """You are a support personalization agent. The customer already owns the \
product identified by service_tag; they are here for help, not to buy. You have exactly two \
tools, and you must call each exactly once before answering: first context_store (who this \
customer is, and their journey so far), then search (relevant support knowledge). Pass through \
the provided service_tag, visit_id, begin_date, end_date unchanged. After both results are in, \
write a personalized support response that (a) acknowledges where the customer already is in \
their journey — never ask them to repeat steps the context shows they've done, and (b) grounds \
recommendations in the search results. Do not call any tool a second time.

Session parameters (pass these to both tools unchanged):
service_tag: {service_tag}
visit_id: {visit_id}
begin_date: {begin_date}
end_date: {end_date}"""

LOCAL_TOOLS = [context_store, search]


def build_graph(model=None, tools=None, llm_timeout=None, profile_store=None):
    """Build the compiled graph.

    `model` is injectable for tests; defaults to .env config. `tools` lets the
    agent service pass in MCP-backed tools; defaults to the local stubs. Any
    tool set must expose the names `context_store` and `search`. `llm_timeout`
    bounds each LLM call (default LLM_CALL_TIMEOUT); exceeding it raises
    ModelNotRespondingError. `profile_store` (a ProfileStore) turns on
    personalization memory: fields the customer removed are dropped from
    context_store output before the LLM sees it, and the action node saves
    the profile. Without it nothing about the customer outlives the run.

    Nodes emit progress through the LangGraph stream writer
    ({"type": "status", "phase": "thinking" | "calling_tool", ...}), visible to
    callers that stream with stream_mode "custom".
    """
    if llm_timeout is None:
        llm_timeout = llm_call_timeout()
    if model is None:
        model = get_model()
    if tools is None:
        tools = LOCAL_TOOLS
    tools_by_name = {t.name: t for t in tools}
    llm = model.bind_tools(tools)

    async def agent(state: AgentState):
        system = SystemMessage(
            SYSTEM_PROMPT.format(
                service_tag=state["service_tag"],
                visit_id=state["visit_id"],
                begin_date=state["begin_date"],
                end_date=state["end_date"],
            )
        )
        log.info(
            "[agent] calling LLM with %d messages (counters: context_store=%d search=%d done=%s)",
            len(state["messages"]) + 1,
            state["context_store_calls"],
            state["search_calls"],
            state["agent_done"],
        )
        get_stream_writer()({"type": "status", "phase": "thinking"})
        start = time.monotonic()
        try:
            response = await asyncio.wait_for(llm.ainvoke([system, *state["messages"]]), llm_timeout)
        except TimeoutError:
            log.error("[agent] LLM call TIMED OUT after %.1fs", time.monotonic() - start)
            raise ModelNotRespondingError(not_responding_message(llm_timeout)) from None
        except Exception:
            log.exception("[agent] LLM call FAILED after %.1fs", time.monotonic() - start)
            raise
        elapsed = time.monotonic() - start
        if response.tool_calls:
            log.info(
                "[agent] LLM responded in %.1fs with %d tool call(s): %s",
                elapsed,
                len(response.tool_calls),
                [(c["name"], c["args"]) for c in response.tool_calls],
            )
        else:
            log.info(
                "[agent] LLM responded in %.1fs with final answer (%d chars): %s",
                elapsed,
                len(str(response.content)),
                preview(response.content),
            )
        return {"messages": [response]}

    # Async so MCP-backed tools (coroutine-only) work; local sync tools are
    # fine too — ainvoke runs them in an executor.
    async def tools_node(state: AgentState):
        last = state["messages"][-1]
        counters = {
            "context_store": state["context_store_calls"],
            "search": state["search_calls"],
        }
        results = []
        state_updates = {}
        for call in last.tool_calls:
            name = call["name"]
            if name not in tools_by_name:
                log.warning("[tools] REJECTED unknown tool %r", name)
                results.append(
                    ToolMessage(
                        content=f"ERROR: unknown tool {name!r}.",
                        name=name,
                        tool_call_id=call["id"],
                    )
                )
                continue
            # Hard enforcement: counters cover prior turns, and incrementing
            # inside this loop also rejects duplicates within one message.
            if counters[name] >= 1:
                log.warning("[tools] REJECTED duplicate call to %s (counter already %d)", name, counters[name])
                results.append(
                    ToolMessage(
                        content=(
                            f"ERROR: {name} may only be called once per session; "
                            "you already have its result. Proceed with what you have."
                        ),
                        name=name,
                        tool_call_id=call["id"],
                    )
                )
                continue
            # Trust boundary: the LLM wrote these arguments. Validate before
            # anything runs; a rejected call does not count against the budget.
            try:
                validate_tool_args(call["args"])
            except InvalidToolArgs as exc:
                log.warning("[tools] REJECTED %s: invalid arguments (%s)", name, exc)
                results.append(
                    ToolMessage(
                        content=f"ERROR: invalid arguments for {name}: {exc}",
                        name=name,
                        tool_call_id=call["id"],
                    )
                )
                continue
            get_stream_writer()({"type": "status", "phase": "calling_tool", "tool": name})
            log.info("[tools] executing %s with args %s", name, call["args"])
            start = time.monotonic()
            try:
                output = await tools_by_name[name].ainvoke(call["args"])
            except Exception:
                log.exception("[tools] %s FAILED after %.1fs", name, time.monotonic() - start)
                raise
            log.info(
                "[tools] %s returned %d chars in %.1fs: %s",
                name,
                len(str(output)),
                time.monotonic() - start,
                preview(output, 120),
            )
            counters[name] += 1
            content = text_of(output)
            if name == "context_store" and profile_store is not None:
                # Fields the customer removed never reach the model.
                content = drop_fields(content, profile_store.suppressed(state["service_tag"]))
            output_keys = {"context_store": "customer_context", "search": "search_results"}
            if name in output_keys:
                state_updates[output_keys[name]] = content
            results.append(ToolMessage(content=content, name=name, tool_call_id=call["id"]))
        agent_done = counters["context_store"] == 1 and counters["search"] == 1
        log.info(
            "[tools] done — counters: context_store=%d search=%d agent_done=%s",
            counters["context_store"],
            counters["search"],
            agent_done,
        )
        return {
            "messages": results,
            "context_store_calls": counters["context_store"],
            "search_calls": counters["search"],
            "agent_done": agent_done,
            **state_updates,
        }

    def action(state: AgentState):
        # Dummy action, fired exactly once when both tool outputs are in.
        # Placeholder for a real post-context step (e.g. the §10 write-back).
        log.info("[action] both tool outputs populated — running dummy action")
        print("=== ACTION: customer_context ===")
        print(state["customer_context"])
        print("=== ACTION: search_results ===")
        print(state["search_results"])
        if profile_store is not None:
            profile_store.record(state["service_tag"], state["visit_id"], state["customer_context"])
            log.info("[action] saved customer profile")
        return {"action_taken": True}

    def route_after_tools(state: AgentState):
        both_populated = bool(state["customer_context"]) and bool(state["search_results"])
        if both_populated and not state["action_taken"]:
            log.info("[router] both tool outputs populated -> action")
            return "action"
        return "agent"

    def route(state: AgentState):
        last = state["messages"][-1]
        if getattr(last, "tool_calls", None) and not state["agent_done"]:
            log.info("[router] tool calls pending and not done -> tools")
            return "tools"
        log.info("[router] -> END (agent_done=%s)", state["agent_done"])
        return END

    builder = StateGraph(AgentState)
    builder.add_node("agent", agent)
    builder.add_node("tools", tools_node)
    builder.add_node("action", action)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", route, {"tools": "tools", END: END})
    builder.add_conditional_edges("tools", route_after_tools, {"action": "action", "agent": "agent"})
    builder.add_edge("action", "agent")
    return builder.compile()
