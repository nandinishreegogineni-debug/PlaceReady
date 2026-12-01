"""Vector store lifecycle: reuse on restart, self-healing when an index breaks."""

from __future__ import annotations

from pathlib import Path

from chromadb.api.models.Collection import Collection

from app.core.embeddings import HashEmbedder
from app.rag.vectorstore import VectorStore
from app.services.skills import SkillTaxonomy

KB = Path(__file__).resolve().parents[1] / "data" / "knowledge_base" / "skills.json"


def test_reuses_kb_across_restarts(tmp_path):
    tax = SkillTaxonomy(KB)
    first = VectorStore(tmp_path, HashEmbedder())
    first.seed_knowledge_base(tax)
    name = first.kb.name
    second = VectorStore(tmp_path, HashEmbedder())
    second.seed_knowledge_base(tax)
    assert second.kb.name == name
    assert second.search_kb("retrieval augmented generation", k=2)


def test_rebuilds_a_broken_knowledge_base(tmp_path, monkeypatch):
    tax = SkillTaxonomy(KB)
    store = VectorStore(tmp_path, HashEmbedder())
    store.seed_knowledge_base(tax)
    broken = store.kb.name

    original = Collection.query

    def flaky(self, *args, **kwargs):
        if self.name == broken:
            raise RuntimeError("Error creating hnsw segment reader: Nothing found on disk")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Collection, "query", flaky)

    # A query on the broken index degrades to "no hits" instead of crashing the request.
    assert store.search_kb("docker containers") == []

    # On the next start the broken collection is replaced by a fresh, working one.
    restarted = VectorStore(tmp_path, HashEmbedder())
    restarted.seed_knowledge_base(tax)
    assert restarted.kb.name != broken
    assert restarted.search_kb("docker containers", k=2)
    assert restarted.stats()["knowledge_base_healthy"] is True
