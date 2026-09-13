"""Offline chat models for tests: no live LLM."""
import asyncio
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

ARGS = {
    "service_tag": "ABC1234",
    "visit_id": "v-20260814-001",
    "begin_date": "2026-07-01",
    "end_date": "2026-08-14",
}

WARMUP_PROMPT = "Reply with OK."


def tool_call(name: str, call_id: str, args: dict[str, Any] | None = None) -> dict:
    return {"name": name, "id": call_id, "args": dict(args or ARGS)}


def happy_script() -> list[AIMessage]:
    return [
        AIMessage("", tool_calls=[tool_call("context_store", "c1")]),
        AIMessage("", tool_calls=[tool_call("search", "s1")]),
        AIMessage("Here is your personalized answer."),
    ]


class ScriptedChatModel(BaseChatModel):
    """Returns a fixed sequence of AIMessages; repeats the last one when exhausted."""

    responses: list[AIMessage]
    calls: int = 0

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        base = self.responses[min(self.calls, len(self.responses) - 1)]
        # Fresh message id per turn, as a real model would produce — otherwise
        # add_messages dedupes repeated turns instead of appending them.
        msg = base.model_copy(deep=True, update={"id": f"scripted-{self.calls}"})
        self.calls += 1
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(self, tools, **kwargs) -> "ScriptedChatModel":
        return self

    @property
    def _llm_type(self) -> str:
        return "scripted"


class SlowChatModel(ScriptedChatModel):
    """Scripted model with async delays, to simulate a cold load or a hang.

    The warm-up prompt sleeps `warmup_delay` (or raises `warmup_error`) and
    does not consume a scripted response; agent call N sleeps `call_delays[N]`.
    """

    warmup_delay: float = 0.0
    warmup_error: str | None = None
    call_delays: list[float] = []

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        if len(messages) == 1 and messages[0].content == WARMUP_PROMPT:
            if self.warmup_error:
                raise ConnectionError(self.warmup_error)
            await asyncio.sleep(self.warmup_delay)
            return ChatResult(generations=[ChatGeneration(message=AIMessage("OK"))])
        if self.calls < len(self.call_delays):
            await asyncio.sleep(self.call_delays[self.calls])
        return self._generate(messages, stop, run_manager, **kwargs)
