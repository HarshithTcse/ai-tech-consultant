"""Vector retrieval interface returning citation-bearing chunks and latency."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from knowledge_brain.knowledge.chunker import ChunkKind
from knowledge_brain.knowledge.embeddings import EmbeddingProvider
from knowledge_brain.knowledge.vector_store import VectorStore


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """Single retrieved knowledge chunk with full article and section citations."""

    chroma_id: str
    document: str
    distance: float
    article_db_id: int
    article_id: str | None
    article_url: str
    canonical_url: str | None
    title: str | None
    category: str | None
    folder: str | None
    breadcrumbs_text: str | None
    section_heading: str | None
    chunk_kind: str
    chunk_index: int
    image_analysis_id: int | None = None
    image_src: str | None = None
    image_alt: str | None = None


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """Ranked retrieval results and measured retrieval latency."""

    query: str
    hits: tuple[RetrievedChunk, ...]
    retrieval_ms: float
    embedding_model: str


class KnowledgeRetriever:
    """Embeds queries and retrieves ranked citation-rich chunks from Chroma."""

    def __init__(
        self,
        *,
        embedding_provider: EmbeddingProvider,
        vector_store: VectorStore,
    ) -> None:
        self._embedding_provider = embedding_provider
        self._vector_store = vector_store

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        category: str | None = None,
        folder: str | None = None,
        article_id: str | None = None,
        chunk_kind: ChunkKind | str | None = None,
        include_images: bool = True,
        max_distance: float | None = None,
    ) -> RetrievalResult:
        """Retrieve top_k relevant chunks matching optional metadata and distance filters."""
        cleaned_query = query.strip()
        if not cleaned_query:
            return RetrievalResult(
                query=query,
                hits=(),
                retrieval_ms=0.0,
                embedding_model=self._embedding_provider.model_name,
            )

        started = time.perf_counter()
        query_vector = self._embedding_provider.embed_texts([cleaned_query])[0]

        where: dict[str, Any] = {}
        if category is not None:
            where["category"] = category
        if folder is not None:
            where["folder"] = folder
        if article_id is not None:
            where["article_id"] = article_id

        if chunk_kind is not None:
            where["chunk_kind"] = (
                chunk_kind.value if isinstance(chunk_kind, ChunkKind) else chunk_kind
            )
        elif not include_images:
            where["chunk_kind"] = ChunkKind.TEXT.value

        raw_hits = self._vector_store.query(
            query_vector,
            top_k=top_k,
            where=where or None,
        )

        chunks: list[RetrievedChunk] = []
        for hit in raw_hits:
            if max_distance is not None and hit.distance > max_distance:
                continue
            meta = hit.metadata
            chunks.append(
                RetrievedChunk(
                    chroma_id=hit.chroma_id,
                    document=hit.document,
                    distance=hit.distance,
                    article_db_id=int(meta["article_db_id"]),
                    article_id=str(meta["article_id"]) if "article_id" in meta else None,
                    article_url=str(meta.get("article_url", "")),
                    canonical_url=(
                        str(meta["canonical_url"]) if "canonical_url" in meta else None
                    ),
                    title=str(meta["title"]) if "title" in meta else None,
                    category=str(meta["category"]) if "category" in meta else None,
                    folder=str(meta["folder"]) if "folder" in meta else None,
                    breadcrumbs_text=(
                        str(meta["breadcrumbs_text"])
                        if "breadcrumbs_text" in meta
                        else None
                    ),
                    section_heading=(
                        str(meta["section_heading"])
                        if "section_heading" in meta
                        else None
                    ),
                    chunk_kind=str(meta.get("chunk_kind", ChunkKind.TEXT.value)),
                    chunk_index=int(meta.get("chunk_index", 0)),
                    image_analysis_id=(
                        int(meta["image_analysis_id"])
                        if "image_analysis_id" in meta
                        else None
                    ),
                    image_src=str(meta["image_src"]) if "image_src" in meta else None,
                    image_alt=str(meta["image_alt"]) if "image_alt" in meta else None,
                )
            )

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return RetrievalResult(
            query=query,
            hits=tuple(chunks),
            retrieval_ms=elapsed_ms,
            embedding_model=self._embedding_provider.model_name,
        )
