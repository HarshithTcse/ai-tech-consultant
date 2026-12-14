"""FastAPI dependencies."""

from collections.abc import Generator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from knowledge_brain.answer import ClaudeAnswerGenerator, KnowledgeAnswerService
from knowledge_brain.config import Settings, get_settings
from knowledge_brain.knowledge import (
    KnowledgeRetriever,
    OpenAIEmbeddingProvider,
    VectorStore,
)


def get_app_settings() -> Settings:
    return get_settings()


def get_db(request: Request) -> Generator[Session, None, None]:
    session_factory = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def get_vector_store(request: Request) -> VectorStore:
    return request.app.state.vector_store  # type: ignore[no-any-return]


def get_answer_service(
    vector_store: VectorStore = Depends(get_vector_store),
    settings: Settings = Depends(get_app_settings),
) -> KnowledgeAnswerService:
    embedding_provider = OpenAIEmbeddingProvider(
        api_key=settings.openai_api_key,
        model_name=settings.openai_embedding_model,
        dimensions=settings.openai_embedding_dimensions,
        batch_size=settings.embedding_batch_size,
        max_attempts=settings.embedding_max_attempts,
        base_backoff_seconds=settings.embedding_backoff_seconds,
    )
    retriever = KnowledgeRetriever(
        embedding_provider=embedding_provider,
        vector_store=vector_store,
    )
    generator = ClaudeAnswerGenerator(
        api_key=settings.anthropic_api_key,
        model_name=settings.claude_answer_model,
        max_tokens=settings.answer_max_tokens,
        max_attempts=settings.answer_max_attempts,
        base_backoff_seconds=settings.answer_backoff_seconds,
    )
    return KnowledgeAnswerService(
        retriever=retriever,
        generator=generator,
        default_top_k=settings.answer_top_k,
        default_max_distance=settings.answer_max_distance,
    )
