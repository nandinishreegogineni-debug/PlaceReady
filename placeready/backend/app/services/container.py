"""Builds and holds the long-lived services (one instance per process)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.config import Settings
from app.core.embeddings import Embedder, build_embedder
from app.core.llm import build_chat_model
from app.rag.vectorstore import VectorStore
from app.services.engine import HeuristicEngine, LLMEngine
from app.services.skills import SkillTaxonomy
from app.store import SessionStore

log = logging.getLogger(__name__)


@dataclass
class Services:
    settings: Settings
    taxonomy: SkillTaxonomy
    embedder: Embedder
    store: VectorStore
    heuristic: HeuristicEngine
    engine: HeuristicEngine | LLMEngine
    sessions: SessionStore
    provider: str
    model: str | None
    analysis_graph: object = field(default=None)
    interview_graph: object = field(default=None)

    def info(self) -> dict:
        return {
            "llm": {
                "provider": self.provider,
                "model": self.model,
                "mode": "demo" if self.provider == "demo" else "llm",
                "fallbacks": getattr(self.engine, "fallback_count", 0),
            },
            "embeddings": self.embedder.label,
            "knowledge_base": {"skills": len(self.taxonomy), **self.store.stats()},
        }


def build_services(settings: Settings) -> Services:
    from app.graphs.analysis import build_analysis_graph
    from app.graphs.interview import build_interview_graph

    taxonomy = SkillTaxonomy(settings.knowledge_base_path)
    embedder = build_embedder(settings)
    store = VectorStore(settings.chroma_dir, embedder)
    store.seed_knowledge_base(taxonomy)

    heuristic = HeuristicEngine(taxonomy)
    llm = build_chat_model(settings)
    provider = settings.resolved_llm_provider()
    model = settings.resolved_model()
    engine = LLMEngine(llm, heuristic, f"{provider}:{model}") if llm is not None else heuristic

    services = Services(
        settings=settings,
        taxonomy=taxonomy,
        embedder=embedder,
        store=store,
        heuristic=heuristic,
        engine=engine,
        sessions=SessionStore(settings.sessions_dir),
        provider=provider,
        model=model if llm is not None else None,
    )
    services.analysis_graph = build_analysis_graph(services)
    services.interview_graph = build_interview_graph(services)
    return services
