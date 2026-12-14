"""Offline unit tests for Stage 4 developer task breakdown and hour estimation."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

_TASK3_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = str(_TASK3_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from meeting_to_scope.comparator import (
    MeetingSnapshot,
    compare_meetings_chronologically,
)
from meeting_to_scope.config import Settings
from meeting_to_scope.knowledge_client import KnowledgeVerificationOutcome
from meeting_to_scope.llm_client import ClaudeClient
from meeting_to_scope.models import (
    DeveloperTask,
    ImplementationMode,
    KnowledgeCheck,
    KnowledgeCheckStatus,
    KnowledgeCitation,
    OpenDecision,
    Phase,
    RequirementItem,
    RequirementPriority,
    RequirementStatus,
)
from meeting_to_scope.storage import Task3Storage
from meeting_to_scope.task_planner import (
    PlannedDeveloperTask,
    TaskPlanningError,
    TaskPlanningStatus,
    build_task_breakdown,
    save_developer_tasks,
    validate_task_dependencies,
)


def _req(
    req_id: str,
    title: str,
    description: str,
    *,
    category: str = "Core",
    phase: Phase = Phase.PHASE_1,
    status: RequirementStatus = RequirementStatus.CONFIRMED,
    priority: RequirementPriority = RequirementPriority.P1,
    ref: str = "Meeting 3, p. 1",
    evidence: str = "Confirmed in Meeting 3.",
) -> RequirementItem:
    return RequirementItem(
        req_id=req_id,
        title=title,
        description=description,
        evidence=evidence,
        category=category,
        phase=phase,
        status=status,
        priority=priority,
        meeting_refs=[ref],
    )


def test_task_breakdown_from_actual_meetings_preserves_phases_changes_and_open_blockers(
    tmp_path: Path,
) -> None:
    fixture_path = _TASK3_ROOT / "fixtures" / "actual_meetings_comparison.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    snapshots = [MeetingSnapshot.model_validate(s) for s in data["snapshots"]]
    comparison = compare_meetings_chronologically(snapshots)

    extra_open_decisions = [
        *comparison.latest_open_decisions,
        OpenDecision(
            open_id="OPEN-05",
            topic="Tax / GST Receipt Details",
            question="Does the association require GST/tax lines on emailed receipts?",
            current_status_note="Pending accountant confirmation [OPEN / To Confirm].",
            phase=Phase.PHASE_1,
            blocking_modules=["Payments"],
            meeting_refs=["Meeting 1, p. 8"],
        ),
        OpenDecision(
            open_id="OPEN-06",
            topic="Refund and Cancellation Rules",
            question="Confirm annual fee refund and Premium downgrade rules.",
            current_status_note="Pending committee policy confirmation [OPEN / To Confirm].",
            phase=Phase.PHASE_1,
            blocking_modules=["Payments", "Membership Lifecycle"],
            meeting_refs=["Meeting 1, p. 8"],
        ),
    ]

    plan = build_task_breakdown(
        comparison.latest_requirements,
        open_decisions=extra_open_decisions,
        scope_changes=comparison.all_scope_changes,
    )

    assert plan.dependency_validation_passed is True
    assert len(plan.phase_1_tasks) >= 5
    assert len(plan.phase_2_tasks) == 1  # M3-CHG-05 WhatsApp deferred to Phase 2

    # Excluded Verified Member badge must NOT generate any developer task
    all_linked_reqs = [rid for t in plan.tasks for rid in t.task.linked_req_ids]
    assert "M3-VERIFIED-BADGE" not in all_linked_reqs

    # Unresolved OPEN requirements must NOT be converted into confirmed tasks
    assert "M3-PRICING" not in all_linked_reqs
    assert "M3-LIMITS" not in all_linked_reqs
    assert "M3-GATEWAY" not in all_linked_reqs
    assert {r.req_id for r in plan.unconverted_open_requirements} == {
        "M3-PRICING",
        "M3-LIMITS",
        "M3-GATEWAY",
    }

    # Phase 2 tasks stay isolated from Phase 1 tasks and Phase 1 hour rollups
    p2_task = plan.phase_2_tasks[0]
    assert p2_task.task.phase == Phase.PHASE_2
    assert p2_task.status == TaskPlanningStatus.DEFERRED_PHASE_2
    assert p2_task.task.linked_req_ids == ["M3-CHG-05"]
    assert all("M3-CHG-05" not in t.task.linked_req_ids for t in plan.phase_1_tasks)

    # Blocked Phase 1 tasks stay visible with exact linked OPEN decisions
    pay_task = next(
        t for t in plan.phase_1_tasks if t.task.module == "Payments & Unified Receipts"
    )
    assert pay_task.status == TaskPlanningStatus.BLOCKED_BY_OPEN_DECISION
    assert "M3-OPEN-GATEWAY" in pay_task.task.linked_open_ids
    assert "M3-OPEN-PRICING" in pay_task.task.linked_open_ids
    assert "OPEN-05" in pay_task.task.linked_open_ids
    assert "OPEN-06" in pay_task.task.linked_open_ids
    assert any("payment gateway" in note.lower() for note in pay_task.open_decision_notes)

    # Required traceability & preliminary metadata on every task
    for planned in plan.tasks:
        assert planned.task.task_id
        assert planned.task.title
        assert planned.task.description
        assert planned.task.linked_req_ids
        assert planned.source_meeting_refs
        assert planned.acceptance_criteria
        assert planned.task.estimate_is_preliminary is True
        assert "not a final quote" in planned.estimation_basis.lower()

    # Deterministic rollup sums match task hours strictly per phase
    assert plan.phase_1_hours.hours_min == pytest.approx(
        sum(t.task.estimated_hours_min for t in plan.phase_1_tasks)
    )
    assert plan.phase_1_hours.hours_max == pytest.approx(
        sum(t.task.estimated_hours_max for t in plan.phase_1_tasks)
    )
    assert plan.phase_2_hours.hours_min == pytest.approx(
        sum(t.task.estimated_hours_min for t in plan.phase_2_tasks)
    )
    assert plan.phase_2_hours.hours_max == pytest.approx(
        sum(t.task.estimated_hours_max for t in plan.phase_2_tasks)
    )
    assert plan.scope_change_history == comparison.all_scope_changes

    # Idempotent SQLite persistence
    storage = Task3Storage(tmp_path / "stage4_tasks.db")
    try:
        s1 = save_developer_tasks(storage, plan)
        s2 = save_developer_tasks(storage, plan)
        assert s1.saved == len(plan.tasks)
        assert s1.skipped == 0
        assert s2.saved == 0
        assert s2.skipped == len(plan.tasks)
        assert len(storage.list_developer_tasks(phase=Phase.PHASE_1)) == len(plan.phase_1_tasks)
        assert len(storage.list_developer_tasks(phase=Phase.PHASE_2)) == len(plan.phase_2_tasks)
    finally:
        storage.close()


def test_kb_safeguards_keep_abstention_unavailable_and_missing_citations_as_unverified_spike() -> None:
    reqs = [
        _req(
            "FR-NATIVE",
            "Featured Homepage Section",
            "Display featured Premium businesses on homepage.",
            category="Homepage & Visibility",
            priority=RequirementPriority.P1,
        ),
        _req(
            "FR-PARTIAL",
            "Split Profile Edit Approval",
            "Auto-publish minor edits; hold business name/phone/address for admin review.",
            category="Registration & Moderation",
            priority=RequirementPriority.P0,
        ),
        _req(
            "FR-ABSTAIN",
            "Automated Grace Window",
            "Keep expired member visible 15 days and auto-hide on day 16.",
            category="Membership Lifecycle",
            priority=RequirementPriority.P0,
        ),
        _req(
            "FR-UNAVAIL",
            "Offline Cash & Cheque Entry",
            "Allow Owner/Treasurer to record offline payments.",
            category="Payments",
            priority=RequirementPriority.P0,
        ),
        _req(
            "FR-NOCITE",
            "CSV Bulk Import",
            "Import ~500 members from Excel/CSV without duplicates.",
            category="Migration",
            priority=RequirementPriority.P1,
        ),
    ]

    kb_outcomes = [
        KnowledgeVerificationOutcome(
            check=KnowledgeCheck(
                check_id="KB-01",
                question="Is Featured homepage section native?",
                linked_req_ids=["FR-NATIVE"],
                status=KnowledgeCheckStatus.VERIFIED,
                answer="Yes, native widget.",
                abstained=False,
                answer_confidence="high",
                citations=[KnowledgeCitation(source_url="https://docs.example.com/featured")],
            ),
            support_level="verified_native",
            implementation_mode=ImplementationMode.NATIVE_CONFIGURATION,
            explanation="Verified native widget.",
        ),
        KnowledgeVerificationOutcome(
            check=KnowledgeCheck(
                check_id="KB-02",
                question="Does BD support field-level split moderation?",
                linked_req_ids=["FR-PARTIAL"],
                status=KnowledgeCheckStatus.VERIFIED,
                answer="Partially via webhook customization.",
                abstained=False,
                answer_confidence="medium",
                citations=[KnowledgeCitation(source_url="https://docs.example.com/webhooks")],
            ),
            support_level="partially_supported",
            implementation_mode=ImplementationMode.CUSTOM_EXTENSION,
            explanation="Requires custom extension.",
        ),
        KnowledgeVerificationOutcome(
            check=KnowledgeCheck(
                check_id="KB-03",
                question="Does BD support 15-day visible grace + day 16 hide?",
                linked_req_ids=["FR-ABSTAIN"],
                status=KnowledgeCheckStatus.ABSTAINED,
                answer="Insufficient evidence.",
                abstained=True,
                abstention_reason="Low retrieval relevance.",
                citations=[],
            ),
            support_level="unverified",
            # Even if mislabeled by upstream caller, task_planner MUST force UNVERIFIED_SPIKE!
            implementation_mode=ImplementationMode.CUSTOM_EXTENSION,
            explanation="Abstained.",
        ),
        KnowledgeVerificationOutcome(
            check=KnowledgeCheck(
                check_id="KB-04",
                question="Can offline cash/cheque payments generate email receipts?",
                linked_req_ids=["FR-UNAVAIL"],
                status=KnowledgeCheckStatus.UNAVAILABLE,
                abstained=False,
                abstention_reason="Task 1 API unavailable.",
                citations=[],
            ),
            support_level="unverified",
            implementation_mode=ImplementationMode.UNVERIFIED_SPIKE,
            explanation="Unavailable.",
        ),
    ]
    raw_missing_citation_check = KnowledgeCheck(
        check_id="KB-05",
        question="Does CSV import deduplicate emails?",
        linked_req_ids=["FR-NOCITE"],
        status=KnowledgeCheckStatus.INVALID_RESPONSE,
        answer="Maybe.",
        abstained=False,
        citations=[],
    )

    plan = build_task_breakdown(
        reqs,
        kb_outcomes=kb_outcomes,
        kb_checks=[raw_missing_citation_check],
    )
    by_req = {rid: t for t in plan.tasks for rid in t.task.linked_req_ids}

    assert by_req["FR-NATIVE"].task.implementation_mode == ImplementationMode.NATIVE_CONFIGURATION
    assert by_req["FR-NATIVE"].status == TaskPlanningStatus.READY
    assert by_req["FR-NATIVE"].task.estimated_hours_max < by_req["FR-PARTIAL"].task.estimated_hours_max

    assert by_req["FR-PARTIAL"].task.implementation_mode == ImplementationMode.CUSTOM_EXTENSION

    # Safeguard 1 verification: none of abstained/unavailable/missing-citation become unsupported/custom
    for req_id in ("FR-ABSTAIN", "FR-UNAVAIL", "FR-NOCITE"):
        t = by_req[req_id]
        assert t.task.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
        assert t.status == TaskPlanningStatus.NEEDS_KB_VERIFICATION
        assert any("spike" in a.lower() for a in t.estimation_assumptions)


def test_dependency_validator_rejects_cycles_missing_ids_and_cross_phase_leaks() -> None:
    base_p1 = PlannedDeveloperTask(
        task=DeveloperTask(
            task_id="T3-P1-MOD-001",
            module="Registration & Split Profile Moderation",
            title="Moderation",
            description="Moderation workflow",
            phase=Phase.PHASE_1,
            implementation_mode=ImplementationMode.NATIVE_CONFIGURATION,
            linked_req_ids=["FR-08"],
            dependencies=[],
            estimated_hours_min=4.0,
            estimated_hours_max=8.0,
        ),
        source_meeting_refs=["Meeting 1, p. 4"],
        priority=RequirementPriority.P0,
        acceptance_criteria=["Approved items publish cleanly."],
        status=TaskPlanningStatus.READY,
        estimation_assumptions=["Preliminary only."],
        estimation_basis="Base native config (not a final quote).",
    )
    base_p2 = PlannedDeveloperTask(
        task=DeveloperTask(
            task_id="T3-P2-P2ADD-001",
            module="Phase 2 Notifications & Add-Ons",
            title="WhatsApp alerts",
            description="WhatsApp renewal alerts",
            phase=Phase.PHASE_2,
            implementation_mode=ImplementationMode.UNVERIFIED_SPIKE,
            linked_req_ids=["P2-01"],
            dependencies=[],
            estimated_hours_min=8.0,
            estimated_hours_max=16.0,
        ),
        source_meeting_refs=["Meeting 3, p. 3"],
        priority=RequirementPriority.P2,
        acceptance_criteria=["WhatsApp deferred to Phase 2."],
        status=TaskPlanningStatus.DEFERRED_PHASE_2,
        estimation_assumptions=["Preliminary only."],
        estimation_basis="Spike range (not a final quote).",
    )

    # 1. Cross-phase leak: PHASE_1 depending on PHASE_2
    leaky_p1 = base_p1.model_copy(
        update={"task": base_p1.task.model_copy(update={"dependencies": ["T3-P2-P2ADD-001"]})}
    )
    with pytest.raises(TaskPlanningError, match="Phase isolation violation"):
        validate_task_dependencies([leaky_p1, base_p2])

    # 2. Unknown dependency ID
    missing_dep = base_p1.model_copy(
        update={"task": base_p1.task.model_copy(update={"dependencies": ["T3-NONEXISTENT"]})}
    )
    with pytest.raises(TaskPlanningError, match="unknown dependency"):
        validate_task_dependencies([missing_dep])

    # 3. Circular dependency
    t_a = base_p1.model_copy(
        update={
            "task": base_p1.task.model_copy(
                update={"task_id": "T-A", "dependencies": ["T-B"]},
            )
        }
    )
    t_b = base_p1.model_copy(
        update={
            "task": base_p1.task.model_copy(
                update={"task_id": "T-B", "dependencies": ["T-A"]},
            )
        }
    )
    with pytest.raises(TaskPlanningError, match="Circular dependency"):
        validate_task_dependencies([t_a, t_b])


def test_optional_claude_refinement_preserves_hours_phases_and_open_blockers(
    tmp_path: Path,
) -> None:
    reqs = [
        _req(
            "FR-24",
            "Offline cash & cheque entry",
            "Allow Owner/Treasurer to record offline payments.",
            category="Payments",
            priority=RequirementPriority.P0,
        )
    ]
    open_decs = [
        OpenDecision(
            open_id="OPEN-03",
            topic="Online Payment Gateway",
            question="Which payment gateway provider will Treasurer select?",
            current_status_note="Comparing two providers [OPEN].",
            phase=Phase.PHASE_1,
            blocking_modules=["Payments"],
            meeting_refs=["Meeting 3, p. 2"],
        )
    ]

    fake_sdk = SimpleNamespace(
        messages=SimpleNamespace(
            create=lambda **kwargs: SimpleNamespace(
                content=[
                    SimpleNamespace(
                        type="text",
                        text=json.dumps(
                            {
                                "tasks": [
                                    {
                                        "task_id": "T3-P1-PAY-001",
                                        "title": "Refined Payments & Unified Receipts Workflow",
                                        "description": "Implement Owner/Treasurer manual payment recording with configurable gateway hook.",
                                        "acceptance_criteria": [
                                            "Only Owner and Treasurer can record cash/cheque payments.",
                                            "Online gateway stays configurable until OPEN-03 is resolved.",
                                        ],
                                    }
                                ]
                            }
                        ),
                    )
                ]
            )
        )
    )
    settings = Settings(
        environment="test",
        anthropic_api_key=SecretStr("sk-ant-test-key"),
        db_path=tmp_path / "refine.db",
        output_dir=tmp_path / "out",
    )
    llm_client = ClaudeClient(settings=settings, sdk_client=fake_sdk, retry_base_delay_seconds=0.0)

    plan = build_task_breakdown(reqs, open_decisions=open_decs, llm_client=llm_client)
    t = plan.tasks[0]
    assert t.task.task_id == "T3-P1-PAY-001"
    assert t.task.title == "Refined Payments & Unified Receipts Workflow"
    assert t.task.linked_open_ids == ["OPEN-03"]
    assert t.status == TaskPlanningStatus.BLOCKED_BY_OPEN_DECISION
    assert t.task.estimate_is_preliminary is True
