import asyncio
import logging
import time

from langchain_core.messages import SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from agent_logging import graph_position, log_event
from llm import get_model
from model_status import ModelNotRespondingError, llm_call_timeout, not_responding_message
from profile_store import drop_fields, redact_user_state, text_of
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


def log_message(msg, service_tag: str) -> dict:
    """A message as logged: role, full content, tool calls, with user state redacted.

    Uses the Context Visualizer's state.json message shape (role = message type)."""
    entry = {"role": msg.type, "content": redact_user_state(text_of(msg.content), service_tag)}
    tool_calls = getattr(msg, "tool_calls", None)
    if tool_calls:
        entry["tool_calls"] = [
            {"name": c["name"], "id": c.get("id"), "args": redact_args(c["args"], service_tag)}
            for c in tool_calls
        ]
    if isinstance(msg, ToolMessage):
        entry["tool_name"] = msg.name
        entry["tool_call_id"] = msg.tool_call_id
    return entry


def redact_args(args, service_tag: str):
    if not isinstance(args, dict):
        return redact_user_state(str(args), service_tag)
    return {k: redact_user_state(v, service_tag) if isinstance(v, str) else v for k, v in args.items()}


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
    callers that stream with stream_mode "custom". Every node logs structured
    events (agent_logging.log_event) tagged with its node name and step.
    """
    if model is None:
        model = get_model()
    if tools is None:
        tools = LOCAL_TOOLS
    if llm_timeout is None:
        llm_timeout = llm_call_timeout()
    tools_by_name = {t.name: t for t in tools}
    llm = model.bind_tools(tools)

    async def agent(state: AgentState, config: RunnableConfig):
        pos = graph_position(config)
        tag = state["service_tag"]
        system = SystemMessage(
            SYSTEM_PROMPT.format(
                service_tag=state["service_tag"],
                visit_id=state["visit_id"],
                begin_date=state["begin_date"],
                end_date=state["end_date"],
            )
        )
        prompt = [system, *state["messages"]]
        get_stream_writer()({"type": "status", "phase": "thinking"})
        start = time.monotonic()
        try:
            response = await asyncio.wait_for(llm.ainvoke(prompt), llm_timeout)
        except TimeoutError:
            elapsed = time.monotonic() - start
            log_event(
                "llm_timeout", f"LLM call timed out after {elapsed:.1f}s", level=logging.ERROR, **pos,
                prompt=[log_message(m, tag) for m in prompt], elapsed=round(elapsed, 3),
            )
            raise ModelNotRespondingError(not_responding_message(llm_timeout)) from None
        except Exception as exc:
            elapsed = time.monotonic() - start
            log_event(
                "llm_error", f"LLM call failed after {elapsed:.1f}s: {type(exc).__name__}",
                level=logging.ERROR, exc_info=True, **pos,
                prompt=[log_message(m, tag) for m in prompt], elapsed=round(elapsed, 3),
            )
            raise
        elapsed = time.monotonic() - start
        if response.tool_calls:
            summary = f"{len(response.tool_calls)} tool call(s): {', '.join(c['name'] for c in response.tool_calls)}"
        else:
            summary = f"final answer ({len(text_of(response.content))} chars)"
        log_event(
            "llm_call",
            f"LLM responded in {elapsed:.1f}s with {summary} ({len(prompt)} prompt messages)",
            **pos,
            elapsed=round(elapsed, 3),
            prompt=[log_message(m, tag) for m in prompt],
            response=log_message(response, tag),
            counters={
                "context_store": state["context_store_calls"],
                "search": state["search_calls"],
                "agent_done": state["agent_done"],
            },
        )
        return {"messages": [response]}

    # Async so MCP-backed tools (coroutine-only) work; local sync tools are
    # fine too — ainvoke runs them in an executor.
    async def tools_node(state: AgentState, config: RunnableConfig):
        pos = graph_position(config)
        tag = state["service_tag"]
        last = state["messages"][-1]
        counters = {
            "context_store": state["context_store_calls"],
            "search": state["search_calls"],
        }
        results = []
        state_updates = {}

        def reject(call, content, reason):
            log_event(
                "tool_rejected", f"rejected {call['name']}: {reason}", level=logging.WARNING, **pos,
                tool=call["name"], tool_call_id=call["id"], args=redact_args(call["args"], tag),
                reason=reason, result=redact_user_state(content, tag),
            )
            results.append(ToolMessage(content=content, name=call["name"], tool_call_id=call["id"]))

        for call in last.tool_calls:
            name = call["name"]
            if name not in tools_by_name:
                reject(call, f"ERROR: unknown tool {name!r}.", "unknown tool")
                continue
            # Hard enforcement: counters cover prior turns, and incrementing
            # inside this loop also rejects duplicates within one message.
            if counters[name] >= 1:
                reject(
                    call,
                    f"ERROR: {name} may only be called once per session; "
                    "you already have its result. Proceed with what you have.",
                    f"duplicate call (counter already {counters[name]})",
                )
                continue
            # Trust boundary: the LLM wrote these arguments. Validate before
            # anything runs; a rejected call does not count against the budget.
            try:
                validate_tool_args(call["args"])
            except InvalidToolArgs as exc:
                reject(call, f"ERROR: invalid arguments for {name}: {exc}", "invalid arguments")
                continue
            get_stream_writer()({"type": "status", "phase": "calling_tool", "tool": name})
            start = time.monotonic()
            try:
                output = await tools_by_name[name].ainvoke(call["args"])
            except Exception as exc:
                log_event(
                    "tool_error", f"{name} failed after {time.monotonic() - start:.1f}s: {type(exc).__name__}",
                    level=logging.ERROR, exc_info=True, **pos,
                    tool=name, tool_call_id=call["id"], args=redact_args(call["args"], tag),
                )
                raise
            counters[name] += 1
            content = text_of(output)
            if name == "context_store" and profile_store is not None:
                # Fields the customer removed never reach the model.
                content = drop_fields(content, profile_store.suppressed(state["service_tag"]))
            output_keys = {"context_store": "customer_context", "search": "search_results"}
            if name in output_keys:
                state_updates[output_keys[name]] = content
            elapsed = time.monotonic() - start
            log_event(
                "tool_call", f"{name} returned {len(content)} chars in {elapsed:.1f}s", **pos,
                tool=name, tool_call_id=call["id"], args=redact_args(call["args"], tag),
                elapsed=round(elapsed, 3), result=redact_user_state(content, tag),
            )
            results.append(ToolMessage(content=content, name=name, tool_call_id=call["id"]))
        agent_done = counters["context_store"] == 1 and counters["search"] == 1
        log_event(
            "tools_done",
            f"counters: context_store={counters['context_store']} search={counters['search']} agent_done={agent_done}",
            **pos,
            counters={**counters, "agent_done": agent_done},
        )
        return {
            "messages": results,
            "context_store_calls": counters["context_store"],
            "search_calls": counters["search"],
            "agent_done": agent_done,
            **state_updates,
        }

    def action(state: AgentState, config: RunnableConfig):
        # Dummy action, fired exactly once when both tool outputs are in.
        # Placeholder for a real post-context step (e.g. the §10 write-back).
        pos = graph_position(config)
        print("=== ACTION: customer_context ===")
        print(state["customer_context"])
        print("=== ACTION: search_results ===")
        print(state["search_results"])
        saved = profile_store is not None
        if saved:
            profile_store.record(state["service_tag"], state["visit_id"], state["customer_context"])
        log_event(
            "action",
            "both tool outputs populated; ran action" + ("; saved customer profile" if saved else ""),
            **pos,
            profile_saved=saved,
        )
        return {"action_taken": True}

    def route_after_tools(state: AgentState, config: RunnableConfig):
        both_populated = bool(state["customer_context"]) and bool(state["search_results"])
        decision = "action" if both_populated and not state["action_taken"] else "agent"
        log_event("route", f"tools -> {decision}", **graph_position(config), decision=decision)
        return decision

    def route(state: AgentState, config: RunnableConfig):
        last = state["messages"][-1]
        decision = "tools" if getattr(last, "tool_calls", None) and not state["agent_done"] else END
        log_event(
            "route", f"agent -> {decision} (agent_done={state['agent_done']})",
            **graph_position(config), decision=decision,
        )
        return decision

    builder = StateGraph(AgentState)
    builder.add_node("agent", agent)
    builder.add_node("tools", tools_node)
    builder.add_node("action", action)
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", route, {"tools": "tools", END: END})
    builder.add_conditional_edges("tools", route_after_tools, {"action": "action", "agent": "agent"})
    builder.add_edge("action", "agent")
    return builder.compile()
