from collections.abc import Sequence
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[Sequence[BaseMessage], add_messages]
    # Inputs, passed through to both tools unchanged.
    service_tag: str
    visit_id: str
    begin_date: str
    end_date: str
    # Raw tool outputs, individually addressable without digging through the
    # message history. Empty strings until each tool has run.
    customer_context: str
    search_results: str
    # Set by the action node so the one-shot post-tools action can't re-fire
    # if the tools node runs again (e.g. on a rejected duplicate call).
    action_taken: bool
    # Counters are ints (not booleans) so the "exactly 1" rule can become
    # per-tool budgets later without a state migration.
    context_store_calls: int
    search_calls: int
    # Derived in code as (context_store_calls == 1 and search_calls == 1);
    # never set by the LLM.
    agent_done: bool
