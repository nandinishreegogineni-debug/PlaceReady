"""Embedding providers.

``local`` uses Chroma's bundled ONNX all-MiniLM-L6-v2 model: free, runs on CPU
and needs no API key (the ~80 MB model downloads once on first use).
``hash`` is a dependency-free lexical fallback used when nothing else is
available (for example in CI or fully offline machines).
"""

from __future__ import annotations

import logging
import math
import re
import zlib
from typing import Protocol

from app.config import Settings

log = logging.getLogger(__name__)


class Embedder(Protocol):
    slug: str
    label: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HashEmbedder:
    """Feature-hashed unigram + bigram vectors (stable across processes)."""

    slug = "hash"
    label = "Hashing (offline fallback)"

    def __init__(self, dim: int = 512):
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        tokens = re.findall(r"[a-z0-9+#.]+", text.lower())
        features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
        vec = [0.0] * self.dim
        for feature in features:
            h = zlib.crc32(feature.encode())
            vec[h % self.dim] += 1.0 if (h >> 16) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class OnnxMiniLMEmbedder:
    slug = "minilm"
    label = "all-MiniLM-L6-v2 (local ONNX)"

    def __init__(self):
        from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

        self._fn = ONNXMiniLM_L6_V2()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [list(map(float, v)) for v in self._fn(texts)]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class LangChainEmbedder:
    def __init__(self, embeddings, slug: str, label: str):
        self._emb = embeddings
        self.slug = slug
        self.label = label

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._emb.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._emb.embed_query(text)


def _build(provider: str, settings: Settings) -> Embedder:
    if provider == "hash":
        return HashEmbedder()
    if provider == "local":
        return OnnxMiniLMEmbedder()
    if provider == "openai":
        from langchain_openai import OpenAIEmbeddings

        emb = OpenAIEmbeddings(
            model=settings.openai_embedding_model,
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
        )
        return LangChainEmbedder(emb, f"openai-{_slug(settings.openai_embedding_model)}", settings.openai_embedding_model)
    if provider == "google":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        emb = GoogleGenerativeAIEmbeddings(model=settings.google_embedding_model, google_api_key=settings.google_api_key)
        return LangChainEmbedder(emb, f"google-{_slug(settings.google_embedding_model)}", settings.google_embedding_model)
    if provider == "ollama":
        from langchain_ollama import OllamaEmbeddings

        emb = OllamaEmbeddings(model=settings.ollama_embedding_model, base_url=settings.ollama_base_url)
        return LangChainEmbedder(emb, f"ollama-{_slug(settings.ollama_embedding_model)}", settings.ollama_embedding_model)
    raise ValueError(f"Unknown embedding provider: {provider}")


def build_embedder(settings: Settings) -> Embedder:
    """Create the configured embedder; ``auto`` tries local ONNX then hashing."""
    candidates = ["local", "hash"] if settings.embedding_provider == "auto" else [settings.embedding_provider]
    last_error: Exception | None = None
    for provider in candidates:
        try:
            embedder = _build(provider, settings)
            embedder.embed_query("warm up")  # fail fast (downloads, bad keys)
            log.info("Embeddings: %s", embedder.label)
            return embedder
        except Exception as exc:  # pragma: no cover - depends on environment
            last_error = exc
            log.warning("Embedding provider '%s' unavailable: %s", provider, exc)
    raise RuntimeError(f"No embedding provider could be started: {last_error}")


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:40]
