"""ChromaDB-backed vector store for schema DDL and few-shot examples."""

from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from backend.config import Settings, get_settings
from backend.rag.embeddings import embed_query, embed_texts

logger = logging.getLogger(__name__)

COLLECTION_NAME = "sql_rag"


class VectorStore:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        Path(self.settings.chroma_persist_dir).mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(
            path=self.settings.chroma_persist_dir,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._collection = self._client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )

    @property
    def count(self) -> int:
        return self._collection.count()

    def add_documents(
        self,
        documents: list[str],
        metadatas: list[dict[str, Any]] | None = None,
        ids: list[str] | None = None,
    ) -> list[str]:
        if not documents:
            return []

        metadatas = metadatas or [{} for _ in documents]
        if ids is None:
            ids = [
                hashlib.sha256(doc.encode("utf-8")).hexdigest()[:24]
                for doc in documents
            ]

        embeddings = embed_texts(documents)
        # Upsert so re-indexing is idempotent
        self._collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
        )
        logger.info("Upserted %d documents into vector store", len(documents))
        return ids

    def query(
        self,
        text: str,
        *,
        top_k: int | None = None,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        k = top_k or self.settings.top_k_retrieval
        if self.count == 0:
            return []

        embedding = embed_query(text)
        kwargs: dict[str, Any] = {
            "query_embeddings": [embedding],
            "n_results": min(k, self.count),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where

        results = self._collection.query(**kwargs)
        docs: list[dict[str, Any]] = []
        documents = (results.get("documents") or [[]])[0]
        metadatas = (results.get("metadatas") or [[]])[0]
        distances = (results.get("distances") or [[]])[0]

        for doc, meta, dist in zip(documents, metadatas, distances):
            docs.append(
                {
                    "content": doc or "",
                    "metadata": meta or {},
                    "score": round(1.0 - float(dist), 4) if dist is not None else None,
                }
            )
        return docs

    def list_schema_names(self) -> list[str]:
        if self.count == 0:
            return []
        # Pull a reasonable batch of metadatas
        data = self._collection.get(include=["metadatas"], limit=min(self.count, 5000))
        names: set[str] = set()
        for meta in data.get("metadatas") or []:
            if meta and meta.get("schema_name"):
                names.add(str(meta["schema_name"]))
        return sorted(names)

    def clear(self) -> None:
        self._client.delete_collection(COLLECTION_NAME)
        self._collection = self._client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )


_store: VectorStore | None = None


def get_vector_store() -> VectorStore:
    global _store
    if _store is None:
        _store = VectorStore()
    return _store


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 100) -> list[str]:
    """Simple character-based chunking for long DDL / docs."""
    text = text.strip()
    if len(text) <= chunk_size:
        return [text] if text else []

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(0, end - overlap)
    return chunks


def new_id(prefix: str = "doc") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"
