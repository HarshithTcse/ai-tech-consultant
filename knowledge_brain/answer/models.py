"""Typed domain models for Stage 7 retrieval-grounded answer generation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class AnswerConfidence(str, Enum):
    """Qualitative, uncalibrated model-reported confidence level (not a probability)."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class Citation:
    """Verified citation built strictly from RetrievedChunk metadata."""

    article_id: str | None
    title: str | None
    section_heading: str | None
    source_url: str
    chunk_kind: str
    distance: float
    image_src: str | None = None
    image_alt: str | None = None


@dataclass(frozen=True, slots=True)
class RetrievalRelevance:
    """Objective retrieval telemetry kept separate from model-reported confidence."""

    best_distance: float | None
    retrieved_chunks: int
    retrieval_ms: float
    embedding_model: str


@dataclass(frozen=True, slots=True)
class GeneratedAnswer:
    """Raw structured output returned by an AnswerGenerator."""

    answer: str
    abstained: bool
    abstention_reason: str | None
    answer_confidence: AnswerConfidence
    cited_source_indices: tuple[int, ...]
    model_name: str
    generation_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    attempts: int = 1


@dataclass(frozen=True, slots=True)
class AnswerResult:
    """Complete Stage 7 answer payload combining text, citations, and relevance metrics."""

    question: str
    answer: str
    abstained: bool
    abstention_reason: str | None
    answer_confidence: AnswerConfidence
    retrieval_relevance: RetrievalRelevance
    citations: tuple[Citation, ...]
    model_name: str
    generation_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None
