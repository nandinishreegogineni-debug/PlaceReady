"""Chat-model factory. Every provider goes through LangChain's common interface,
so the rest of the code never needs to know which one is active."""

from __future__ import annotations

import logging

from langchain_core.language_models.chat_models import BaseChatModel

from app.config import Settings

log = logging.getLogger(__name__)


def build_chat_model(settings: Settings) -> BaseChatModel | None:
    """Return a configured chat model, or ``None`` for offline demo mode."""
    provider = settings.resolved_llm_provider()
    model = settings.resolved_model()
    common: dict = {"timeout": settings.llm_timeout_seconds, "max_retries": 2}
    if settings.llm_temperature is not None:
        common["temperature"] = settings.llm_temperature

    if provider == "demo":
        log.info("LLM: demo mode (heuristic engine, no API key needed)")
        return None

    if provider == "openai":
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(model=model, api_key=settings.openai_api_key, base_url=settings.openai_base_url, **common)
    elif provider == "groq":
        from langchain_groq import ChatGroq

        llm = ChatGroq(model=model, api_key=settings.groq_api_key, **common)
    elif provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        common.pop("timeout", None)
        llm = ChatGoogleGenerativeAI(model=model, google_api_key=settings.google_api_key, **common)
    elif provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        llm = ChatAnthropic(model=model, api_key=settings.anthropic_api_key, max_tokens=4096, **common)
    elif provider == "ollama":
        from langchain_ollama import ChatOllama

        common.pop("timeout", None)
        common.pop("max_retries", None)
        llm = ChatOllama(model=model, base_url=settings.ollama_base_url, **common)
    else:  # pragma: no cover - validated by Settings
        raise ValueError(f"Unknown LLM provider {provider}")

    log.info("LLM: %s / %s", provider, model)
    return llm
