"""Question answering endpoint grounded in the Knowledge Brain index."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status

from knowledge_brain.answer import (
    AnswerConfigurationError,
    AnswerGenerationError,
    KnowledgeAnswerService,
)
from knowledge_brain.api.deps import get_answer_service
from knowledge_brain.api.schemas import (
    AskRequest,
    AskResponse,
    CitationResponse,
    RetrievalRelevanceResponse,
)
from knowledge_brain.knowledge import (
    EmbeddingConfigurationError,
    EmbeddingError,
    VectorStoreError,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["knowledge"])


@router.post(
    "/ask",
    response_model=AskResponse,
    responses={
        status.HTTP_502_BAD_GATEWAY: {"description": "Upstream model or vector store error"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Required API credentials not configured"},
    },
)
def ask_question(
    payload: AskRequest,
    service: KnowledgeAnswerService = Depends(get_answer_service),
) -> AskResponse:
    kwargs: dict[str, object] = {
        "top_k": payload.top_k,
        "category": payload.category,
        "folder": payload.folder,
        "include_images": payload.include_images,
    }
    if "max_distance" in payload.model_fields_set:
        kwargs["max_distance"] = payload.max_distance

    try:
        result = service.answer_question(payload.question, **kwargs)  # type: ignore[arg-type]
    except (EmbeddingConfigurationError, AnswerConfigurationError) as exc:
        logger.warning("Ask endpoint missing required configuration: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (EmbeddingError, AnswerGenerationError, VectorStoreError) as exc:
        logger.exception("Ask endpoint upstream failure")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Knowledge retrieval or answer generation failed upstream.",
        ) from exc

    return AskResponse(
        question=result.question,
        answer=result.answer,
        abstained=result.abstained,
        abstention_reason=result.abstention_reason,
        answer_confidence=result.answer_confidence,
        retrieval_relevance=RetrievalRelevanceResponse(
            best_distance=result.retrieval_relevance.best_distance,
            retrieved_chunks=result.retrieval_relevance.retrieved_chunks,
            retrieval_ms=result.retrieval_relevance.retrieval_ms,
            embedding_model=result.retrieval_relevance.embedding_model,
        ),
        citations=[
            CitationResponse(
                article_id=citation.article_id,
                title=citation.title,
                section_heading=citation.section_heading,
                source_url=citation.source_url,
                chunk_kind=citation.chunk_kind,
                distance=citation.distance,
                image_src=citation.image_src,
                image_alt=citation.image_alt,
            )
            for citation in result.citations
        ],
        model_name=result.model_name,
        generation_ms=result.generation_ms,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )
