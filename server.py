"""FastAPI agent service: runs the LangGraph agent over HTTP for the React UI.

Run:  uv run uvicorn server:app --port 8101
Tools are loaded from the MCP server (http://localhost:8100/mcp by default);
if it is unreachable at startup, the service falls back to the local stubs.
The chat model is warmed up in the background at startup; /api/health
reports its load state.
"""
import asyncio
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
from pydantic import BaseModel, Field, model_validator

from agent_logging import get_agent_logger, preview
from graph import LOCAL_TOOLS, build_graph
from llm import get_model
from model_status import READY, UNAVAILABLE, ModelStatus
from profile_store import ProfileStore
from tools import InvalidToolArgs, validate_tool_args

load_dotenv()
logger = logging.getLogger("agent-service")
logging.basicConfig(level=logging.INFO)
agent_log = get_agent_logger()

MCP_URL = os.getenv("MCP_URL", "http://localhost:8100/mcp")
# Seconds between repeated status events while nothing else happens, so the
# UI's elapsed time keeps moving during a long model load or LLM call.
HEARTBEAT_SECONDS = float(os.getenv("STATUS_HEARTBEAT_SECONDS", "2"))


async def load_tools(app: FastAPI):
    token = os.getenv("MCP_TOKEN")
    if not token:
        app.state.tool_source = "local stubs (MCP_TOKEN not set)"
        logger.warning("MCP_TOKEN is not set; using local stubs instead of the MCP server")
        return LOCAL_TOOLS
    try:
        client = MultiServerMCPClient(
            {
                "personalization": {
                    "url": MCP_URL,
                    "transport": "streamable_http",
                    "headers": {"Authorization": f"Bearer {token}"},
                }
            }
        )
        tools = await client.get_tools()
        app.state.tool_source = f"mcp ({MCP_URL})"
        logger.info("Loaded %d tools from MCP server: %s", len(tools), [t.name for t in tools])
    except Exception as exc:
        tools = LOCAL_TOOLS
        app.state.tool_source = "local stubs (MCP server unreachable)"
        logger.warning("Could not load tools from MCP server at %s (%s); using local stubs", MCP_URL, exc)
    return tools


def create_app(model=None, tools=None, warm_up: bool | None = None, profile_store=None) -> FastAPI:
    """Build the service. `model`, `tools`, and `profile_store` are injectable for tests."""
    if warm_up is None:
        warm_up = os.getenv("MODEL_WARMUP", "1") != "0"
    if profile_store is None:
        profile_store = ProfileStore()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        status = ModelStatus()
        app.state.model_status = status
        app.state.graph = None
        app.state.profiles = profile_store
        cleared = profile_store.purge_expired()
        if cleared:
            agent_log.info("[profile] cleared %d profile(s) past retention", cleared)
        if tools is None:
            loaded_tools = await load_tools(app)
        else:
            loaded_tools = tools
            app.state.tool_source = "injected"
        warm_task = None
        try:
            chat_model = model if model is not None else get_model()
        except Exception as exc:
            logger.error("Could not build the chat model: %s", exc)
            status.mark_unavailable(exc)
        else:
            app.state.graph = build_graph(chat_model, tools=loaded_tools, profile_store=profile_store)
            if warm_up:
                agent_log.info("[warmup] loading model in the background")
                warm_task = asyncio.create_task(status.warm_up(chat_model))
            else:
                status.mark_ready()
        yield
        if warm_task and not warm_task.done():
            warm_task.cancel()

    app = FastAPI(title="Personalization Agent Service", lifespan=lifespan)
    register_routes(app)
    return app


class RunRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    service_tag: str = "ABC1234"
    visit_id: str = "v-20260814-001"
    begin_date: str = "2026-07-01"
    end_date: str = "2026-08-14"

    @model_validator(mode="after")
    def check_tool_args(self):
        # Reject bad session parameters up front with the same rules the tools
        # enforce, instead of letting every tool call fail mid-run.
        try:
            validate_tool_args(
                {
                    "service_tag": self.service_tag,
                    "visit_id": self.visit_id,
                    "begin_date": self.begin_date,
                    "end_date": self.end_date,
                }
            )
        except InvalidToolArgs as exc:
            raise ValueError(str(exc)) from None
        return self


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


def error_code(exc: Exception) -> str:
    return getattr(exc, "code", "run_failed")


