"""ChromaDB-backed retrieval for the knowledge base and per-session documents.

Two logical collections are used, both namespaced by the embedding model so
switching providers never mixes vectors of different dimensions:

* ``kb_<model>``   curated interview knowledge (concepts, questions, resources)
* ``docs_<model>`` resume and job-description chunks, filtered by session id

Collections are never deleted and recreated under the same name: on some
platforms (notably Windows) Chroma can lose the HNSW index of a collection
recreated in the same process ("Error creating hnsw segment reader: Nothing
found on disk"). Instead, when the knowledge base changes or a collection
fails a health probe, a fresh collection with a new generation suffix is
created and recorded in ``collections.json``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.core.embeddings import Embedder
from app.rag.chunking import Chunk
from app.services.skills import SkillTaxonomy

log = logging.getLogger(__name__)


@dataclass
class Hit:
    id: str
    text: str
    metadata: dict
    score: float  # cosine similarity, higher is better


class VectorStore:
    def __init__(self, persist_dir: Path, embedder: Embedder):
        self.embedder = embedder
        self.persist_dir = Path(persist_dir)
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(
            path=str(self.persist_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._manifest_path = self.persist_dir / "collections.json"
        self._manifest = self._load_manifest()
        self._kb_base = f"kb_{embedder.slug}"
        self._docs_base = f"docs_{embedder.slug}"
        self.kb = self._open(self._kb_base)
        self.docs = self._open(self._docs_base)
        if not self._healthy(self.docs):
            self.docs = self._fresh(self._docs_base)

    # ------------------------------------------------------------ collections
    def _load_manifest(self) -> dict:
        try:
            data = json.loads(self._manifest_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _save_manifest(self) -> None:
        self._manifest_path.write_text(json.dumps(self._manifest, indent=2), encoding="utf-8")

    def _get_or_create(self, name: str):
        return self.client.get_or_create_collection(name=name, metadata={"hnsw:space": "cosine"}, embedding_function=None)

    def _open(self, base: str):
        name = self._manifest.get(base, {}).get("name", base)
        return self._get_or_create(name)

    def _fresh(self, base: str, fingerprint: str | None = None):
        name = f"{base}_{int(time.time() * 1000) % 10**10}"
        log.warning("Creating a fresh Chroma collection '%s'", name)
        self._manifest[base] = {"name": name, "fingerprint": fingerprint}
        self._save_manifest()
        return self._get_or_create(name)

    def _healthy(self, collection) -> bool:
        """Run one real query: catches collections whose on-disk index is broken."""
        try:
            if collection.count() == 0:
                return True
            collection.query(query_embeddings=[self.embedder.embed_query("health check")], n_results=1)
            return True
        except Exception as exc:
            log.warning("Chroma collection '%s' failed its health check: %s", collection.name, exc)
            return False

    # ------------------------------------------------------------ knowledge base
    def seed_knowledge_base(self, taxonomy: SkillTaxonomy) -> int:
        ids, texts, metas = [], [], []
        for entry in taxonomy.entries:
            overview = (
                f"{entry.name} ({entry.category}). Key concepts: {'; '.join(entry.concepts)}. "
                f"Learning resources: {'; '.join(r.title for r in entry.resources)}."
            )
            ids.append(f"{entry.id}::overview")
            texts.append(overview)
            metas.append({"skill_id": entry.id, "skill": entry.name, "category": entry.category, "type": "overview", "difficulty": 0})
            for i, q in enumerate(entry.questions):
                ids.append(f"{entry.id}::q{i}")
                texts.append(f"Interview question on {entry.name} (difficulty {q.difficulty}/5): {q.q}\nA strong answer covers: {'; '.join(q.points)}.")
                metas.append({"skill_id": entry.id, "skill": entry.name, "category": entry.category, "type": "question", "difficulty": q.difficulty})

        fingerprint = hashlib.sha1(json.dumps([ids, texts]).encode()).hexdigest()
        record = self._manifest.get(self._kb_base, {})
        if record.get("fingerprint") == fingerprint and self.kb.count() == len(ids) and self._healthy(self.kb):
            return len(ids)

        # New, changed or broken knowledge base: index into a brand-new collection.
        self.kb = self._fresh(self._kb_base, fingerprint=None)
        log.info("Indexing knowledge base: %d documents", len(ids))
        batch = 64
        for start in range(0, len(ids), batch):
            chunk_texts = texts[start : start + batch]
            self.kb.upsert(
                ids=ids[start : start + batch],
                documents=chunk_texts,
                metadatas=metas[start : start + batch],
                embeddings=self.embedder.embed_documents(chunk_texts),
            )
        self._manifest[self._kb_base]["fingerprint"] = fingerprint
        self._save_manifest()
        return len(ids)

    def search_kb(self, query: str, k: int = 4, skill_id: str | None = None, doc_type: str | None = None) -> list[Hit]:
        filters = []
        if skill_id:
            filters.append({"skill_id": skill_id})
        if doc_type:
            filters.append({"type": doc_type})
        return self._query(self.kb, query, k, _where(filters))

    # ------------------------------------------------------------ session docs
    def add_session_chunks(self, session_id: str, source: str, chunks: list[Chunk]) -> int:
        if not chunks:
            return 0
        texts = [c.text for c in chunks]
        self.docs.upsert(
            ids=[f"{session_id}:{source}:{c.index}" for c in chunks],
            documents=texts,
            metadatas=[{"session_id": session_id, "source": source, "section": c.section, "index": c.index} for c in chunks],
            embeddings=self.embedder.embed_documents(texts),
        )
        return len(chunks)

    def delete_session(self, session_id: str) -> None:
        try:
            self.docs.delete(where={"session_id": session_id})
        except Exception as exc:  # nothing to delete, or a transient index error
            log.warning("Could not clear old chunks for session %s: %s", session_id, exc)

    def search_session(self, session_id: str, query: str, k: int = 3, source: str | None = None) -> list[Hit]:
        filters: list[dict] = [{"session_id": session_id}]
        if source:
            filters.append({"source": source})
        return self._query(self.docs, query, k, _where(filters))

    # ------------------------------------------------------------ internals
    def _query(self, collection, query: str, k: int, where: dict | None) -> list[Hit]:
        """Retrieval never takes the whole request down: on error it logs and returns no hits."""
        try:
            if collection.count() == 0:
                return []
            result = collection.query(
                query_embeddings=[self.embedder.embed_query(query)],
                n_results=k,
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:
            log.error("Chroma query on '%s' failed: %s", collection.name, exc)
            return []
        hits: list[Hit] = []
        for id_, doc, meta, dist in zip(
            result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0]
        ):
            hits.append(Hit(id=id_, text=doc or "", metadata=dict(meta or {}), score=round(1.0 - float(dist), 4)))
        return hits

    def stats(self) -> dict:
        return {
            "knowledge_base_documents": self.kb.count(),
            "session_chunks": self.docs.count(),
            "knowledge_base_healthy": self._healthy(self.kb),
        }


def _where(filters: list[dict]) -> dict | None:
    if not filters:
        return None
    if len(filters) == 1:
        return filters[0]
    return {"$and": filters}
