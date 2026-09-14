import os

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

from agent_logging import log_event

load_dotenv()


def get_model():
    """Build the chat model from .env config.

    LLM_PROVIDER selects the backend: ollama (default), openai, or anthropic.
    The OpenAI/Anthropic providers read their API keys from the standard
    OPENAI_API_KEY / ANTHROPIC_API_KEY env vars.
    """
    provider = os.getenv("LLM_PROVIDER", "ollama").strip().lower()

    if provider == "ollama":
        # Keep the model loaded between requests so only the startup warm-up
        # pays the cold-load cost (Ollama's own default unloads after 5 min).
        kwargs = {"keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "30m")}
        base_url = os.getenv("OLLAMA_BASE_URL")
        if base_url:
            kwargs["base_url"] = base_url
        log_event(
            "llm_config",
            f"provider=ollama model={os.getenv('OLLAMA_MODEL', 'qwen2.5')}",
            provider="ollama",
            model=os.getenv("OLLAMA_MODEL", "qwen2.5"),
            base_url=base_url or "default (http://localhost:11434)",
        )
        return init_chat_model(
            os.getenv("OLLAMA_MODEL", "qwen2.5"),
            model_provider="ollama",
            temperature=0,
            **kwargs,
        )

    if provider == "openai":
        if not os.getenv("OPENAI_API_KEY"):
            raise ValueError("LLM_PROVIDER=openai but OPENAI_API_KEY is not set in the environment/.env")
        log_event("llm_config", "provider=openai", provider="openai", model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
        return init_chat_model(
            os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            model_provider="openai",
            temperature=0,
        )

    if provider == "anthropic":
        if not os.getenv("ANTHROPIC_API_KEY"):
            raise ValueError("LLM_PROVIDER=anthropic but ANTHROPIC_API_KEY is not set in the environment/.env")
        log_event(
            "llm_config", "provider=anthropic", provider="anthropic",
            model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5"),
        )
        return init_chat_model(
            os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5"),
            model_provider="anthropic",
            temperature=0,
        )

    raise ValueError(f"Unknown LLM_PROVIDER {provider!r}; expected ollama, openai, or anthropic")
