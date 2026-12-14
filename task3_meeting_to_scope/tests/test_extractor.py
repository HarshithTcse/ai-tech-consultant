"""Offline unit tests for Stage 2 ClaudeClient, requirement extraction, and SQLite persistence."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest
from pydantic import SecretStr

_TASK3_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = str(_TASK3_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from meeting_to_scope.config import ConfigurationError, Settings
from meeting_to_scope.extractor import (
    ChunkExtractionResponse,
    extract_and_save_transcript,
    extract_from_document,
    save_extraction_result,
)
from meeting_to_scope.ingestion import ingest_transcript
from meeting_to_scope.llm_client import (
    ClaudeAPIError,
    ClaudeClient,
    ClaudeResponseValidationError,
)
from meeting_to_scope.models import Phase, RequirementPriority, RequirementStatus, RequirementType
from meeting_to_scope.storage import Task3Storage


def _make_fake_response(payload: dict[str, Any] | str, *, wrap_fence: bool = False) -> SimpleNamespace:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    if wrap_fence:
        text = f"```json\n{text}\n```"
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


class _StubMessages:
    def __init__(self, outcomes: list[Any]) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if not self._outcomes:
            raise AssertionError("No remaining stubbed Claude responses")
        item = self._outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(kwargs)
        return item


class _StubAnthropicSDK:
    def __init__(self, outcomes: list[Any]) -> None:
        self.messages = _StubMessages(outcomes)


def _test_settings(tmp_path: Path, *, with_key: bool = True) -> Settings:
    return Settings(
        environment="test",
        anthropic_api_key=SecretStr("sk-ant-test-secret-do-not-leak-12345") if with_key else None,
        claude_reasoning_model="claude-sonnet-4-6",
        claude_max_retries=2,
        db_path=tmp_path / "task3_test.db",
        output_dir=tmp_path / "outputs",
    )


def test_claude_client_missing_api_key_fails_without_fabricating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("M2S_ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings = _test_settings(tmp_path, with_key=False)
    client = ClaudeClient(settings=settings)

    with pytest.raises(ConfigurationError, match="Anthropic API key"):
        client.create_structured_message(
            system_prompt="Extract JSON",
            user_prompt="Transcript",
            response_model=ChunkExtractionResponse,
        )


def test_claude_client_handles_retries_failures_redaction_and_validation(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path, with_key=True)
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    # 1. Transient timeout once, then valid fenced JSON response succeeds on Sonnet 4.6
    sdk_retry = _StubAnthropicSDK(
        [
            anthropic.APITimeoutError(request=req),
            _make_fake_response(
                {
                    "meeting_summary": "Initial discovery",
                    "participants": ["Client", "Consultant"],
                    "requirements": [],
                    "open_decisions": [],
                    "conflicts": [],
                },
                wrap_fence=True,
            ),
        ]
    )
    client_retry = ClaudeClient(settings=settings, sdk_client=sdk_retry, retry_base_delay_seconds=0.0)
    parsed = client_retry.create_structured_message(
        system_prompt="sys",
        user_prompt="user",
        response_model=ChunkExtractionResponse,
    )
    assert parsed.meeting_summary == "Initial discovery"
    assert len(sdk_retry.messages.calls) == 2
    assert sdk_retry.messages.calls[0]["model"] == "claude-sonnet-4-6"

    # 2. Non-transient 401/400 fails immediately without retrying and redacts leaked key
    resp_401 = httpx.Response(status_code=401, request=req)
    sdk_auth_err = _StubAnthropicSDK(
        [
            anthropic.AuthenticationError(
                message="Invalid key sk-ant-test-secret-do-not-leak-12345",
                response=resp_401,
                body=None,
            )
        ]
    )
    client_auth = ClaudeClient(settings=settings, sdk_client=sdk_auth_err, retry_base_delay_seconds=0.0)
    with pytest.raises(ClaudeAPIError) as exc_info:
        client_auth.create_structured_message(
            system_prompt="sys",
            user_prompt="user",
            response_model=ChunkExtractionResponse,
        )
    assert len(sdk_auth_err.messages.calls) == 1
    assert "sk-ant-test-secret-do-not-leak-12345" not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)

    # 3. Malformed JSON or schema mismatch raises ClaudeResponseValidationError
    sdk_bad_json = _StubAnthropicSDK([_make_fake_response("not json at all")])
    client_bad_json = ClaudeClient(settings=settings, sdk_client=sdk_bad_json, retry_base_delay_seconds=0.0)
    with pytest.raises(ClaudeResponseValidationError, match="invalid JSON"):
        client_bad_json.create_structured_message(
            system_prompt="sys",
            user_prompt="user",
            response_model=ChunkExtractionResponse,
        )

    sdk_bad_schema = _StubAnthropicSDK(
        [_make_fake_response({"requirements": [{"title": "Missing required fields"}]})]
    )
    client_bad_schema = ClaudeClient(settings=settings, sdk_client=sdk_bad_schema, retry_base_delay_seconds=0.0)
    with pytest.raises(ClaudeResponseValidationError, match="schema validation"):
        client_bad_schema.create_structured_message(
            system_prompt="sys",
            user_prompt="user",
            response_model=ChunkExtractionResponse,
        )

    # 4. Low credit balance fails immediately with friendly message and zero retries
    resp_400 = httpx.Response(status_code=400, request=req)
    sdk_credit_err = _StubAnthropicSDK(
        [
            anthropic.BadRequestError(
                message="Your credit balance is too low to access the Anthropic API.",
                response=resp_400,
                body=None,
            )
        ]
    )
    client_credit = ClaudeClient(settings=settings, sdk_client=sdk_credit_err, retry_base_delay_seconds=0.0)
    with pytest.raises(ClaudeAPIError, match="credits are unavailable"):
        client_credit.create_structured_message(
            system_prompt="sys",
            user_prompt="user",
            response_model=ChunkExtractionResponse,
        )
    assert len(sdk_credit_err.messages.calls) == 1


def test_extractor_preserves_open_decisions_conflicts_and_provenance(tmp_path: Path) -> None:
    transcript = tmp_path / "meeting_02.md"
    transcript.write_text(
        "# Meeting 2: Scope Review\n\n"
        "## Grace Period & Pricing\n"
        "Client: Visitors should still see directory listings by category and area.\n"
        "Consultant: Could we try 15 or 30 days grace period and maybe Rs 2000 for Premium?\n"
        "Client: Not decided yet — committee needs to confirm the grace days and exact pricing.\n\n"
        "## Offline Payments\n"
        "Client: Staff will record cheque or cash payments received at the office.\n",
        encoding="utf-8",
    )
    doc = ingest_transcript(transcript, meeting_number=2)

    stub_payload = {
        "meeting_summary": "Reviewed directory filtering, offline payments, grace period, and pricing.",
        "participants": ["Association Representative", "Consultant"],
        "requirements": [
            {
                "title": "Public directory category and area search",
                "description": "Allow visitors to search businesses by category and area.",
                "evidence": "Visitors should still see directory listings by category and area.",
                "kind": "FUNCTIONAL",
                "domain_category": "Public Directory",
                "phase": "PHASE_1",
                "status": "CONFIRMED",
                "priority": "P0",
                "is_suggestion_only": False,
                "is_preliminary_number": False,
                "confidence": 0.95,
                "page_numbers": [1],
            },
            {
                "title": "Premium plan annual pricing",
                "description": "Illustrative Rs 2000 annual fee for Premium tier.",
                "evidence": "Could we try maybe Rs 2000 for Premium? Not decided yet.",
                "kind": "BUSINESS_RULE",
                "domain_category": "Membership Plans",
                "phase": "PHASE_1",
                # Intentionally try marking CONFIRMED from LLM to prove guardrails downgrade to OPEN.
                "status": "CONFIRMED",
                "priority": "TBD",
                "is_suggestion_only": True,
                "is_preliminary_number": True,
                "confidence": 0.65,
                "page_numbers": [1],
            },
            {
                "title": "Data import spreadsheet risk",
                "description": "Existing member spreadsheets may contain inconsistent columns.",
                "evidence": "Member spreadsheet records need review before import.",
                "kind": "RISK",
                "domain_category": "Data Migration",
                "phase": "PHASE_1",
                "status": "OPEN",
                "priority": "P1",
                "confidence": 0.85,
                "page_numbers": [1],
            },
        ],
        "open_decisions": [
            {
                "topic": "Grace Period Duration",
                "question": "Should the unpaid membership grace period be 15 or 30 days?",
                "current_status_note": "Committee has not decided between 15 or 30 days.",
                "phase": "PHASE_1",
                "blocking_modules": ["Membership Lifecycle"],
                "page_numbers": [1],
            }
        ],
        "conflicts": [
            {
                "topic": "Grace period visibility",
                "statement_a": "Keep expired listings visible during grace period",
                "statement_b": "Hide expired listings immediately upon expiry",
                "resolution_status": "UNRESOLVED",
                "notes": "Two committee members disagreed in meeting 2; kept open.",
                "page_numbers": [1],
            }
        ],
    }

    sdk = _StubAnthropicSDK([_make_fake_response(stub_payload)])
    client = ClaudeClient(settings=_test_settings(tmp_path), sdk_client=sdk, retry_base_delay_seconds=0.0)
    result = extract_from_document(doc, client, meeting_number=2)

    assert "<untrusted_transcript>" in sdk.messages.calls[0]["messages"][0]["content"]
    assert result.meeting.meeting_id == "MTG-002"
    assert result.meeting.meeting_number == 2
    assert len(result.requirements) == 3

    by_title = {r.title: r for r in result.requirements}
    assert by_title["Public directory category and area search"].status == RequirementStatus.CONFIRMED
    assert by_title["Public directory category and area search"].meeting_refs == ["Meeting 2, p. 1"]

    # Guardrail forced suggestion + preliminary number from CONFIRMED -> OPEN
    pricing_req = by_title["Premium plan annual pricing"]
    assert pricing_req.status == RequirementStatus.OPEN
    assert pricing_req.category == "BUSINESS_RULE: Membership Plans"
    assert pricing_req.req_type == RequirementType.FUNCTIONAL
    assert "Preliminary" in (pricing_req.uncertainty_note or "")

    risk_req = by_title["Data import spreadsheet risk"]
    assert risk_req.req_type == RequirementType.NON_FUNCTIONAL
    assert risk_req.category == "RISK: Data Migration"

    # Both explicit OPEN decision and conflict-generated OPEN decision are preserved
    assert len(result.conflicts) == 1
    assert len(result.open_decisions) == 2
    assert all(d.status == RequirementStatus.OPEN for d in result.open_decisions)


def test_extractor_cross_chunk_conflict_forces_open_and_preserves_both_statements(
    tmp_path: Path,
) -> None:
    transcript = tmp_path / "meeting_01_conflict.txt"
    transcript.write_text(
        "1. Search Filters\n"
        + ("Visitors should search businesses by neighbourhood and area.\n" * 6)
        + "\n2. Search Scope Clarifications\n"
        + ("Wait, maybe skip area search in Phase 1 if it complicates setup.\n" * 6),
        encoding="utf-8",
    )
    doc = ingest_transcript(transcript, meeting_number=1)

    chunk_1_resp = _make_fake_response(
        {
            "requirements": [
                {
                    "title": "Neighbourhood search filter",
                    "description": "Include neighbourhood filtering in Phase 1 directory.",
                    "evidence": "Visitors should search businesses by neighbourhood and area.",
                    "kind": "FUNCTIONAL",
                    "domain_category": "Public Directory",
                    "phase": "PHASE_1",
                    "status": "CONFIRMED",
                    "priority": "P0",
                }
            ]
        }
    )
    chunk_2_resp = _make_fake_response(
        {
            "requirements": [
                {
                    "title": "Neighbourhood search filter",
                    "description": "Defer neighbourhood filtering out of Phase 1.",
                    "evidence": "Maybe skip area search in Phase 1 if it complicates setup.",
                    "kind": "FUNCTIONAL",
                    "domain_category": "Public Directory",
                    "phase": "PHASE_1",
                    "status": "OPEN",
                    "priority": "TBD",
                    "is_suggestion_only": True,
                }
            ]
        }
    )

    sdk = _StubAnthropicSDK([chunk_1_resp, chunk_2_resp])
    client = ClaudeClient(settings=_test_settings(tmp_path), sdk_client=sdk, retry_base_delay_seconds=0.0)
    result = extract_from_document(doc, client, meeting_number=1, chunk_size=420, chunk_overlap=0)

    assert result.chunks_processed >= 2
    assert len(result.requirements) == 1
    req = result.requirements[0]
    assert req.status == RequirementStatus.OPEN
    assert "Visitors should search businesses by neighbourhood" in req.evidence
    assert "Maybe skip area search in Phase 1" in req.evidence
    assert len(result.conflicts) == 1
    assert result.conflicts[0].topic == "Neighbourhood search filter"


def test_duplicate_meeting_reprocessing_avoids_duplicate_sqlite_records(tmp_path: Path) -> None:
    transcript = tmp_path / "meeting_03.txt"
    transcript.write_text(
        "MEETING 3 VALIDATION\n\n"
        "1. Roles\n"
        "Client: Only the owner and treasurer can approve financial actions.\n"
        "2. Open Item\n"
        "Client: Final subscription pricing will be decided before launch.\n",
        encoding="utf-8",
    )

    payload = {
        "meeting_summary": "Role permissions confirmed; pricing stays open.",
        "participants": ["Owner", "Treasurer", "Consultant"],
        "requirements": [
            {
                "title": "Financial action role restriction",
                "description": "Restrict billing and refund actions to Owner and Treasurer roles.",
                "evidence": "Only the owner and treasurer can approve financial actions.",
                "kind": "BUSINESS_RULE",
                "domain_category": "Access Control",
                "phase": "PHASE_1",
                "status": "CONFIRMED",
                "priority": "P0",
                "page_numbers": [1],
            }
        ],
        "open_decisions": [
            {
                "topic": "Subscription Pricing",
                "question": "What are final Basic and Premium prices?",
                "current_status_note": "Will be decided before launch.",
                "phase": "PHASE_1",
                "blocking_modules": ["Payments"],
                "page_numbers": [1],
            }
        ],
        "conflicts": [],
    }

    db_path = tmp_path / "isolated_task3.db"
    storage = Task3Storage(db_path)
    try:
        sdk_1 = _StubAnthropicSDK([_make_fake_response(payload)])
        client_1 = ClaudeClient(settings=_test_settings(tmp_path), sdk_client=sdk_1, retry_base_delay_seconds=0.0)
        _, summary_1 = extract_and_save_transcript(
            transcript, storage=storage, llm_client=client_1, meeting_number=3
        )
        assert summary_1.meeting_saved is True
        assert summary_1.meeting_skipped is False
        assert summary_1.requirements_saved == 1
        assert summary_1.open_decisions_saved == 1

        # Re-process the exact same meeting a second time.
        sdk_2 = _StubAnthropicSDK([_make_fake_response(payload)])
        client_2 = ClaudeClient(settings=_test_settings(tmp_path), sdk_client=sdk_2, retry_base_delay_seconds=0.0)
        _, summary_2 = extract_and_save_transcript(
            transcript, storage=storage, llm_client=client_2, meeting_number=3
        )
        assert summary_2.meeting_saved is False
        assert summary_2.meeting_skipped is True
        assert summary_2.requirements_saved == 0
        assert summary_2.requirements_skipped == 1
        assert summary_2.open_decisions_saved == 0
        assert summary_2.open_decisions_skipped == 1

        assert len(storage.list_meetings()) == 1
        assert len(storage.list_requirements()) == 1
        assert len(storage.list_open_decisions()) == 1
    finally:
        storage.close()
