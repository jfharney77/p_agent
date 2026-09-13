"""Model readiness tracking and warm-up.

A cold Ollama model (qwen2.5 on first use) can take minutes to load, and the
first LLM call pays that cost. The agent service warms the model up at
startup so a user request is not the one that waits, and reports the load
state so the UI can show it.

Two timeouts, with distinct errors:
- MODEL_LOAD_TIMEOUT (seconds, default 600): how long the warm-up may take
  before the model is reported as unavailable ("still loading").
- LLM_CALL_TIMEOUT (seconds, default 180): how long one LLM call may take
  once the model is loaded ("not responding").
"""
import asyncio
import os
import time

from langchain_core.messages import HumanMessage

LOADING = "loading"
READY = "ready"
UNAVAILABLE = "unavailable"


def model_load_timeout() -> float:
    return float(os.getenv("MODEL_LOAD_TIMEOUT", "600"))


def llm_call_timeout() -> float:
    return float(os.getenv("LLM_CALL_TIMEOUT", "180"))


class ModelLoadingError(RuntimeError):
    """The model did not finish loading within MODEL_LOAD_TIMEOUT."""

    code = "model_loading"


class ModelUnavailableError(RuntimeError):
    """The model could not be reached or built at all."""

    code = "model_unavailable"


class ModelNotRespondingError(RuntimeError):
    """The model is loaded but one call exceeded LLM_CALL_TIMEOUT."""

    code = "model_not_responding"


def not_responding_message(timeout: float) -> str:
    return (
        f"The model is loaded but did not respond within {timeout:.0f}s. "
        "Check that the model server is running and not overloaded, then try again."
    )


def still_loading_message(timeout: float) -> str:
    return (
        f"The model is still loading after {timeout:.0f}s. A first load of a large "
        "model can take several minutes; wait and try again, or raise MODEL_LOAD_TIMEOUT."
    )


class ModelStatus:
    """Load state of the chat model, shared by every request."""

    def __init__(self):
        self.state = LOADING
        self.error: str | None = None
        self.error_code: str | None = None
        self.load_seconds: float | None = None
        self._started = time.monotonic()
        self._settled = asyncio.Event()

    def mark_ready(self, load_seconds: float | None = None):
        self.state = READY
        self.load_seconds = load_seconds
        self._settled.set()

    def mark_unavailable(self, error: Exception):
        self.state = UNAVAILABLE
        self.error = str(error)
        self.error_code = getattr(error, "code", ModelUnavailableError.code)
        self._settled.set()

    async def warm_up(self, model, timeout: float | None = None):
        """Send one tiny prompt so the model server loads the model now."""
        timeout = model_load_timeout() if timeout is None else timeout
        self._started = time.monotonic()
        try:
            await asyncio.wait_for(model.ainvoke([HumanMessage("Reply with OK.")]), timeout)
        except TimeoutError:
            self.mark_unavailable(ModelLoadingError(still_loading_message(timeout)))
        except Exception as exc:
            self.mark_unavailable(ModelUnavailableError(f"Could not reach the model: {exc}"))
        else:
            self.mark_ready(time.monotonic() - self._started)

    async def wait_settled(self):
        await self._settled.wait()

    def snapshot(self) -> dict:
        return {
            "state": self.state,
            "elapsed": round(time.monotonic() - self._started, 1),
            "load_seconds": None if self.load_seconds is None else round(self.load_seconds, 1),
            "error": self.error,
            "error_code": self.error_code,
        }
