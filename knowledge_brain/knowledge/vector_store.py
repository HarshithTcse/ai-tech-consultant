"""ChromaDB vector store wrapper with idempotent upserts and clean lifecycle."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import chromadb

from knowledge_brain.knowledge.chunker import KnowledgeChunk


class VectorStoreError(Exception):
    """Raised when ChromaDB vector persistence or querying fails."""


@dataclass(frozen=True, slots=True)
class VectorSearchHit:
    """Single nearest-neighbor search match returned by a VectorStore."""

    chroma_id: str
    document: str
    distance: float
    metadata: dict[str, str | int | float | bool]


class VectorStore(Protocol):
    """Protocol abstracting vector store operations."""

    def upsert_chunks(
        self,
        chunks: Sequence[KnowledgeChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> None:
        """Idempotently upsert chunk documents, embeddings, and metadata."""

    def delete_ids(self, ids: Sequence[str]) -> None:
        """Delete specific vector IDs from the store."""

    def get_ids_for_article(self, article_db_id: int) -> list[str]:
        """List all vector IDs currently stored for a given SQLite article ID."""

    def delete_by_article_db_id(self, article_db_id: int) -> None:
        """Delete all vector IDs associated with a SQLite article ID."""

    def query(
        self,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[VectorSearchHit]:
        """Return up to top_k closest hits matching optional metadata filters."""

    def count(self) -> int:
        """Return total number of stored vectors."""


def build_chroma_where(filters: dict[str, Any] | None) -> dict[str, Any] | None:
    """Convert flat key=value filters into Chroma's single/compound where syntax."""
    if not filters:
        return None
    items = [(k, v) for k, v in filters.items() if v is not None]
    if not items:
        return None
    if len(items) == 1:
        key, value = items[0]
        return {key: value}
    return {"$and": [{key: value} for key, value in items]}


class ChromaVectorStore:
    """ChromaDB-backed VectorStore using cosine distance."""

    def __init__(
        self,
        *,
        client: Any | None = None,
        persist_directory: Path | str | None = None,
        collection_name: str = "knowledge_brain",
    ) -> None:
        if client is not None:
            self._client = client
            self._owns_client = False
        elif persist_directory is not None:
            path = Path(persist_directory)
            path.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(path))
            self._owns_client = True
        else:
            self._client = chromadb.EphemeralClient()
            self._owns_client = True

        self.collection_name = collection_name
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def close(self) -> None:
        """Release underlying Chroma system resources (important on Windows)."""
        if self._owns_client:
            system = getattr(self._client, "_system", None)
            if system is not None and hasattr(system, "stop"):
                system.stop()

    def __enter__(self) -> ChromaVectorStore:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def upsert_chunks(
        self,
        chunks: Sequence[KnowledgeChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError(
                f"Chunk count ({len(chunks)}) does not match embedding count ({len(embeddings)})"
            )
        if not chunks:
            return

        try:
            self._collection.upsert(
                ids=[chunk.chroma_id for chunk in chunks],
                embeddings=[list(vec) for vec in embeddings],
                documents=[chunk.text for chunk in chunks],
                metadatas=[chunk.to_chroma_metadata() for chunk in chunks],
            )
        except Exception as exc:
            raise VectorStoreError(f"Chroma upsert failed: {exc}") from exc

    def delete_ids(self, ids: Sequence[str]) -> None:
        id_list = [item for item in ids if item]
        if not id_list:
            return
        try:
            self._collection.delete(ids=id_list)
        except Exception as exc:
            raise VectorStoreError(f"Chroma delete_ids failed: {exc}") from exc

    def get_ids_for_article(self, article_db_id: int) -> list[str]:
        try:
            result = self._collection.get(
                where={"article_db_id": article_db_id},
                include=[],
            )
            return list(result.get("ids") or [])
        except Exception as exc:
            raise VectorStoreError(
                f"Chroma get_ids_for_article failed for article {article_db_id}: {exc}"
            ) from exc

    def delete_by_article_db_id(self, article_db_id: int) -> None:
        try:
            self._collection.delete(where={"article_db_id": article_db_id})
        except Exception as exc:
            raise VectorStoreError(
                f"Chroma delete_by_article_db_id failed for article {article_db_id}: {exc}"
            ) from exc

    def query(
        self,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[VectorSearchHit]:
        if top_k < 1:
            raise ValueError("top_k must be at least 1")

        total = self.count()
        if total == 0:
            return []

        chroma_where = build_chroma_where(where)
        try:
            if chroma_where is not None:
                matching = self._collection.get(where=chroma_where, include=[])
                matching_count = len(matching.get("ids") or [])
                if matching_count == 0:
                    return []
                n_results = min(top_k, matching_count)
            else:
                n_results = min(top_k, total)

            raw = self._collection.query(
                query_embeddings=[list(query_embedding)],
                n_results=n_results,
                where=chroma_where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:
            raise VectorStoreError(f"Chroma query failed: {exc}") from exc

        ids = (raw.get("ids") or [[]])[0]
        documents = (raw.get("documents") or [[]])[0]
        metadatas = (raw.get("metadatas") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]

        hits: list[VectorSearchHit] = []
        for idx, chroma_id in enumerate(ids):
            doc = documents[idx] if idx < len(documents) and documents[idx] else ""
            meta = metadatas[idx] if idx < len(metadatas) and metadatas[idx] else {}
            dist = float(distances[idx]) if idx < len(distances) else 1.0
            hits.append(
                VectorSearchHit(
                    chroma_id=chroma_id,
                    document=doc,
                    distance=dist,
                    metadata=dict(meta),
                )
            )
        return hits

    def count(self) -> int:
        try:
            return int(self._collection.count())
        except Exception as exc:
            raise VectorStoreError(f"Chroma count failed: {exc}") from exc
