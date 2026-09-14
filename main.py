import asyncio
import uuid

from langchain_core.messages import HumanMessage

from agent_logging import run_context
from graph import build_graph
from profile_store import subject_id


def main():
    graph = build_graph()
    run_id = uuid.uuid4().hex[:8]
    with run_context(run_id, subject_id("ABC1234")):
        result = asyncio.run(graph.ainvoke(
            {
                "messages": [HumanMessage("My laptop won't power on after the update")],
                "service_tag": "ABC1234",
                "visit_id": "v-20260814-001",
                "begin_date": "2026-07-01",
                "end_date": "2026-08-14",
                "customer_context": "",
                "search_results": "",
                "action_taken": False,
                "context_store_calls": 0,
                "search_calls": 0,
                "agent_done": False,
            },
            {"recursion_limit": 10},
        ))

    print(f"run_id:              {run_id}  (replay: uv run python scripts/replay.py {run_id})")
    print(f"context_store_calls: {result['context_store_calls']}")
    print(f"search_calls:        {result['search_calls']}")
    print(f"agent_done:          {result['agent_done']}")
    print("\n--- Final response ---\n")
    print(result["messages"][-1].content)

    assert result["agent_done"] is True


if __name__ == "__main__":
    main()
