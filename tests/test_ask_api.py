"""Offline API tests for Stage 7 POST /ask endpoint and health preservation."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from fastapi.testclient import TestClient
import pytest

from knowledge_brain.answer import (
    AnswerConfidence,
    AnswerConfigurationError,
    AnswerGenerationError,
    AnswerResult,
    Citation,
    RetrievalRelevance,
)
from knowledge_brain.api.deps import get_answer_service, get_app_settings
from knowledge_brain.api.schemas import AskResponse
from knowledge_brain.config import Settings, get_settings


class _StubAnswerService:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def answer_question(self, question: str, **kwargs: Any) -> AnswerResult:
        self.calls.append({"question": question, **kwargs})
        return self._handler(question, kwargs)


def _override_service(client: TestClient, stub: Any) -> Generator[None, None, None]:
    client.app.dependency_overrides[get_answer_service] = lambda: stub  # type: ignore[attr-defined]
    try:
        yield
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def test_ask_endpoint_returns_validated_response_with_citations(
    client: TestClient,
) -> None:
    stub = _StubAnswerService(
        lambda question, _kw: AnswerResult(
            question=question,
            answer="Open My Members > Member Categories and click Import Categories CSV.",
            abstained=False,
            abstention_reason=None,
            answer_confidence=AnswerConfidence.HIGH,
            retrieval_relevance=RetrievalRelevance(
                best_distance=0.14,
                retrieved_chunks=2,
                retrieval_ms=4.5,
                embedding_model="text-embedding-3-small",
            ),
            citations=(
                Citation(
                    article_id="5000558401",
                    title="How To Import Categories Via CSV File",
                    section_heading="Step 2: Import The Category Structure",
                    source_url="https://support.brilliantdirectories.com/support/solutions/articles/5000558401-how-to-import-categories-via-csv-file",
                    chunk_kind="image",
                    distance=0.14,
                    image_src="https://cdn.example.com/import.png",
                    image_alt="Import button",
                ),
            ),
            model_name="claude-sonnet-4-6",
            generation_ms=120.0,
            input_tokens=320,
            output_tokens=48,
        )
    )

    client.app.dependency_overrides[get_answer_service] = lambda: stub  # type: ignore[attr-defined]
    try:
        response = client.post(
            "/ask",
            json={
                "question": "How do I import categories via CSV?",
                "top_k": 3,
                "category": "Section: My Members",
                "include_images": True,
            },
        )
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    assert response.status_code == 200
    parsed = AskResponse.model_validate(response.json())
    assert parsed.abstained is False
    assert parsed.answer_confidence == AnswerConfidence.HIGH
    assert parsed.retrieval_relevance.best_distance == 0.14
    assert parsed.retrieval_relevance.retrieved_chunks == 2
    assert len(parsed.citations) == 1
    assert parsed.citations[0].article_id == "5000558401"
    assert parsed.citations[0].chunk_kind == "image"
    assert stub.calls[0]["top_k"] == 3
    assert stub.calls[0]["category"] == "Section: My Members"


def test_ask_endpoint_handles_abstention_validation_and_error_states(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1) Abstention response
    abstain_stub = _StubAnswerService(
        lambda question, _kw: AnswerResult(
            question=question,
            answer="Not enough help-center information.",
            abstained=True,
            abstention_reason="No matching chunks.",
            answer_confidence=AnswerConfidence.NONE,
            retrieval_relevance=RetrievalRelevance(
                best_distance=None,
                retrieved_chunks=0,
                retrieval_ms=1.2,
                embedding_model="text-embedding-3-small",
            ),
            citations=(),
            model_name="claude-sonnet-4-6",
            generation_ms=0.0,
        )
    )
    client.app.dependency_overrides[get_answer_service] = lambda: abstain_stub  # type: ignore[attr-defined]
    try:
        res = client.post("/ask", json={"question": "What is your refund SLA?"})
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    assert res.status_code == 200
    body = res.json()
    assert body["abstained"] is True
    assert body["answer_confidence"] == "none"
    assert body["citations"] == []

    # 2) Blank question and out-of-range top_k -> 422
    assert client.post("/ask", json={"question": "   "}).status_code == 422
    assert client.post("/ask", json={"question": "ok?", "top_k": 50}).status_code == 422

    # 3) Missing API keys -> 503 without breaking /health
    monkeypatch.setenv("KB_OPENAI_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("KB_ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    get_settings.cache_clear()
    client.app.dependency_overrides[get_app_settings] = lambda: Settings(  # type: ignore[attr-defined]
        _env_file=None,
        environment="test",
        openai_api_key=None,
        anthropic_api_key=None,
    )

    try:
        assert client.get("/health").status_code == 200
        unconfigured_res = client.post("/ask", json={"question": "How do emails work?"})
        assert unconfigured_res.status_code == 503
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    # 4) Explicit AnswerConfigurationError -> 503, AnswerGenerationError -> 502
    def raise_config(_q: str, _kw: Any) -> AnswerResult:
        raise AnswerConfigurationError("missing anthropic key")

    client.app.dependency_overrides[get_answer_service] = lambda: _StubAnswerService(raise_config)  # type: ignore[attr-defined]
    try:
        assert client.post("/ask", json={"question": "hi?"}).status_code == 503
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    def raise_upstream(_q: str, _kw: Any) -> AnswerResult:
        raise AnswerGenerationError("upstream failed", attempts=3, retryable=True)

    client.app.dependency_overrides[get_answer_service] = lambda: _StubAnswerService(raise_upstream)  # type: ignore[attr-defined]
    try:
        assert client.post("/ask", json={"question": "hi?"}).status_code == 502
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]
