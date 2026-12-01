"""Application settings, loaded from environment variables or a .env file."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

ProviderName = Literal["auto", "openai", "groq", "google", "anthropic", "ollama", "demo"]
EmbeddingName = Literal["auto", "local", "openai", "google", "ollama", "hash"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(BASE_DIR / ".env", BASE_DIR.parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- LLM -------------------------------------------------------------
    llm_provider: ProviderName = "auto"
    llm_model: str | None = None  # overrides the provider default below
    llm_temperature: float | None = None  # None = provider default
    llm_timeout_seconds: int = 60

    openai_api_key: str | None = None
    openai_model: str = "gpt-5-mini"
    openai_base_url: str | None = None  # any OpenAI-compatible endpoint

    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-120b"

    google_api_key: str | None = None
    google_model: str = "gemini-3.5-flash"

    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-haiku-5-5"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"

    # ---- Embeddings / vector store ----------------------------------------
    embedding_provider: EmbeddingName = "auto"
    openai_embedding_model: str = "text-embedding-3-small"
    google_embedding_model: str = "models/gemini-embedding-001"
    ollama_embedding_model: str = "nomic-embed-text"
    chroma_dir: Path = DATA_DIR / "chroma"

    # ---- App ---------------------------------------------------------------
    sessions_dir: Path = DATA_DIR / "sessions"
    knowledge_base_path: Path = DATA_DIR / "knowledge_base" / "skills.json"
    samples_dir: Path = DATA_DIR / "samples"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    max_upload_mb: int = 5

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def resolved_llm_provider(self) -> str:
        """Pick a provider. In ``auto`` mode the first configured API key wins."""
        if self.llm_provider != "auto":
            return self.llm_provider
        for provider, key in (
            ("openai", self.openai_api_key or os.getenv("OPENAI_API_KEY")),
            ("groq", self.groq_api_key or os.getenv("GROQ_API_KEY")),
            ("google", self.google_api_key or os.getenv("GOOGLE_API_KEY")),
            ("anthropic", self.anthropic_api_key or os.getenv("ANTHROPIC_API_KEY")),
        ):
            if key:
                return provider
        return "demo"

    def resolved_model(self) -> str | None:
        provider = self.resolved_llm_provider()
        if self.llm_model:
            return self.llm_model
        return {
            "openai": self.openai_model,
            "groq": self.groq_model,
            "google": self.google_model,
            "anthropic": self.anthropic_model,
            "ollama": self.ollama_model,
        }.get(provider)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.chroma_dir.mkdir(parents=True, exist_ok=True)
    settings.sessions_dir.mkdir(parents=True, exist_ok=True)
    return settings
