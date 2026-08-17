# Spec: Support Personalization Agent (LangGraph)

## 1. Purpose

A minimal, generic LangGraph agent that personalizes **post-purchase support** interactions. The agent gathers customer context from two tools — a **context store** (personalization metrics + the customer's journey so far) and a **search** tool — then produces a personalized support response. This v1 is intentionally generic: string-in / string-out tools, one completion flag. Structured outputs come later.

## 2. Scope

**In scope (v1):**
- One LangGraph graph with one LLM agent node and two tools.
- `agent_done` boolean in graph state; done when **each tool has been called exactly once**.
- Tool stubs returning large placeholder strings (no real backends yet).
- Hard enforcement of the exactly-once rule in code, not just in the prompt.

**Out of scope (v1):** structured tool outputs, streaming, memory persistence across sessions, real backend integrations, retries/timeouts against real services, multi-turn conversations.

## 3. Dependencies

- Python ≥ 3.11
- `langgraph`, `langchain-core`, and one model provider package (use `langchain.chat_models.init_chat_model` so the model is swappable via env/config; default to any tool-calling-capable model).
- No other dependencies. No database.

## 4. State

*(Reconstructed from the entry-point example — the original wording of this section wasn't fully recoverable from search snippets.)*

A `TypedDict` graph state containing:

- `messages`: message history (`Annotated[Sequence[BaseMessage], add_messages]`)
- `service_tag: str` — input, passed through to both tools unchanged
- `visit_id: str` — input, passed through unchanged
- `begin_date: str` — input, passed through unchanged
- `end_date: str` — input, passed through unchanged
- `context_store_calls: int` — counter, incremented by the tools node
- `search_calls: int` — counter, incremented by the tools node
- `agent_done: bool` — derived in code as `context_store_calls == 1 and search_calls == 1`; never set by the LLM

Counters are ints (not booleans) so the "exactly 1" rule can become per-tool budgets later without a state migration.

## 5. Tools

Two string-in / string-out tools, both taking the same four arguments:

```python
@tool
def context_store(service_tag: str, visit_id: str, begin_date: str, end_date: str) -> str:
    """Retrieve the customer's personalization metrics and their support
    journey so far for this product. Returns a large text blob."""
    ...

@tool
def search(service_tag: str, visit_id: str, begin_date: str, end_date: str) -> str:
    """Search support knowledge relevant to this customer and product.
    Returns a large text blob of candidate content."""
    ...
```

Requirements:
- Docstrings matter: the LLM chooses tools from them. Keep the support (not shopping) framing.
- Stub returns should be clearly fake but realistically shaped (≥ ~1,000 chars each) so downstream prompt-handling is exercised.
- Validate nothing in v1 beyond "all four args are non-empty strings"; on violation return an error string (do not raise).

## 6. Graph topology

```
START → agent → (route) → tools → agent → ... → END
```

- **`agent` node:** LLM with both tools bound (`llm.bind_tools([context_store, search])`). System prompt (see §7) instructs it to call each tool once, then answer.
- **`tools` node:** a **custom** tool-execution node (do not use the prebuilt `ToolNode` alone) so that after executing tool calls it also returns state updates: increment `context_store_calls` / `search_calls` per executed call and recompute `agent_done = (context_store_calls == 1 and search_calls == 1)`.
- **Router (conditional edge from `agent`):**
  - If the last AI message contains tool calls **and** `agent_done` is False → `tools`.
  - Else → `END`.
- **Guard inside `tools` node (hard enforcement):**
  - If the agent requests a tool whose counter is already ≥ 1, do **not** execute it; append a `ToolMessage` with content like `"ERROR: context_store may only be called once per session; you already have its result. Proceed with what you have."` and leave the counter unchanged.
  - If the agent requests the same tool twice in one message, execute the first, reject the rest with the same error.
- **Termination guarantee:** add a recursion limit (e.g., `graph.invoke(..., {"recursion_limit": 10})`) so a misbehaving model can't loop; once `agent_done` is True the router must send the next agent turn to END after it produces a final (non-tool-calling) message.

## 7. Agent system prompt (v1 baseline)

> You are a support personalization agent. The customer already owns the product identified by `service_tag`; they are here for help, not to buy. You have exactly two tools, and you must call **each exactly once** before answering: first `context_store` (who this customer is, and their journey so far), then `search` (relevant support knowledge). Pass through the provided `service_tag`, `visit_id`, `begin_date`, `end_date` unchanged. After both results are in, write a personalized support response that (a) acknowledges where the customer already is in their journey — never ask them to repeat steps the context shows they've done, and (b) grounds recommendations in the search results. Do not call any tool a second time.

(Ordering context→search is a soft preference in v1; the exactly-once rule is the hard requirement.)

## 8. Entry point & example

```python
result = graph.invoke({
    "messages": [HumanMessage("My laptop won't power on after the update")],
    "service_tag": "ABC1234",
    "visit_id": "v-20260814-001",
    "begin_date": "2026-07-01",
    "end_date": "2026-08-14",
    "context_store_calls": 0,
    "search_calls": 0,
    "agent_done": False,
})
assert result["agent_done"] is True
```

Provide a `main.py` runnable demo and keep graph construction in `graph.py`, tools in `tools.py`, state in `state.py`.

## 9. Acceptance criteria

1. Happy path: one invocation results in both counters == 1, `agent_done` == True, and a final AI message with no tool calls.
2. Duplicate-call defense: if the model attempts a second `search` call, the tool is not executed, an error ToolMessage is returned, counters remain `{1,1}` or `{1,0}` as appropriate, and the run still terminates.
3. The four input strings arrive verbatim in each tool's arguments (log/inspect tool call args in a test).
4. `agent_done` is never True unless both counters equal exactly 1.
5. Recursion limit prevents infinite loops (test with a mocked model that always emits tool calls).
6. Unit tests use a fake/scripted chat model (LangChain `GenericFakeChatModel` or hand-rolled) — no live API needed for CI.

## 10. Future hooks (do not build now, but don't preclude)

- Structured output from `context_store` (Pydantic model: profile, journey events, metrics).
- Additional tools (entitlement check, diagnostics trigger) with per-tool call budgets — hence counters as ints, not booleans.
- Persisting a distilled visit summary back to the context store at END (the background "write loop").
- Semantic caching in front of `search`; model routing for cost.
