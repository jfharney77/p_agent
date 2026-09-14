"""Structured logging for agent runs.

Two handlers on the "agent" logger:
- logs/agent.jsonl (rotating, override with AGENT_LOG_FILE): one JSON object
  per line with ts, level, run_id, subject, seq, node, step, event, message,
  and event data. LLM calls carry the full prompt and response, with user
  state redacted (see profile_store.redact_user_state and docs/data.md).
  scripts/replay.py rebuilds a run from these lines.
- console: short human-readable lines (run id, node, step, message). Console
  messages carry no customer content; details live only in the JSON file.

Use `run_context(run_id, subject)` around a run so every entry is tagged, and
`log_event(...)` inside it.
"""
import contextvars
import json
import logging
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

_CONSOLE_FORMAT = "%(asctime)s %(levelname)-7s %(run_label)s%(message)s"

_run: contextvars.ContextVar[dict | None] = contextvars.ContextVar("agent_run", default=None)


def log_file_path() -> Path:
    return Path(os.getenv("AGENT_LOG_FILE") or Path(__file__).parent / "logs" / "agent.jsonl")


class _RunFilter(logging.Filter):
    """Attach the current run's identifiers to every record."""

    def filter(self, record):
        run = _run.get()
        record.run_id = run["run_id"] if run else None
        record.subject = run["subject"] if run else None
        if run is not None and not hasattr(record, "seq"):
            run["seq"] += 1
            record.seq = run["seq"]
        node = getattr(record, "node", None)
        step = getattr(record, "step", None)
        parts = [p for p in (record.run_id, node, None if step is None else f"#{step}") if p]
        record.run_label = f"[{' '.join(parts)}] " if parts else ""
        return True


class JsonLinesFormatter(logging.Formatter):
    def format(self, record):
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "run_id": getattr(record, "run_id", None),
            "subject": getattr(record, "subject", None),
            "seq": getattr(record, "seq", None),
            "node": getattr(record, "node", None),
            "step": getattr(record, "step", None),
            "event": getattr(record, "event", None),
            "message": record.getMessage(),
        }
        data = getattr(record, "data", None)
        if data:
            entry["data"] = data
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


def get_agent_logger() -> logging.Logger:
    logger = logging.getLogger("agent")
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    logger.addFilter(_RunFilter())

    log_file = log_file_path()
    log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(log_file, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(JsonLinesFormatter())
    file_handler.name = "agent-jsonl"
    logger.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(_CONSOLE_FORMAT))
    console.setLevel(logging.INFO)
    logger.addHandler(console)
    return logger


@contextmanager
def run_context(run_id: str, subject: str | None = None):
    """Tag every log entry inside the block with this run (and customer subject)."""
    token = _run.set({"run_id": run_id, "subject": subject, "seq": 0})
    try:
        yield
    finally:
        _run.reset(token)


def graph_position(config) -> dict:
    """node and step of the current LangGraph execution, from its config."""
    metadata = (config or {}).get("metadata", {})
    return {"node": metadata.get("langgraph_node"), "step": metadata.get("langgraph_step")}


def log_event(event: str, message: str, *, node=None, step=None, level=logging.INFO, exc_info=None, **data):
    """Log one structured entry. `message` goes to the console; `data` only to JSON."""
    get_agent_logger().log(
        level,
        message,
        exc_info=exc_info,
        extra={"event": event, "node": node, "step": step, "data": data or None},
    )


def purge_subject(subject: str) -> int:
    """Delete every log entry for one customer subject, in all rotated files.

    Returns the number of entries removed. Rewrites each file in place under
    the file handler's lock and reopens the handler's stream.
    """
    logger = get_agent_logger()
    handler = next((h for h in logger.handlers if h.name == "agent-jsonl"), None)
    base = Path(handler.baseFilename) if handler else log_file_path()
    removed = 0
    if handler:
        handler.acquire()
    try:
        if handler and handler.stream:
            handler.stream.flush()
        for path in [base, *sorted(base.parent.glob(base.name + ".*"))]:
            if not path.is_file() or path.suffix == ".tmp":
                continue
            kept = []
            with path.open(encoding="utf-8") as fh:
                for line in fh:
                    try:
                        entry_subject = json.loads(line).get("subject")
                    except ValueError:
                        entry_subject = None
                    if entry_subject == subject:
                        removed += 1
                    else:
                        kept.append(line)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text("".join(kept), encoding="utf-8")
            tmp.replace(path)
        if handler and handler.stream:
            handler.stream.close()
            handler.stream = handler._open()
    finally:
        if handler:
            handler.release()
    return removed


def preview(text, limit: int = 200) -> str:
    """One-line preview of possibly long/multiline content."""
    flat = " ".join(str(text).split())
    return flat[:limit] + ("…" if len(flat) > limit else "")
