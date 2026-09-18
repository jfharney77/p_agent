# Personalization Agent

A LangGraph agent that writes post-purchase support responses for one
customer. Given a message ("My laptop won't power on after the update") and
the product's service tag, it calls two tools exactly once each:
`context_store` for who the customer is and what they have already tried,
and `search` for support articles. It then answers without asking the
customer to repeat steps their history shows they took.

Personalization means the profile fields the context store returns:
warranty status, preferred channel, technical proficiency, recent contacts,
sentiment trend, and similar. The agent service saves these per customer for
30 days after the last visit. The customer can see them and remove any of
them in the UI. [docs/data.md](docs/data.md) lists every stored field.

Both tools are stubs that return placeholder text; there is no real backend.

## Architecture

| Service | Port | File | Role |
|---|---|---|---|
| MCP tool server | 8100 (127.0.0.1 only) | `mcp_server.py` | Serves `context_store` and `search` over streamable HTTP. Validates every argument and requires a bearer token |
| Agent service | 8101 (127.0.0.1) | `server.py` | FastAPI. Loads tools from the MCP server, warms up the model, runs the graph, streams progress over SSE, serves the profile API |
| UI | 5173 | `frontend/` | React + Vite. Proxies `/api` to 8101 |

The graph (`graph.py`) runs `agent -> tools -> agent -> ... -> action ->
agent -> END`. The tools node enforces the once-per-tool rule in code and
rejects invalid arguments before anything runs. If the MCP server is down at
startup, the agent service falls back to the local stubs in `tools.py`.
`personalization-agent-spec.md` is the design spec.

## Run it

Prerequisites:

- [uv](https://docs.astral.sh/uv/) and Python 3.11+
- Node.js 18+ and npm
- [Ollama](https://ollama.com) with the model pulled: `ollama pull qwen2.5`.
  To use OpenAI or Anthropic instead, set `LLM_PROVIDER` and the API key in
  `.env` (see `.env.example`).

```bash
uv sync
./scripts/start_all.sh
```

Open http://localhost:5173. `start_all.sh` creates `.env` from
`.env.example` on first run and generates the `MCP_TOKEN` shared by the
MCP server and the agent service. Ctrl-C stops everything;
`./scripts/stop_all.sh` stops services left running.

On startup the agent service loads the model in the background. The page
header shows "Loading the model" until it is ready. A first load of qwen2.5
can take a few minutes; a run started meanwhile shows its progress and waits.

Running under WSL with Ollama on Windows: set `OLLAMA_BASE_URL` in `.env` to
the Windows host IP (`ip route show default | awk '{print $3}'`), port 11434.
The IP can change when WSL restarts.

CLI demo without the web stack: `uv run python main.py`.

## Develop

```bash
uv run pytest            # offline: scripted chat models, no LLM needed
uv run ruff check .
cd frontend && npm run build
```

CI (`.github/workflows/ci.yml`) runs `uv sync --locked`, ruff, and pytest
on every push to `main` and every pull request.

## Configuration

All settings live in `.env`; `.env.example` documents each one. The ones
you are most likely to change:

| Variable | Default | Effect |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `ollama`, `openai`, or `anthropic` |
| `OLLAMA_MODEL` / `OLLAMA_BASE_URL` | `qwen2.5` / `http://localhost:11434` | Ollama model and address |
| `MODEL_LOAD_TIMEOUT` | `600` | Seconds the startup warm-up may take before the UI reports "still loading" |
| `LLM_CALL_TIMEOUT` | `180` | Seconds one LLM call may take before the UI reports "not responding" |
| `PROFILE_RETENTION_DAYS` | `30` | How long saved profile fields are kept after the last visit |
| `MCP_TOKEN` | generated | Bearer token for the MCP tool server |

## Logs

Background service output goes to `logs/mcp.log`, `logs/backend.log`, and
`logs/frontend.log`. Agent runs are logged as JSON lines in
`logs/agent.jsonl`: one entry per LLM call, tool call, and routing decision,
tagged with run id, graph node, and step, including full prompts with
customer profile values redacted.

To see how a run went:

```bash
uv run python scripts/replay.py --list            # recent runs
uv run python scripts/replay.py 3f9c2a1b          # step-by-step trace
uv run python scripts/replay.py 3f9c2a1b --state-json state.json
```

The `--state-json` output loads in the Context Visualizer.

## Related project

[`../personalization`](../personalization) is a catalog of ten LangGraph
workflow patterns built on the same customer-support problem. Use it as a list
of possible extensions, such as human approval before sending (workflow 6) or a
critic that sends drafts back for revision (workflow 3). It shares no code with
this project: copy a pattern over and adapt it to the MCP tools rather than
importing it.
