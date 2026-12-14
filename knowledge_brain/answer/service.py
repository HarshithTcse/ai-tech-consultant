"""Service layer orchestrating retrieval, pre-LLM abstention, and citation building."""

from __future__ import annotations

from collections.abc import Sequence

from knowledge_brain.answer.generator import AnswerGenerator
from knowledge_brain.answer.models import (
    AnswerConfidence,
    AnswerResult,
    Citation,
    RetrievalRelevance,
)
from knowledge_brain.knowledge.chunker import ChunkKind
from knowledge_brain.knowledge.retriever import KnowledgeRetriever, RetrievedChunk

_UNSET = object()


def build_verified_citations(
    chunks: Sequence[RetrievedChunk],
    cited_indices: Sequence[int],
) -> tuple[Citation, ...]:
    """Construct deduplicated Citations strictly from verified RetrievedChunk metadata.

    Out-of-range or non-positive indices are ignored so model output can never
    fabricate URLs, titles, or article IDs.
    """
    citations: list[Citation] = []
    seen_keys: set[tuple[str | None, str, str | None, str | None]] = set()

    for idx in cited_indices:
        if idx < 1 or idx > len(chunks):
            continue
        chunk = chunks[idx - 1]
        source_url = chunk.canonical_url or chunk.article_url
        dedup_key = (
            chunk.article_id,
            source_url,
            chunk.section_heading,
            chunk.image_src,
        )
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        citations.append(
            Citation(
                article_id=chunk.article_id,
                title=chunk.title,
                section_heading=chunk.section_heading,
                source_url=source_url,
                chunk_kind=chunk.chunk_kind,
                distance=chunk.distance,
                image_src=chunk.image_src,
                image_alt=chunk.image_alt,
            )
        )

    return tuple(citations)


class KnowledgeAnswerService:
    """Coordinates Stage 6 retrieval and Stage 7 Claude answer generation."""

    def __init__(
        self,
        *,
        retriever: KnowledgeRetriever,
        generator: AnswerGenerator,
        default_top_k: int = 5,
        default_max_distance: float | None = 0.75,
    ) -> None:
        self._retriever = retriever
        self._generator = generator
        self._default_top_k = default_top_k
        self._default_max_distance = default_max_distance

    def answer_question(
        self,
        question: str,
        *,
        top_k: int | None = None,
        category: str | None = None,
        folder: str | None = None,
        chunk_kind: ChunkKind | str | None = None,
        include_images: bool = True,
        max_distance: float | None | object = _UNSET,
    ) -> AnswerResult:
        """Retrieve relevant help-center chunks and produce a grounded answer or abstention."""
        cleaned_question = question.strip()
        if not cleaned_question:
            raise ValueError("Question must not be empty.")

        effective_top_k = top_k if top_k is not None else self._default_top_k
        effective_max_distance: float | None = (
            self._default_max_distance
            if max_distance is _UNSET
            else max_distance  # type: ignore[assignment]
        )

        retrieval_result = self._retriever.retrieve(
            cleaned_question,
            top_k=effective_top_k,
            category=category,
            folder=folder,
            chunk_kind=chunk_kind,
            include_images=include_images,
            max_distance=effective_max_distance,
        )

        hits = retrieval_result.hits
        best_distance = min((hit.distance for hit in hits), default=None)
        relevance = RetrievalRelevance(
            best_distance=best_distance,
            retrieved_chunks=len(hits),
            retrieval_ms=retrieval_result.retrieval_ms,
            embedding_model=retrieval_result.embedding_model,
        )

        # Pre-LLM abstention gate when retrieval returns no sufficiently relevant chunks
        if not hits:
            return AnswerResult(
                question=cleaned_question,
                answer=(
                    "I don't have enough relevant information in the Brilliant Directories "
                    "help center to answer that question."
                ),
                abstained=True,
                abstention_reason="No sufficiently relevant help-center chunks were retrieved.",
                answer_confidence=AnswerConfidence.NONE,
                retrieval_relevance=relevance,
                citations=(),
                model_name=self._generator.model_name,
                generation_ms=0.0,
            )

        generated = self._generator.generate(cleaned_question, hits)
        if generated.abstained:
            return AnswerResult(
                question=cleaned_question,
                answer=generated.answer
                or "I don't have enough information in the retrieved articles to answer that.",
                abstained=True,
                abstention_reason=generated.abstention_reason
                or "Retrieved context was insufficient to answer the question.",
                answer_confidence=AnswerConfidence.NONE,
                retrieval_relevance=relevance,
                citations=(),
                model_name=generated.model_name,
                generation_ms=generated.generation_ms,
                input_tokens=generated.input_tokens,
                output_tokens=generated.output_tokens,
            )

        citations = build_verified_citations(hits, generated.cited_source_indices)
        if not citations:
            return AnswerResult(
                question=cleaned_question,
                answer=(
                    "I could not verify supporting citations from the retrieved "
                    "help-center documentation for this question."
                ),
                abstained=True,
                abstention_reason="Answer lacked valid verified source citations.",
                answer_confidence=AnswerConfidence.NONE,
                retrieval_relevance=relevance,
                citations=(),
                model_name=generated.model_name,
                generation_ms=generated.generation_ms,
                input_tokens=generated.input_tokens,
                output_tokens=generated.output_tokens,
            )

        return AnswerResult(
            question=cleaned_question,
            answer=generated.answer,
            abstained=False,
            abstention_reason=None,
            answer_confidence=generated.answer_confidence,
            retrieval_relevance=relevance,
            citations=citations,
            model_name=generated.model_name,
            generation_ms=generated.generation_ms,
            input_tokens=generated.input_tokens,
            output_tokens=generated.output_tokens,
        )
