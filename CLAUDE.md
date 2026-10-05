# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Uses `uv` for everything (deps in `pyproject.toml`, locked in `uv.lock`):

- `uv sync` — install dependencies
- `uv run ruff check .` — lint (CI runs it)
- `uv run pytest tests/ -v` — run tests (no live LLM needed; a single test: `uv run pytest tests/test_graph.py::test_happy_path`)
- `uv run python main.py` — run the CLI demo against the configured LLM
- `./scripts/start_all.sh` / `./scripts/stop_all.sh` — start/stop the full web stack: MCP tool server (port 8100), FastAPI agent service (port 8101), React/Vite UI (port 5173, proxies `/api` to 8101). Individual services: `scripts/start_mcp.sh`, `scripts/start_backend.sh`, `scripts/start_frontend.sh`. Background logs land in `logs/`; all agent activity is logged as JSON lines to `logs/agent.jsonl` via `agent_logging.py` (`run_id`, `subject`, `seq`, `node`, `step`, `event`, plus full redacted prompts/responses on `llm_call`); the console gets short content-free lines. `uv run python scripts/replay.py <run_id>` (or `--list`, `--full`, `--state-json`) rebuilds a run from the log. Log with `log_event(...)` inside `run_context(run_id, subject_id(service_tag))`, and pass customer text through `profile_store.redact_user_state`.

The frontend follows the Dell clean design language — the skill lives in `.claude/skills/dell-clean-design/`; apply it to any UI change.

## Web stack

`mcp_server.py` (FastMCP, streamable HTTP) exposes the two tools; the shared stub logic lives in `tools.py` as `context_store_blob`/`search_blob`, wrapped both by local `@tool`s and MCP tools. `server.py` (FastAPI) loads tools from the MCP server at startup — falling back to local stubs if it's unreachable — and runs the graph per `POST /api/run` (or `POST /api/run/stream`, SSE). At startup it warms the model up in the background (`model_status.py`); `/api/health` reports `model_status` (`loading` / `ready` / `unavailable`) and the stream emits `status` events (`queued` → `loading_model` → `thinking` → `calling_tool` → `done`, with `elapsed`). `MODEL_LOAD_TIMEOUT` and `LLM_CALL_TIMEOUT` produce distinct `model_loading` and `model_not_responding` errors. Tool arguments are LLM output and are validated at three points against the strict `tools.ToolArgs` model (fixed formats, length bounds, no extra keys, no coercion): `RunRequest` in `server.py` (422), the graph's tools node (rejected calls are not executed and not counted), and `GuardedFastMCP.call_tool` in `mcp_server.py`. The MCP server binds to loopback only and requires `Authorization: Bearer $MCP_TOKEN` (generated into `.env` by `scripts/ensure_env.sh`); without `MCP_TOKEN` the agent service uses the local stubs. Hostile-argument tests live in `tests/test_tool_boundary.py`. The tools node is async (`ainvoke`) so MCP coroutine-only tools work; sync callers must use `graph.ainvoke`. `frontend/` is a minimal React+Vite app (form → `/api/run` → response + transcript viewer).

LLM selection lives in `.env` (see `.env.example`): `LLM_PROVIDER` = `ollama` (default, model `qwen2.5`) | `openai` | `anthropic`, with per-provider model/key vars. Under WSL, Ollama runs on the Windows host — `OLLAMA_BASE_URL` in `.env` points at the host IP (`ip route show default`), which can change across WSL restarts.

## Customer data

`profile_store.py` is the only place customer state persists: the graph's `action` node saves the context store's profile fields to `data/profiles/<hash>.json` when the graph is built with a `profile_store` (the agent service does; tests and `main.py` don't). Removed fields are suppressed before the LLM sees them. `docs/data.md` is the inventory of every field, its retention, and its deletion path; update it with any change to what is kept. The UI's profile card is `frontend/src/Profile.jsx`.

## Spec

`personalization-agent-spec.md` is the source of truth for state shape, graph topology, tool signatures, the system prompt, and acceptance criteria. The implementation follows its layout: `state.py`, `tools.py`, `graph.py`, `llm.py` (provider selection), `main.py`.

## Architecture

A minimal LangGraph agent that personalizes post-purchase support responses. One LLM agent node bound to two string-in/string-out tools (`context_store` and `search`, both stubs returning large placeholder text), with a hard rule that **each tool is called exactly once** per session.

Key architectural decisions from the spec:

- **State** (`state.py`): a `TypedDict` with `messages`, four pass-through inputs (`service_tag`, `visit_id`, `begin_date`, `end_date`), per-tool call counters as **ints** (not booleans — so they can become budgets later), and `agent_done` derived in code as `context_store_calls == 1 and search_calls == 1`. The LLM never sets `agent_done`.
- **Graph** (`graph.py`): `START → agent → (route) → tools → agent → ... → END`. The tools node must be a **custom** node (not the prebuilt `ToolNode` alone) because it also increments counters and recomputes `agent_done`.
- **Hard enforcement, not prompt-only**: the tools node rejects a tool whose counter is already ≥ 1 (and duplicate calls within one message) by appending an error `ToolMessage` instead of executing — it never raises. A recursion limit (e.g. 10) guarantees termination.
- **Model**: use `langchain.chat_models.init_chat_model` so the model is swappable via env/config.
- **Layout**: `state.py`, `tools.py`, `graph.py`, plus a runnable `main.py` demo.

## Testing

Unit tests must use a fake/scripted chat model (LangChain `GenericFakeChatModel` or hand-rolled) — no live API calls in CI. The spec's §9 acceptance criteria define the required test cases: happy path, duplicate-call defense, verbatim pass-through of the four input args, `agent_done` invariant, and recursion-limit termination with a model that always emits tool calls.

## Scope discipline

v1 is intentionally generic. Do not add structured tool outputs, real backends, or extra tools — §10 lists these as future hooks to not preclude, but not build.

## Related project

`../personalization` is a separate repo: a catalog of ten LangGraph workflow patterns over the same support problem, written as a pattern study. Workflow 9 (`w09_deflection_agent`) has the same shape as this agent's graph. The two share no code, and this project must not import from it — its tools (`get_customer_interactions`, `semantic_search_content`) and Claude-only model setup don't match the MCP tools or `llm.py` provider selection here. To adopt a pattern (e.g. workflow 6's human approval, workflow 3's critic loop), copy it over and adapt it, subject to the scope rule above.