def register_routes(app: FastAPI):
    @app.get("/api/health")
    async def health():
        return {
            "status": "ok",
            "llm_provider": os.getenv("LLM_PROVIDER", "ollama"),
            "tool_source": app.state.tool_source,
            "model_status": app.state.model_status.snapshot(),
        }

    def profile_call(fn, *args):
        try:
            return fn(*args)
        except InvalidToolArgs as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    @app.get("/api/profile/{service_tag}")
    async def get_profile(service_tag: str):
        """Everything the agent currently retains about this customer."""
        return profile_call(app.state.profiles.view, service_tag)

    @app.delete("/api/profile/{service_tag}/fields/{field}")
    async def remove_profile_field(service_tag: str, field: str):
        """Forget one field; it is not used or learned again."""
        removed = profile_call(app.state.profiles.remove_field, service_tag, field)
        agent_log.info("[profile] customer removed one field")
        return {"removed": removed, "profile": app.state.profiles.view(service_tag)}

    @app.delete("/api/profile/{service_tag}")
    async def delete_profile(service_tag: str):
        """Delete everything retained about this customer."""
        deleted = profile_call(app.state.profiles.delete, service_tag)
        agent_log.info("[profile] customer deleted their profile")
        return {"deleted": deleted, "profile": app.state.profiles.view(service_tag)}

    @app.post("/api/run")
    async def run(req: RunRequest):
        run_id = uuid.uuid4().hex[:8]
        status = app.state.model_status
        await status.wait_settled()
        if status.state != READY:
            raise HTTPException(status_code=503, detail={"code": status.error_code, "message": status.error})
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
            result = await app.state.graph.ainvoke(initial_state(req), {"recursion_limit": 10})
        except Exception as exc:
            agent_log.exception("=== run %s FAILED after %.1fs ===", run_id, time.monotonic() - start)
            raise HTTPException(status_code=500, detail={"code": error_code(exc), "message": str(exc)})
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

    @app.post("/api/run/stream")
    async def run_stream(req: RunRequest):
        """Run the agent and stream progress events (SSE).

        Status events ({"type": "status", "phase", "elapsed"}) move through
        queued -> loading_model (only while the model warms up) -> thinking ->
        calling_tool (with "tool") -> ... -> done, and repeat every
        HEARTBEAT_SECONDS while a phase is in progress."""

        async def gen():
            run_id = uuid.uuid4().hex[:8]
            start = time.monotonic()
            status = app.state.model_status

            def sse(event: dict) -> str:
                return f"data: {json.dumps(event)}\n\n"

            def status_event(phase: str, **extra) -> str:
                return sse({
                    "type": "status",
                    "phase": phase,
                    "elapsed": round(time.monotonic() - start, 1),
                    **extra,
                })

            yield sse({"type": "start", "run_id": run_id})
            yield status_event("queued")

            if status.state not in (READY, UNAVAILABLE):
                settled = asyncio.ensure_future(status.wait_settled())
                while not settled.done():
                    yield status_event("loading_model")
                    await asyncio.wait({settled}, timeout=HEARTBEAT_SECONDS)
            if status.state != READY:
                yield sse({"type": "error", "code": status.error_code, "detail": status.error})
                return

            agent_log.info(
                "=== run %s START (stream) — message=%r service_tag=%s visit_id=%s window=%s..%s (tools: %s) ===",
                run_id, preview(req.message, 120), req.service_tag, req.visit_id,
                req.begin_date, req.end_date, app.state.tool_source,
            )
            queue: asyncio.Queue = asyncio.Queue()

            async def pump():
                try:
                    async for item in app.state.graph.astream(
                        initial_state(req), {"recursion_limit": 10}, stream_mode=["values", "custom"]
                    ):
                        await queue.put(item)
                except Exception as exc:
                    await queue.put(("error", exc))
                else:
                    await queue.put(("end", None))

            task = asyncio.create_task(pump())
            phase = {"phase": "thinking"}
            seen = 0
            final_state = None
            try:
                while True:
                    try:
                        mode, chunk = await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
                    except TimeoutError:
                        yield status_event(**phase)
                        continue
                    if mode == "end":
                        break
                    if mode == "error":
                        agent_log.error(
                            "=== run %s FAILED after %.1fs: %s ===", run_id, time.monotonic() - start, chunk
                        )
                        yield sse({"type": "error", "code": error_code(chunk), "detail": str(chunk)})
                        return
                    if mode == "custom":
                        phase = {k: v for k, v in chunk.items() if k != "type"}
                        yield status_event(**phase)
                        continue
                    state = chunk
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
                                "detail": content if content.startswith("ERROR") else None,
                            })
                    yield sse({
                        "type": "counters",
                        "context_store_calls": state["context_store_calls"],
                        "search_calls": state["search_calls"],
                        "agent_done": state["agent_done"],
                    })
            finally:
                if not task.done():
                    task.cancel()
            agent_log.info(
                "=== run %s END in %.1fs — agent_done=%s counters: context_store=%d search=%d ===",
                run_id, time.monotonic() - start, final_state["agent_done"],
                final_state["context_store_calls"], final_state["search_calls"],
            )
            yield status_event("done")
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


app = create_app()
