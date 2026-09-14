#!/usr/bin/env python3
"""Rebuild one agent run from the structured log, step by step.

Usage:
  uv run python scripts/replay.py --list              recent runs
  uv run python scripts/replay.py <run_id>            readable trace
  uv run python scripts/replay.py <run_id> --full     no truncation
  uv run python scripts/replay.py <run_id> --state-json state.json
      write the run's conversation in the Context Visualizer's state.json shape

Reads logs/agent.jsonl and its rotated files (override with --log or
AGENT_LOG_FILE). Uses only the log: no model, tools, or services needed.
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PREVIEW = 300


def default_log_file() -> Path:
    return Path(os.getenv("AGENT_LOG_FILE") or PROJECT_ROOT / "logs" / "agent.jsonl")


def log_files(base: Path) -> list[Path]:
    """Rotated files oldest first (agent.jsonl.3 ... agent.jsonl.1), then the live file."""
    rotated = [p for p in base.parent.glob(base.name + ".*") if p.suffix[1:].isdigit()]
    rotated.sort(key=lambda p: int(p.suffix[1:]), reverse=True)
    return [*rotated, base] if base.exists() else rotated


def iter_entries(base: Path):
    for path in log_files(base):
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def load_run(run_id: str, base: Path) -> list[dict]:
    entries = [e for e in iter_entries(base) if e.get("run_id") == run_id]
    return sorted(entries, key=lambda e: (e.get("seq") or 0, e.get("ts") or ""))


def list_runs(base: Path) -> list[dict]:
    runs: dict[str, dict] = {}
    for e in iter_entries(base):
        run_id = e.get("run_id")
        if not run_id:
            continue
        run = runs.setdefault(run_id, {"run_id": run_id, "started": e.get("ts"), "outcome": "incomplete"})
        data = e.get("data") or {}
        if e.get("event") == "run_start":
            run["started"] = e["ts"]
            run["message"] = data.get("customer_message", "")
        elif e.get("event") == "run_end":
            run["outcome"] = f"done in {data.get('elapsed', 0):.1f}s, agent_done={data.get('agent_done')}"
        elif e.get("event") == "run_error":
            run["outcome"] = f"failed: {data.get('code')}"
    return sorted(runs.values(), key=lambda r: r["started"] or "")


def clip(text, full: bool, limit: int = PREVIEW) -> str:
    text = "" if text is None else str(text)
    if full or len(text) <= limit:
        return text
    return text[:limit] + f"… [{len(text) - limit} more chars; --full to show]"


def indent(text: str, prefix: str = "    ") -> str:
    return "\n".join(prefix + line for line in text.splitlines()) if text else prefix


def describe_message(msg: dict, full: bool) -> str:
    role = msg.get("role", "?")
    label = role + (f" ({msg['tool_name']})" if msg.get("tool_name") else "")
    lines = [f"{label}:"]
    if msg.get("content"):
        lines.append(indent(clip(msg["content"], full), "      "))
    for call in msg.get("tool_calls") or []:
        lines.append(f"      -> {call['name']}({json.dumps(call.get('args'))})")
    return "\n".join(lines)


def render(entries: list[dict], full: bool = False) -> str:
    if not entries:
        return "No log entries for this run."
    out = []
    prompt_seen = 0
    for e in entries:
        data = e.get("data") or {}
        event = e.get("event")
        where = f"step {e['step']} {e['node']}" if e.get("step") is not None else (e.get("node") or "run")
        if event == "run_start":
            out.append(f"Run {e['run_id']}  started {e['ts']}  ({data.get('mode')}, tools: {data.get('tool_source')})")
            out.append(f"Customer message: {clip(data.get('customer_message'), full)}")
            out.append(
                f"Session: visit_id={data.get('visit_id')} window={data.get('begin_date')}..{data.get('end_date')}"
                f" provider={data.get('llm_provider')}"
            )
            out.append("")
        elif event in ("llm_call", "llm_timeout", "llm_error"):
            prompt = data.get("prompt") or []
            new = prompt if full else prompt[prompt_seen:]
            header = f"[{where}] {event}  {data.get('elapsed', 0):.2f}s  prompt: {len(prompt)} messages"
            if not full and prompt_seen:
                header += f" ({len(new)} new since the last call)"
            out.append(header)
            for msg in new:
                out.append(indent(describe_message(msg, full), "  "))
            if data.get("response"):
                response = dict(data["response"], role="response")
                out.append(indent(describe_message(response, full), "  "))
                prompt_seen = len(prompt) + 1
            else:
                out.append(f"  {e['message']}")
        elif event in ("tool_call", "tool_rejected", "tool_error"):
            args = json.dumps(data.get("args"))
            if event == "tool_call":
                out.append(f"[{where}] {data.get('tool')}({args})  {data.get('elapsed', 0):.2f}s")
                result = data.get("result") or ""
                out.append(f"  result ({len(result)} chars):")
                out.append(indent(clip(result, full), "    "))
            elif event == "tool_rejected":
                out.append(f"[{where}] REJECTED {data.get('tool')}({args}): {data.get('reason')}")
                out.append(f"    {clip(data.get('result'), full)}")
            else:
                out.append(f"[{where}] ERROR in {data.get('tool')}: {e['message']}")
        elif event == "route":
            out.append(f"[{where}] route: {e['message']}")
        elif event == "tools_done":
            out.append(f"[{where}] {e['message']}")
        elif event == "action":
            out.append(f"[{where}] action: {e['message']}")
        elif event == "run_end":
            counters = data.get("counters") or {}
            out.append("")
            out.append(
                f"END after {data.get('elapsed', 0):.1f}s  agent_done={data.get('agent_done')}"
                f"  context_store={counters.get('context_store')} search={counters.get('search')}"
            )
            out.append("Final response:")
            out.append(indent(clip(data.get("response"), full), "  "))
        elif event == "run_error":
            out.append("")
            out.append(f"FAILED: {e['message']}")
            if e.get("exception"):
                out.append(indent(clip(e["exception"], full, 2000), "  "))
        else:
            out.append(f"[{where}] {event}: {e.get('message')}")
    return "\n".join(out)


def to_state_json(entries: list[dict], model: str) -> dict:
    """The run's conversation in the Context Visualizer's state.json shape."""
    calls = [e for e in entries if e.get("event") in ("llm_call", "llm_timeout", "llm_error")]
    if not calls:
        raise ValueError("this run has no LLM calls to export")
    last = calls[-1]["data"]
    messages = [dict(m) for m in last.get("prompt", [])]
    if last.get("response"):
        messages.append(dict(last["response"]))
    for m in messages:
        for key in ("tool_call_id",):
            m.pop(key, None)
        for call in m.get("tool_calls") or []:
            call.pop("id", None)
    started = next((e["ts"] for e in entries if e.get("event") == "run_start"), entries[0].get("ts"))
    return {
        "model": model,
        "context_window_tokens": 32_768 if model.split(":")[0] == "qwen2.5" else 128_000,
        "timestamp": datetime.fromisoformat(started).isoformat(),
        "tools": ["context_store", "search"],
        "run_id": entries[0].get("run_id"),
        "messages": messages,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Replay one agent run from the structured log.")
    parser.add_argument("run_id", nargs="?")
    parser.add_argument("--list", action="store_true", help="list runs in the log")
    parser.add_argument("--full", action="store_true", help="print prompts and outputs untruncated")
    parser.add_argument("--state-json", metavar="PATH", help="write a Context Visualizer state.json")
    parser.add_argument("--model", default=os.getenv("OLLAMA_MODEL", "qwen2.5"), help="model name for --state-json")
    parser.add_argument("--log", type=Path, default=None, help="log file (default logs/agent.jsonl)")
    args = parser.parse_args(argv)
    base = args.log or default_log_file()

    if args.list or not args.run_id:
        runs = list_runs(base)
        if not runs:
            print(f"No runs found in {base}.")
            return 0 if args.list else 1
        for run in runs[-50:]:
            print(f"{run['run_id']}  {run['started']}  {run['outcome']}  {clip(run.get('message'), False, 60)}")
        return 0

    entries = load_run(args.run_id, base)
    if not entries:
        print(f"No entries for run {args.run_id} in {base}. Use --list to see recent runs.", file=sys.stderr)
        return 1
    if args.state_json:
        Path(args.state_json).write_text(json.dumps(to_state_json(entries, args.model), indent=2))
        print(f"Wrote {args.state_json}")
        return 0
    print(render(entries, full=args.full))
    return 0


if __name__ == "__main__":
    sys.exit(main())
