"""Dedicated logger for agent activity.

Writes everything the agent does — node entries, LLM calls, tool calls,
routing decisions, timings — to logs/agent.log (rotating) and mirrors it to
the console. Override the file location with AGENT_LOG_FILE in .env.
"""
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"


def get_agent_logger() -> logging.Logger:
    logger = logging.getLogger("agent")
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    log_file = Path(os.getenv("AGENT_LOG_FILE") or Path(__file__).parent / "logs" / "agent.log")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(log_file, maxBytes=5_000_000, backupCount=3)
    file_handler.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(_FORMAT))
    console.setLevel(logging.INFO)
    logger.addHandler(console)
    return logger


def preview(text, limit: int = 200) -> str:
    """One-line preview of possibly long/multiline content for log lines."""
    flat = " ".join(str(text).split())
    return flat[:limit] + ("…" if len(flat) > limit else "")
