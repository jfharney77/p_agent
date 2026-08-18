"""FastAPI agent service: runs the LangGraph agent over HTTP for the React UI.

Run:  uv run uvicorn server:app --port 8101
Tools are loaded from the MCP server (http://localhost:8100/mcp by default);
if it is unreachable at startup, the service falls back to the local stubs.
"""
import json
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from pydantic import BaseModel

from agent_logging import get_agent_logger, preview
from graph import LOCAL_TOOLS, build_graph

load_dotenv()
logger = logging.getLogger("agent-service")
logging.basicConfig(level=logging.INFO)
agent_log = get_agent_logger()

MCP_URL = os.getenv("MCP_URL", "http://localhost:8100/mcp")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        client = MultiServerMCPClient(
            {"personalization": {"url": MCP_URL, "transport": "streamable_http"}}
        )
        tools = await client.get_tools()
        app.state.tool_source = f"mcp ({MCP_URL})"
        logger.info("Loaded %d tools from MCP server: %s", len(tools), [t.name for t in tools])
    except Exception as exc:
        tools = LOCAL_TOOLS
        app.state.tool_source = "local stubs (MCP server unreachable)"
        logger.warning("Could not load tools from MCP server at %s (%s); using local stubs", MCP_URL, exc)
    app.state.graph = build_graph(tools=tools)
    yield


app = FastAPI(title="Personalization Agent Service", lifespan=lifespan)


class RunRequest(BaseModel):
    message: str
    service_tag: str = "ABC1234"
    visit_id: str = "v-20260814-001"
    begin_date: str = "2026-07-01"
    end_date: str = "2026-08-14"


def serialize_message(msg) -> dict:
    if isinstance(msg, AIMessage):
        return {
            "role": "assistant",
            "content": msg.content,
            "tool_calls": [{"name": c["name"], "args": c["args"]} for c in msg.tool_calls],
        }
    if isinstance(msg, ToolMessage):
        content = msg.content if isinstance(msg.content, str) else str(msg.content)
        return {"role": "tool", "name": msg.name, "content": content}
    return {"role": "user", "content": msg.content}


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "llm_provider": os.getenv("LLM_PROVIDER", "ollama"),
        "tool_source": app.state.tool_source,
    }


@app.post("/api/run")
async def run(req: RunRequest):
    run_id = uuid.uuid4().hex[:8]
    agent_log.info(
        "=== run %s START — message=%r service_tag=%s visit_id=%s window=%s..%s (tools: %s) ===",
        run_id,
        preview(req.message, 120),
        req.service_tag,
        req.visit_id,
        req.begin_date,
        req.end_date,
        app.state.tool_source,
    )
    start = time.monotonic()
    try:
        result = await app.state.graph.ainvoke(
            {
                "messages": [HumanMessage(req.message)],
                "service_tag": req.service_tag,
                "visit_id": req.visit_id,
                "begin_date": req.begin_date,
                "end_date": req.end_date,
                "customer_context": "",
            "search_results": "",
            "action_taken": False,
            "context_store_calls": 0,
                "search_calls": 0,
                "agent_done": False,
            },
            {"recursion_limit": 10},
        )
    except Exception as exc:
        agent_log.exception("=== run %s FAILED after %.1fs ===", run_id, time.monotonic() - start)
        raise HTTPException(status_code=500, detail=str(exc))
    agent_log.info(
        "=== run %s END in %.1fs — agent_done=%s counters: context_store=%d search=%d ===",
        run_id,
        time.monotonic() - start,
        result["agent_done"],
        result["context_store_calls"],
        result["search_calls"],
    )
    return {
        "response": result["messages"][-1].content,
        "agent_done": result["agent_done"],
        "context_store_calls": result["context_store_calls"],
        "search_calls": result["search_calls"],
        "transcript": [serialize_message(m) for m in result["messages"]],
    }


def initial_state(req: RunRequest) -> dict:
    return {
        "messages": [HumanMessage(req.message)],
        "service_tag": req.service_tag,
        "visit_id": req.visit_id,
        "begin_date": req.begin_date,
        "end_date": req.end_date,
        "customer_context": "",
            "search_results": "",
            "action_taken": False,
            "context_store_calls": 0,
        "search_calls": 0,
        "agent_done": False,
    }


@app.post("/api/run/stream")
async def run_stream(req: RunRequest):
    """Run the agent and stream progress events (SSE) so the UI can show
    tool calls as they happen."""

    async def gen():
        run_id = uuid.uuid4().hex[:8]
        agent_log.info(
            "=== run %s START (stream) — message=%r service_tag=%s visit_id=%s window=%s..%s (tools: %s) ===",
            run_id, preview(req.message, 120), req.service_tag, req.visit_id,
            req.begin_date, req.end_date, app.state.tool_source,
        )
        start = time.monotonic()

        def sse(event: dict) -> str:
            return f"data: {json.dumps(event)}\n\n"

        yield sse({"type": "start", "run_id": run_id})
        seen = 0
        final_state = None
        try:
            async for state in app.state.graph.astream(
                initial_state(req), {"recursion_limit": 10}, stream_mode="values"
            ):
                final_state = state
                new_messages = list(state["messages"])[seen:]
                seen = len(state["messages"])
                for m in new_messages:
                    if isinstance(m, AIMessage):
                        if m.tool_calls:
                            for c in m.tool_calls:
                                yield sse({"type": "tool_call", "name": c["name"], "args": c["args"]})
                        else:
                            yield sse({"type": "thinking_done"})
                    elif isinstance(m, ToolMessage):
                        content = m.content if isinstance(m.content, str) else str(m.content)
                        yield sse({
                            "type": "tool_result",
                            "name": m.name,
                            "chars": len(content),
                            "rejected": content.startswith("ERROR"),
                        })
                yield sse({
                    "type": "counters",
                    "context_store_calls": state["context_store_calls"],
                    "search_calls": state["search_calls"],
                    "agent_done": state["agent_done"],
                })
        except Exception as exc:
            agent_log.exception("=== run %s FAILED after %.1fs ===", run_id, time.monotonic() - start)
            yield sse({"type": "error", "detail": str(exc)})
            return
        agent_log.info(
            "=== run %s END in %.1fs — agent_done=%s counters: context_store=%d search=%d ===",
            run_id, time.monotonic() - start, final_state["agent_done"],
            final_state["context_store_calls"], final_state["search_calls"],
        )
        yield sse({
            "type": "done",
            "response": final_state["messages"][-1].content,
            "agent_done": final_state["agent_done"],
            "context_store_calls": final_state["context_store_calls"],
            "search_calls": final_state["search_calls"],
            "transcript": [serialize_message(m) for m in final_state["messages"]],
        })

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
