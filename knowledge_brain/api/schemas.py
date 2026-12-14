"""Request and response schemas for the public API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from knowledge_brain.answer.models import AnswerConfidence


class HealthResponse(BaseModel):
    """Process, database, and knowledge inventory status."""

    status: str
    database: str
    environment: str
    last_sync_at: datetime | None = None
    article_count: int = 0
    chunk_count: int = 0


class AskRequest(BaseModel):
    """Question payload for the Knowledge Brain QA endpoint."""

    question: str = Field(..., min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    category: str | None = None
    folder: str | None = None
    include_images: bool = True
    max_distance: float | None = Field(default=None, ge=0.0, le=2.0)

    @field_validator("question")
    @classmethod
    def _validate_non_blank_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("question must not be blank")
        return cleaned


class CitationResponse(BaseModel):
    """Verified source citation grounded in RetrievedChunk metadata."""

    article_id: str | None = None
    title: str | None = None
    section_heading: str | None = None
    source_url: str
    chunk_kind: str
    distance: float
    image_src: str | None = None
    image_alt: str | None = None


class RetrievalRelevanceResponse(BaseModel):
    """Objective retrieval telemetry kept separate from model-reported confidence."""

    best_distance: float | None = None
    retrieved_chunks: int
    retrieval_ms: float
    embedding_model: str


class AskResponse(BaseModel):
    """Structured Knowledge Brain answer with verified citations and abstention status."""

    question: str
    answer: str
    abstained: bool
    abstention_reason: str | None = None
    answer_confidence: AnswerConfidence = Field(
        description=(
            "Qualitative, uncalibrated model-reported confidence label "
            "(not a calibrated probability)."
        )
    )
    retrieval_relevance: RetrievalRelevanceResponse
    citations: list[CitationResponse]
    model_name: str
    generation_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None
