# Deferred actions

Actions from `IMPROVEMENT_SPEC_2026-09-11.md` that delete data, touch
credentials, publish, or depend on another system. None have been run. Each
lists what to check first.

## Delete the old unstructured agent log

- **What:** `logs/agent.log` (about 110 KB, text format from before the
  structured log).
- **Why:** Spec #3 and #4. That file holds unredacted run text: service tags,
  customer messages, tool argument dicts, and previews of model answers. The
  new "Delete everything" path purges only `logs/agent.jsonl`, so customer
  data in the old file cannot be deleted through the product. Nothing writes
  to `agent.log` any more.
- **Check first:** you no longer need those August runs for debugging.
  `tail -50 logs/agent.log` shows the most recent ones. Copy anything worth
  keeping out of the repo.
- **Command:**
  ```bash
  cd /home/john/fable5/personalization_agent
  rm -f logs/agent.log logs/agent.log.[0-9]
  ```

## Clear customer data from the service console logs

- **What:** `logs/backend.log` (and future runs of it).
- **Why:** Spec #3, "delete everything the agent has learned". The graph's
  `action` node prints the full, unredacted `customer_context` to stdout,
  and uvicorn's access log records `/api/profile/<service_tag>` paths.
  `start_all.sh` sends both to `logs/backend.log`, which profile deletion
  does not touch. The existing file holds output from August runs.
- **Check first:** whether you still want the placeholder `print` calls in
  `graph.py`'s `action` node. `tests/test_graph.py` asserts on that printed
  output, so removing them means updating two tests.
- **Command (clear the file):**
  ```bash
  cd /home/john/fable5/personalization_agent
  : > logs/backend.log
  ```

## Push to GitHub so CI runs

- **What:** publish the five improvement commits to `origin`
  (`git@github.com:jfharney77/p_agent.git`), which starts
  `.github/workflows/ci.yml`.
- **Why:** Spec #5, "CI is green". The workflow's steps
  (`uv sync --locked`, `ruff check .`, `pytest -q`) passed in a fresh local
  clone, but GitHub Actions has not run them.
- **Check first:** `git log --oneline origin/main..main` lists only the
  commits you want public; Actions is enabled for the repository.
- **Command:**
  ```bash
  cd /home/john/fable5/personalization_agent
  git push origin main
  gh run watch   # or open the Actions tab
  ```

## MCP_TOKEN will be added to your `.env`

- **What:** the next `scripts/start_all.sh` (or `start_mcp.sh` /
  `start_backend.sh`) appends a generated `MCP_TOKEN=` line to `.env`. It
  never changes an existing token.
- **Why:** Spec #2. The MCP tool server now refuses to start without a
  token, and the agent service needs the same value to call it.
- **Check first:** `.env` has no `MCP_TOKEN` already. If you prefer to set
  it yourself, do it before starting the stack.
- **Command (manual alternative):**
  ```bash
  cd /home/john/fable5/personalization_agent
  grep -q '^MCP_TOKEN=' .env || echo "MCP_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env
  ```

## Deletion in the upstream context store

- **What:** when `context_store` is backed by a real service, deleting a
  customer's profile here must also call that service's deletion path.
- **Why:** Spec #3. Today the context store is a stub in `tools.py`, so the
  local profile, its suppression list, and the structured log are the only
  places customer state lives. A real upstream would hold the source data.
- **Check first:** which system will back `context_store`, and whether it
  exposes deletion.
- **Command:** none yet. Hook it into `delete_profile` in `server.py`.

## Live cold-load check against Ollama

- **What:** start the stack against a cold `qwen2.5` and watch the header
  and activity list move through "Loading the model", "Thinking",
  "Calling context_store", and "Done".
- **Why:** Spec #1, "done when". The behavior is covered by offline tests
  with a slow fake model, but it was not run against Ollama, because another
  model (`hermes3:8b`) was loaded there at the time and loading `qwen2.5`
  could have evicted it from GPU memory.
- **Check first:** `curl -s $OLLAMA_BASE_URL/api/ps` shows nothing you are
  using.
- **Command:**
  ```bash
  cd /home/john/fable5/personalization_agent
  ./scripts/start_all.sh
  # open http://localhost:5173 and run a session while the header says "Loading the model"
  uv run python scripts/replay.py --list
  ```
