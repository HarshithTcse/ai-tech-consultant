"""Offline tests for Stage 3 Knowledge Brain HTTP client and verification workflow."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import sys
from typing import Any

import httpx
import pytest

_TASK3_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = str(_TASK3_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from meeting_to_scope.config import Settings
from meeting_to_scope.knowledge_client import (
    KBAskRequest,
    KnowledgeBrainClient,
    KnowledgeBrainInvalidResponseError,
    KnowledgeBrainRequestError,
    KnowledgeBrainUnavailableError,
    form_kb_question,
    verify_requirement_with_kb,
    verify_requirements_batch,
)
from meeting_to_scope.models import (
    ImplementationMode,
    KnowledgeCheckStatus,
    Phase,
    RequirementItem,
    RequirementPriority,
    RequirementStatus,
)
from meeting_to_scope.storage import Task3Storage


def _make_settings(tmp_path: Path, *, max_retries: int = 2) -> Settings:
    return Settings(
        environment="test",
        kb_api_base_url="http://127.0.0.1:8000",
        kb_timeout_seconds=5.0,
        kb_max_retries=max_retries,
        db_path=tmp_path / "kb_test.db",
        output_dir=tmp_path / "out",
    )


def _sample_req(req_id: str = "FR-01", title: str = "Featured Members Homepage Section") -> RequirementItem:
    return RequirementItem(
        req_id=req_id,
        title=title,
        description="Display a dedicated homepage carousel highlighting Premium members.",
        evidence="Confirmed in Meeting 3.",
        category="Homepage & Visibility",
        phase=Phase.PHASE_1,
        status=RequirementStatus.CONFIRMED,
        priority=RequirementPriority.P1,
        meeting_refs=["Meeting 3, p. 1"],
    )


def _ask_payload(
    *,
    question: str = "Q",
    answer: str = "Brilliant Directories natively includes the Featured Members homepage widget.",
    abstained: bool = False,
    abstention_reason: str | None = None,
    confidence: str = "high",
    citations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    default_citation = [
        {
            "article_id": "kb-441",
            "title": "Featured Members Homepage Section",
            "section_heading": "Design Settings",
            "source_url": "https://bootstrap.brilliantdirectories.com/support/featured-members",
            "chunk_kind": "guide",
            "distance": 0.21,
            "image_src": None,
            "image_alt": None,
        }
    ]
    return {
        "question": question,
        "answer": answer,
        "abstained": abstained,
        "abstention_reason": abstention_reason,
        "answer_confidence": confidence,
        "retrieval_relevance": {
            "best_distance": 0.21 if (citations if citations is not None else default_citation) else None,
            "retrieved_chunks": len(citations if citations is not None else default_citation),
            "retrieval_ms": 14.2,
            "embedding_model": "text-embedding-3-small",
        },
        "citations": citations if citations is not None else default_citation,
        "model_name": "claude-haiku-4-5",
        "generation_ms": 420.5,
        "input_tokens": 350,
        "output_tokens": 110,
    }


def test_kb_health_and_ask_success_persists_verified_citations(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "database": "ok",
                    "environment": "local",
                    "last_sync_at": None,
                },
            )
        if request.url.path == "/ask":
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(200, json=_ask_payload(question=body["question"]))
        raise AssertionError(f"Unexpected path {request.url.path}")

    client = KnowledgeBrainClient(
        settings=_make_settings(tmp_path),
        transport=httpx.MockTransport(handler),
        retry_base_delay_seconds=0.0,
    )
    storage = Task3Storage(tmp_path / "stage3.db")
    try:
        health = client.health()
        assert health.status == "ok"
        assert health.database == "ok"

        req = _sample_req()
        outcome = verify_requirement_with_kb(req, client, storage=storage)
        assert outcome.check.status == KnowledgeCheckStatus.VERIFIED
        assert outcome.check.abstained is False
        assert len(outcome.check.citations) == 1
        assert outcome.check.citations[0].source_url.startswith("https://")
        assert outcome.support_level == "verified_native"
        assert outcome.implementation_mode == ImplementationMode.NATIVE_CONFIGURATION
        assert outcome.persisted is True

        # Idempotent re-verification does not insert duplicate KnowledgeCheck
        outcome_again = verify_requirement_with_kb(req, client, storage=storage)
        assert outcome_again.persisted is False
        assert len(storage.list_knowledge_checks()) == 1
    finally:
        client.close()
        storage.close()


def test_kb_abstention_is_preserved_and_never_treated_as_unsupported_or_verified(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json=_ask_payload(
                question=body["question"],
                answer="Insufficient verified evidence to confirm WhatsApp gateway availability.",
                abstained=True,
                abstention_reason="No matching KB chunks passed the relevance threshold.",
                confidence="none",
                citations=[],
            ),
        )

    client = KnowledgeBrainClient(
        settings=_make_settings(tmp_path),
        transport=httpx.MockTransport(handler),
        retry_base_delay_seconds=0.0,
    )
    try:
        req = _sample_req("P2-01", "WhatsApp Renewal Alerts")
        outcome = verify_requirement_with_kb(req, client)
        assert outcome.check.status == KnowledgeCheckStatus.ABSTAINED
        assert outcome.check.abstained is True
        assert "relevance threshold" in (outcome.check.abstention_reason or "")
        assert outcome.support_level == "unverified"
        assert outcome.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
        assert "does NOT prove" in outcome.explanation
    finally:
        client.close()


def test_kb_missing_citations_blocks_verified_status(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json=_ask_payload(
                question=body["question"],
                answer="Maybe supported natively.",
                abstained=False,
                confidence="medium",
                citations=[],
            ),
        )

    client = KnowledgeBrainClient(
        settings=_make_settings(tmp_path),
        transport=httpx.MockTransport(handler),
        retry_base_delay_seconds=0.0,
    )
    try:
        outcome = verify_requirement_with_kb(_sample_req(), client)
        assert outcome.check.status == KnowledgeCheckStatus.INVALID_RESPONSE
        assert outcome.support_level == "unverified"
        assert outcome.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
    finally:
        client.close()


def test_kb_retries_timeouts_and_502_503_and_handles_unavailable_422_and_bad_schema(
    tmp_path: Path,
) -> None:
    # 1. Timeout twice, succeed on 3rd attempt (within max_retries=2)
    attempts_timeout = 0

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_timeout
        attempts_timeout += 1
        if attempts_timeout < 3:
            raise httpx.ReadTimeout("Simulated KB timeout", request=request)
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json=_ask_payload(
                question=body["question"],
                answer="Supported partially via custom webhook customization.",
                confidence="medium",
            ),
        )

    flaky_client = KnowledgeBrainClient(
        settings=_make_settings(tmp_path, max_retries=2),
        transport=httpx.MockTransport(flaky_handler),
        retry_base_delay_seconds=0.0,
    )
    try:
        outcome = verify_requirement_with_kb(_sample_req(), flaky_client)
        assert attempts_timeout == 3
        assert outcome.check.status == KnowledgeCheckStatus.VERIFIED
        assert outcome.support_level == "partially_supported"
        assert outcome.implementation_mode == ImplementationMode.CUSTOM_EXTENSION
    finally:
        flaky_client.close()

    # 2. Persistent 503 -> retries exhausted -> UNAVAILABLE + UNVERIFIED_SPIKE
    calls_503 = 0

    def handler_503(request: httpx.Request) -> httpx.Response:
        nonlocal calls_503
        calls_503 += 1
        return httpx.Response(503, json={"detail": "Credentials missing"})

    client_503 = KnowledgeBrainClient(
        settings=_make_settings(tmp_path, max_retries=1),
        transport=httpx.MockTransport(handler_503),
        retry_base_delay_seconds=0.0,
    )
    try:
        outcome_503 = verify_requirement_with_kb(_sample_req(), client_503)
        assert calls_503 == 2
        assert outcome_503.check.status == KnowledgeCheckStatus.UNAVAILABLE
        assert outcome_503.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
        with pytest.raises(KnowledgeBrainUnavailableError):
            client_503.ask("Test question")
    finally:
        client_503.close()

    # 3. 502 Bad Gateway -> UNAVAILABLE
    client_502 = KnowledgeBrainClient(
        settings=_make_settings(tmp_path, max_retries=0),
        transport=httpx.MockTransport(lambda req: httpx.Response(502, json={"detail": "Bad gateway"})),
        retry_base_delay_seconds=0.0,
    )
    try:
        outcome_502 = verify_requirement_with_kb(_sample_req(), client_502)
        assert outcome_502.check.status == KnowledgeCheckStatus.UNAVAILABLE
        assert outcome_502.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
    finally:
        client_502.close()

    # 4. 422 Unprocessable Entity -> no retries, KnowledgeBrainRequestError / INVALID_RESPONSE
    calls_422 = 0

    def handler_422(request: httpx.Request) -> httpx.Response:
        nonlocal calls_422
        calls_422 += 1
        return httpx.Response(422, json={"detail": "Validation error"})

    client_422 = KnowledgeBrainClient(
        settings=_make_settings(tmp_path, max_retries=2),
        transport=httpx.MockTransport(handler_422),
        retry_base_delay_seconds=0.0,
    )
    try:
        outcome_422 = verify_requirement_with_kb(_sample_req(), client_422)
        assert calls_422 == 1
        assert outcome_422.check.status == KnowledgeCheckStatus.INVALID_RESPONSE
        with pytest.raises(KnowledgeBrainRequestError):
            client_422.ask(KBAskRequest(question="Valid length"))
    finally:
        client_422.close()

    # 5. ConnectError -> UNAVAILABLE
    client_down = KnowledgeBrainClient(
        settings=_make_settings(tmp_path, max_retries=0),
        transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ConnectError("Connection refused", request=req))),
        retry_base_delay_seconds=0.0,
    )
    try:
        outcome_down = verify_requirement_with_kb(_sample_req(), client_down)
        assert outcome_down.check.status == KnowledgeCheckStatus.UNAVAILABLE
        assert outcome_down.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
    finally:
        client_down.close()

    # 6. Invalid response schema -> INVALID_RESPONSE / KnowledgeBrainInvalidResponseError
    client_bad_schema = KnowledgeBrainClient(
        settings=_make_settings(tmp_path, max_retries=0),
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"unexpected": "shape"})),
        retry_base_delay_seconds=0.0,
    )
    try:
        outcome_bad = verify_requirement_with_kb(_sample_req(), client_bad_schema)
        assert outcome_bad.check.status == KnowledgeCheckStatus.INVALID_RESPONSE
        assert outcome_bad.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
        with pytest.raises(KnowledgeBrainInvalidResponseError):
            client_bad_schema.ask("Schema test")
    finally:
        client_bad_schema.close()


def test_kb_batch_verification_classifies_native_partial_unsupported_and_skips_excluded(
    tmp_path: Path,
) -> None:
    reqs = [
        _sample_req("FR-NATIVE", "Featured Members Carousel"),
        _sample_req("FR-UNSUP", "Automated 15-Day Grace Visibility"),
        RequirementItem(
            req_id="FR-EXCL",
            title="Verified Member Badge",
            description="Excluded badge requirement.",
            evidence="Removed in Meeting 3.",
            category="Visibility",
            phase=Phase.PHASE_1,
            status=RequirementStatus.EXCLUDED,
            priority=RequirementPriority.P2,
            meeting_refs=["Meeting 3, p. 2"],
        ),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        q = body["question"]
        if "Featured Members Carousel" in q:
            return httpx.Response(
                200,
                json=_ask_payload(
                    question=q,
                    answer="Supported natively using the Featured Members homepage widget.",
                    confidence="high",
                ),
            )
        return httpx.Response(
            200,
            json=_ask_payload(
                question=q,
                answer="Brilliant Directories does not natively support custom 15-day visibility grace periods.",
                confidence="medium",
            ),
        )

    client = KnowledgeBrainClient(
        settings=_make_settings(tmp_path),
        transport=httpx.MockTransport(handler),
        retry_base_delay_seconds=0.0,
    )
    storage = Task3Storage(tmp_path / "batch.db")
    try:
        assert "Brilliant Directories" in form_kb_question(reqs[0])
        summary = verify_requirements_batch(reqs, client, storage=storage)
        assert summary.total_checked == 2
        assert summary.verified_native_count == 1
        assert summary.unsupported_count == 1
        assert len(storage.list_knowledge_checks()) == 2
    finally:
        client.close()
        storage.close()


def test_kb_batch_short_circuits_on_502_and_marks_remaining_unverified(
    tmp_path: Path,
) -> None:
    reqs = [
        _sample_req("FR-01", "Featured Members Carousel"),
        _sample_req("FR-02", "Grace Period"),
    ]

    ask_calls_502 = 0

    def broken_502_handler(request: httpx.Request) -> httpx.Response:
        nonlocal ask_calls_502
        ask_calls_502 += 1
        return httpx.Response(502, json={"detail": "credit_balance_exhausted"})

    client_502 = KnowledgeBrainClient(
        settings=_make_settings(tmp_path, max_retries=0),
        transport=httpx.MockTransport(broken_502_handler),
        retry_base_delay_seconds=0.0,
    )
    try:
        summary_502 = verify_requirements_batch(reqs, client_502)
        assert ask_calls_502 == 1
        assert summary_502.total_checked == 2
        assert summary_502.unverified_count == 2
        assert all(
            o.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
            for o in summary_502.outcomes
        )
    finally:
        client_502.close()


def test_task3_source_has_no_direct_imports_of_task1_or_task2() -> None:
    src_files = sorted((_TASK3_ROOT / "src" / "meeting_to_scope").glob("*.py"))
    assert len(src_files) >= 5

    forbidden_roots = {"knowledge_brain", "task2_inbox_agent", "chromadb"}
    for path in src_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden_roots, f"Forbidden import {alias.name} in {path}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in forbidden_roots, f"Forbidden import from {node.module} in {path}"
