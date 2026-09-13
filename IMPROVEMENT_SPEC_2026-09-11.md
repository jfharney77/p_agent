# Improvement Spec — personalization_agent
**Date:** 2026-09-11

A LangGraph personalization agent with an MCP tool server (8100), a FastAPI agent service
(8101), and a React/Vite UI (5173) in the Dell clean design. `uv`-managed, logging through
`agent_logging.py` to `logs/agent.log`, tests that run without a live LLM. Nine Python files,
20 test files.

## 1. Make cold-model latency a handled state, not a documented surprise

**Problem.** `CLAUDE.md` warns that qwen2.5 cold loads can make the first LLM call take
minutes, and advises checking `agent.log` before assuming a hang. That's a real behavior
being managed by a note to the developer — a user of the UI just sees a frozen page.

**Do.**
- Stream state from the agent service to the UI: `queued` → `loading model` → `thinking` →
  `calling tool <name>` → `done`, over SSE, with elapsed time.
- Add a startup warm-up that pings the model on service start so the first user request isn't
  the one that pays the load cost, and show model-ready state in the UI.
- Set explicit timeouts with distinct messages for "model still loading" versus "model not
  responding."

**Done when.** A cold first request shows visible progress and the warning can leave `CLAUDE.md`.

## 2. Define the trust boundary for the MCP tool server

**Problem.** A separate MCP tool server on 8100 that the agent calls means an LLM's output
chooses which tools run with which arguments. Nine Python files means the tools are small —
which is when argument validation gets skipped.

**Do.**
- Validate every tool argument against a strict Pydantic model at the server boundary, with
  bounds, allowed values, and no pass-through to shell, filesystem paths, or URLs without an
  explicit allowlist.
- Bind 8100 to `127.0.0.1` and require a shared token, so the tool server isn't callable by
  anything else on the machine.
- Test each tool with hostile arguments (path traversal, oversized input, wrong types) and
  assert a clean rejection.

**Done when.** Every tool rejects malformed input with a validation error and nothing reaches
the OS unvalidated.

## 3. Decide what "personalization" stores, and for how long

**Problem.** The project is named for building a model of a user, but nothing in the notes
describes what personal state is retained, where it lives, or how it's cleared. That decision
is currently implicit in whatever `tools.py` and the graph happen to persist — and it's the
one decision a personalization system must make explicitly.

**Do.**
- Write `docs/data.md`: every field of user state, why it's kept, where it's stored, its
  retention period, and how a user deletes it.
- Implement the deletion path and test it end-to-end.
- Show the current profile in the UI — what the agent believes about the user — with per-field
  removal. A personalization agent you can't inspect is one you can't correct.

**Done when.** A user can see and delete everything the agent has learned about them.

## 4. Make the logging useful for debugging agent behavior

**Problem.** `agent_logging.py` records LLM calls, tool calls, routing, and timings to a
single `logs/agent.log` — good instinct, wrong shape. A flat text log of a graph execution is
hard to reconstruct a run from, and impossible to compare runs with.

**Do.**
- Log structured JSON lines with a `run_id`, node name, and step index on every entry; keep a
  human-readable console handler separately.
- Record the full prompt and response per LLM call (redacting user state per #3) so a bad
  answer can be diagnosed without re-running.
- Add `scripts/replay.py <run_id>` that renders one run as a readable trace — the
  `context_window` viewer next door already consumes a similar shape.

**Done when.** Any past run can be reconstructed step by step from the log alone.

## 5. Write a README and add CI

**Problem.** There is a `CLAUDE.md` and a `personalization-agent-spec.md`, but no
`README.md` — the human entry point is missing, and there is no CI despite 20 test files
that already run without a live LLM. `.pytest_cache` and a `dell-support-us-ifd.png` sit at
the root.

**Do.**
- Write `README.md`: what the agent personalizes, the three-service architecture and ports,
  `uv sync` → `scripts/start_all.sh`, and the Ollama prerequisite.
- Add a GitHub workflow: `uv sync`, ruff, `pytest` — it's free, given the tests are offline.
- Move the screenshot to `docs/`, gitignore `.pytest_cache`.

**Done when.** A newcomer runs the stack from the README and CI is green.
