"""Unit tests for Task 3 Stage 1 configuration and Pydantic v2 models."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest
from pydantic import ValidationError

_SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from meeting_to_scope.config import ConfigurationError, Settings, redact_secrets
from meeting_to_scope.models import (
    ApprovalDecision,
    ApprovalRecord,
    ArtifactType,
    DeveloperTask,
    ImplementationMode,
    KnowledgeCheck,
    KnowledgeCheckStatus,
    KnowledgeCitation,
    Meeting,
    OpenDecision,
    Phase,
    RequirementItem,
    RequirementPriority,
    RequirementStatus,
    RequirementType,
    ScopeChange,
    ScopeChangeType,
    promote_open_requirement,
)


def test_settings_defaults_and_secret_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("M2S_ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("KB_ANTHROPIC_API_KEY", raising=False)

    cfg = Settings(_env_file=None, db_path=tmp_path / "m2s.db")
    assert cfg.claude_reasoning_model == "claude-sonnet-4-6"
    assert cfg.kb_api_base_url == "http://127.0.0.1:8000"
    assert cfg.anthropic_api_key is None
    with pytest.raises(ConfigurationError):
        cfg.require_anthropic_api_key()

    secret_cfg = Settings(
        _env_file=None,
        anthropic_api_key="sk-ant-api03-supersecret999999",
        db_path=tmp_path / "m2s.db",
    )
    assert secret_cfg.require_anthropic_api_key() == "sk-ant-api03-supersecret999999"
    masked = redact_secrets(
        "Failed calling Claude with sk-ant-api03-supersecret999999", secret_cfg
    )
    assert "supersecret999999" not in masked
    assert "[REDACTED]" in masked

    with pytest.raises(ValidationError):
        Settings(_env_file=None, db_path=tmp_path / "knowledge_brain.db")


def test_settings_shared_root_dotenv_and_env_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("M2S_ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("KB_ANTHROPIC_API_KEY", "sk-ant-shared-placeholder")

    env_cfg = Settings(_env_file=None, db_path=tmp_path / "m2s.db")
    assert env_cfg.require_anthropic_api_key() == "sk-ant-shared-placeholder"

    monkeypatch.delenv("KB_ANTHROPIC_API_KEY", raising=False)
    dotenv_path = tmp_path / ".env"
    dotenv_path.write_text("KB_ANTHROPIC_API_KEY=sk-ant-dotenv-shared\n", encoding="utf-8")
    dotenv_cfg = Settings(_env_file=dotenv_path, db_path=tmp_path / "m2s.db")
    assert dotenv_cfg.require_anthropic_api_key() == "sk-ant-dotenv-shared"


def test_valid_models_creation() -> None:
    meeting = Meeting(
        meeting_id="mtg-01",
        meeting_number=1,
        title="Initial Discovery",
        source_file="Meeting 1 Discovery Questions and Client Responses.pdf",
        participants=["Consultant", "Association Owner"],
    )
    assert meeting.meeting_number == 1

    req = RequirementItem(
        req_id="FR-19",
        title="15-Day Membership Grace Period",
        description="Expired profiles stay fully visible for 15 days before hiding on day 16.",
        evidence="Agreed that 15 days is the right balance; keep fully visible and hide on day 16.",
        req_type=RequirementType.FUNCTIONAL,
        category="Lifecycle",
        phase=Phase.PHASE_1,
        status=RequirementStatus.CONFIRMED,
        priority=RequirementPriority.P0,
        meeting_refs=["M3 Q4", "M3 Q5"],
        estimated_hours_min=8.0,
        estimated_hours_max=16.0,
        confidence=1.0,
    )
    assert req.status == RequirementStatus.CONFIRMED

    open_item = OpenDecision(
        open_id="OPEN-01",
        topic="Basic and Premium Annual Pricing",
        question="What are the annual membership fees?",
        current_status_note="Executive committee voting next week.",
        phase=Phase.PHASE_1,
        blocking_modules=["Plans", "Checkout"],
        meeting_refs=["M3 Q7"],
    )
    assert open_item.status == RequirementStatus.OPEN

    change = ScopeChange(
        change_id="CHG-03",
        topic="Membership Grace Period",
        change_type=ScopeChangeType.MODIFIED,
        from_meeting=1,
        to_meeting=3,
        original_summary="Post-expiry visibility unresolved in Meeting 1.",
        updated_summary="15-day visible grace period; auto-hide on day 16.",
        agreed_direction="Confirmed 15-day visible grace period.",
        phase=Phase.PHASE_1,
        status=RequirementStatus.CONFIRMED,
        affected_modules=["Lifecycle", "Search"],
        meeting_refs=["M1 Q73", "M2 Q15", "M3 Q4-Q5"],
    )
    assert change.to_meeting == 3

    check = KnowledgeCheck(
        check_id="KB-01",
        question="Does Brilliant Directories support Featured Members on the homepage?",
        linked_req_ids=["FR-06"],
        status=KnowledgeCheckStatus.VERIFIED,
        answer="Yes, via the Featured Members homepage widget.",
        abstained=False,
        answer_confidence="high",
        citations=[
            KnowledgeCitation(
                article_id="5000123",
                title="Homepage Featured Members",
                source_url="https://support.brilliantdirectories.com/a/5000123",
                distance=0.18,
            )
        ],
    )
    assert len(check.citations) == 1

    task = DeveloperTask(
        task_id="TASK-001",
        module="Lifecycle",
        title="Implement 15-day grace period and Day-16 hide job",
        description="Transition expired accounts to grace period and hide on day 16.",
        phase=Phase.PHASE_1,
        implementation_mode=ImplementationMode.CUSTOM_EXTENSION,
        linked_req_ids=["FR-19", "FR-20"],
        kb_check_ids=["KB-01"],
        estimated_hours_min=8.0,
        estimated_hours_max=16.0,
    )
    assert task.estimate_is_preliminary is True

    approval = ApprovalRecord(
        approval_id="APR-001",
        artifact_type=ArtifactType.SCOPE_BASELINE,
        artifact_version="1.0",
        decision=ApprovalDecision.APPROVED,
        reviewer_name="Association Owner",
        reviewer_role="Executive Committee",
        open_items_acknowledged=["OPEN-01", "OPEN-02"],
    )
    assert approval.decision == ApprovalDecision.APPROVED


def test_invalid_models_rejected_and_open_status_preserved() -> None:
    # 1) Blank fields or missing meeting_refs rejected
    with pytest.raises(ValidationError):
        RequirementItem(
            req_id="   ",
            title="Bad",
            description="Bad",
            evidence="Valid quote",
            category="Search",
            meeting_refs=["M1 Q1"],
        )

    with pytest.raises(ValidationError):
        RequirementItem(
            req_id="FR-X",
            title="Missing refs",
            description="Desc",
            evidence="Quote",
            category="Search",
            meeting_refs=[],
        )

    # 2) Estimated hours max < min rejected
    with pytest.raises(ValidationError):
        DeveloperTask(
            task_id="TASK-BAD",
            module="Search",
            title="Bad hours",
            description="Desc",
            linked_req_ids=["FR-01"],
            estimated_hours_min=12.0,
            estimated_hours_max=4.0,
        )

    # 3) OpenDecision cannot be marked CONFIRMED
    with pytest.raises(ValidationError):
        OpenDecision(
            open_id="OPEN-BAD",
            topic="Pricing",
            question="Fees?",
            current_status_note="Pending",
            status=RequirementStatus.CONFIRMED,  # type: ignore[arg-type]
            meeting_refs=["M3 Q7"],
        )

    # 4) RequirementItem with OPEN/To Confirm wording cannot accidentally be CONFIRMED
    with pytest.raises(ValidationError):
        RequirementItem(
            req_id="FR-OPEN-GUARD",
            title="Plan photo limits",
            description="3 photos Basic, 10 photos Premium",
            evidence="Secretary suggested 3 and 10 [OPEN / To Confirm].",
            category="Plans",
            status=RequirementStatus.CONFIRMED,
            meeting_refs=["M3 Q8"],
        )

    # 5) Explicit promotion requires resolved evidence and still rejects OPEN wording
    open_req = RequirementItem(
        req_id="FR-17",
        title="Grace Period",
        description="Short grace period after expiry",
        evidence="Duration not decided [OPEN / To Confirm]",
        category="Lifecycle",
        status=RequirementStatus.OPEN,
        meeting_refs=["M2 Q15"],
    )
    with pytest.raises(ValueError):
        promote_open_requirement(
            open_req,
            confirmation_ref="M3 Q4",
            confirmed_evidence="Still To Confirm later",
        )

    promoted = promote_open_requirement(
        open_req,
        confirmation_ref="M3 Q4",
        confirmed_evidence="Owner and treasurer agreed on 15-day grace period.",
        priority=RequirementPriority.P0,
    )
    assert promoted.status == RequirementStatus.CONFIRMED
    assert promoted.meeting_refs == ["M2 Q15", "M3 Q4"]
    assert promoted.uncertainty_note is None

    # 6) VERIFIED KnowledgeCheck requires non-abstained + at least 1 citation
    with pytest.raises(ValidationError):
        KnowledgeCheck(
            check_id="KB-BAD-1",
            question="Supported?",
            status=KnowledgeCheckStatus.VERIFIED,
            abstained=True,
            citations=[],
        )
    with pytest.raises(ValidationError):
        KnowledgeCheck(
            check_id="KB-BAD-2",
            question="Supported?",
            status=KnowledgeCheckStatus.VERIFIED,
            abstained=False,
            citations=[],
        )
