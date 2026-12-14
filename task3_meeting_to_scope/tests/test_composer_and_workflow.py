"""Offline tests for Stage 5 document generation, strict validation, and approval workflow."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

_TASK3_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = str(_TASK3_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from meeting_to_scope.comparator import MeetingSnapshot, compare_meetings_chronologically
from meeting_to_scope.composer import (
    DocumentBundleInput,
    DocumentValidationError,
    compose_all_deliverables,
    compose_client_proposal,
    validate_generated_document,
)
from meeting_to_scope.knowledge_client import KnowledgeVerificationOutcome
from meeting_to_scope.models import (
    ApprovalDecision,
    ArtifactType,
    ImplementationMode,
    KnowledgeCheck,
    KnowledgeCheckStatus,
    KnowledgeCitation,
    OpenDecision,
    Phase,
)
from meeting_to_scope.storage import Task3Storage
from meeting_to_scope.task_planner import build_task_breakdown
from meeting_to_scope.workflow import (
    ApprovalRequiredError,
    ApprovalWorkflowManager,
    DocumentLifecycleStatus,
    ReleaseGateError,
    compute_content_hash,
)


def _build_real_bundle() -> DocumentBundleInput:
    fixture_path = _TASK3_ROOT / "fixtures" / "actual_meetings_comparison.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    snapshots = [MeetingSnapshot.model_validate(s) for s in data["snapshots"]]
    comparison = compare_meetings_chronologically(snapshots)

    open_decisions = [
        *comparison.latest_open_decisions,
        OpenDecision(
            open_id="OPEN-05",
            topic="Tax and GST Receipt Details",
            question="Confirm tax or GST wording required on emailed membership receipts.",
            current_status_note="Pending accountant review [OPEN].",
            phase=Phase.PHASE_1,
            blocking_modules=["Payments"],
            meeting_refs=["Meeting 1, p. 8"],
        ),
        OpenDecision(
            open_id="OPEN-06",
            topic="Refund and Cancellation Rules",
            question="Confirm annual membership refund and downgrade policies.",
            current_status_note="Pending committee policy review [OPEN].",
            phase=Phase.PHASE_1,
            blocking_modules=["Payments", "Membership Lifecycle"],
            meeting_refs=["Meeting 1, p. 8"],
        ),
    ]

    kb_outcomes = [
        KnowledgeVerificationOutcome(
            check=KnowledgeCheck(
                check_id="KB-FEAT-001",
                question="Does Brilliant Directories natively support a Featured Members homepage section?",
                linked_req_ids=["M3-CHG-01"],
                status=KnowledgeCheckStatus.VERIFIED,
                answer="Yes, via the Featured Members homepage widget.",
                abstained=False,
                answer_confidence="high",
                citations=[
                    KnowledgeCitation(
                        article_id="art-featured",
                        title="Featured Members Homepage Widget",
                        source_url="https://docs.brilliantdirectories.com/featured-members",
                    )
                ],
            ),
            support_level="verified_native",
            implementation_mode=ImplementationMode.NATIVE_CONFIGURATION,
            explanation="Verified native homepage widget.",
        ),
        KnowledgeVerificationOutcome(
            check=KnowledgeCheck(
                check_id="KB-WA-002",
                question="Does Brilliant Directories include native WhatsApp alerts?",
                linked_req_ids=["M3-CHG-05"],
                status=KnowledgeCheckStatus.ABSTAINED,
                answer="Insufficient evidence in knowledge base.",
                abstained=True,
                abstention_reason="No matching KB evidence above threshold.",
                citations=[],
            ),
            support_level="unverified",
            implementation_mode=ImplementationMode.UNVERIFIED_SPIKE,
            explanation="Abstained; requires spike.",
        ),
    ]

    task_plan = build_task_breakdown(
        comparison.latest_requirements,
        open_decisions=open_decisions,
        scope_changes=comparison.all_scope_changes,
        kb_outcomes=kb_outcomes,
    )

    return DocumentBundleInput(
        project_name="Membership Directory Website",
        client_name="Business Association (~500 Members)",
        requirements=comparison.latest_requirements,
        open_decisions=open_decisions,
        scope_changes=comparison.all_scope_changes,
        kb_outcomes=kb_outcomes,
        task_plan=task_plan,
    )


def test_compose_all_three_deliverables_satisfies_open_phase_and_separation_rules() -> None:
    bundle = _build_real_bundle()
    deliverables = compose_all_deliverables(bundle)

    assert set(deliverables.keys()) == {
        ArtifactType.SCOPE_OF_WORK,
        ArtifactType.DEVELOPER_TASKS,
        ArtifactType.CLIENT_PROPOSAL,
    }

    for artifact_type, doc in deliverables.items():
        report = validate_generated_document(
            doc.markdown,
            artifact_type=artifact_type,
            bundle=bundle,
        )
        assert report.passed is True
        assert report.missing_open_items == []

    sow_md = deliverables[ArtifactType.SCOPE_OF_WORK].markdown
    assert "## 1. Project Overview and Objectives" in sow_md
    assert "## 3. Phase 2 Exclusions and Future Enhancements" in sow_md
    assert "UNVERIFIED_SPIKE" in sow_md  # Abstained KB check kept honest in SOW
    assert "https://docs.brilliantdirectories.com/featured-members" in sow_md
    assert "M3-CHG-01" in sow_md

    tasks_md = deliverables[ArtifactType.DEVELOPER_TASKS].markdown
    assert "## 1. Phase-Separated Preliminary Hour Rollup" in tasks_md
    assert "## 3. Phase 2 Tasks" in tasks_md
    assert "preliminary" in tasks_md.lower()
    assert "BLOCKED_BY_OPEN_DECISION" in tasks_md

    proposal_md = deliverables[ArtifactType.CLIENT_PROPOSAL].markdown
    assert "## 1. Executive Summary" in proposal_md
    assert "## 6. Cost, Budget and Preliminary Effort Disclosure" in proposal_md
    assert "NOT a final commercial quote" in proposal_md
    assert "## 9. Approval and Committee Sign-Off" in proposal_md
    # Safeguard 3: Internal engineering tokens do NOT appear in client proposal
    for internal_token in (
        "UNVERIFIED_SPIKE",
        "NATIVE_CONFIGURATION",
        "CUSTOM_EXTENSION",
        "T3-P1-",
        "T3-P2-",
        "KB-FEAT-001",
        "formula=base(",
    ):
        assert internal_token not in proposal_md


def test_validator_rejects_missing_open_item_invented_pricing_or_internal_leaks() -> None:
    bundle = _build_real_bundle()
    proposal = compose_client_proposal(bundle)

    # Safeguard 2: Removing even ONE OPEN decision causes validation failure
    stripped_open = proposal.markdown.replace("OPEN-05", "REMOVED-ID")
    with pytest.raises(DocumentValidationError, match="OPEN-05"):
        validate_generated_document(
            stripped_open,
            artifact_type=ArtifactType.CLIENT_PROPOSAL,
            bundle=bundle,
        )

    # Safeguard 3: Leaking internal technical code into Client Proposal fails validation
    leaked_tech = proposal.markdown + "\nInternal debug note: fallback to UNVERIFIED_SPIKE via T3-P1-PAY-001.\n"
    with pytest.raises(DocumentValidationError, match="internal technical identifier"):
        validate_generated_document(
            leaked_tech,
            artifact_type=ArtifactType.CLIENT_PROPOSAL,
            bundle=bundle,
        )

    # Invented commercial fee/quote fails validation
    invented_price = proposal.markdown + "\nEstimated total price: $4,500 fixed.\n"
    with pytest.raises(DocumentValidationError, match="unapproved currency"):
        validate_generated_document(
            invented_price,
            artifact_type=ArtifactType.CLIENT_PROPOSAL,
            bundle=bundle,
        )

    # Phase 2 ID leaking into Phase 1 section fails validation
    leaked_phase = proposal.markdown.replace(
        "### 3.1 Phase 1 Launch Scope",
        "### 3.1 Phase 1 Launch Scope\n- Added M3-CHG-05 WhatsApp into Phase 1.",
    )
    with pytest.raises(DocumentValidationError, match="Phase 2 ID"):
        validate_generated_document(
            leaked_phase,
            artifact_type=ArtifactType.CLIENT_PROPOSAL,
            bundle=bundle,
        )


def test_missing_optional_inputs_bundle_still_generates_valid_drafts() -> None:
    bundle = _build_real_bundle()
    minimal_bundle = DocumentBundleInput(
        requirements=bundle.requirements,
        open_decisions=bundle.open_decisions,
        scope_changes=[],
        kb_outcomes=[],
        kb_checks=[],
        task_plan=build_task_breakdown(bundle.requirements, open_decisions=bundle.open_decisions),
    )
    docs = compose_all_deliverables(minimal_bundle)
    assert "have not yet been executed" in docs[ArtifactType.SCOPE_OF_WORK].markdown
    for atype, doc in docs.items():
        assert validate_generated_document(doc.markdown, artifact_type=atype, bundle=minimal_bundle).passed


def test_approval_workflow_immutable_history_edit_invalidation_and_release_gate(
    tmp_path: Path,
) -> None:
    bundle = _build_real_bundle()
    deliverables = compose_all_deliverables(bundle)
    proposal = deliverables[ArtifactType.CLIENT_PROPOSAL]

    storage = Task3Storage(tmp_path / "stage5_workflow.db")
    try:
        # Stage 1 7-table guarantee still holds before workflow manager creates Stage 5 tables
        assert len(storage.list_tables()) == 7

        manager = ApprovalWorkflowManager(storage)
        draft = manager.create_draft(proposal, bundle=bundle, created_by="Consultant Agent", doc_id="DOC-PROP-1")

        # 1. Begins strictly in DRAFT; release and export blocked
        assert draft.status == DocumentLifecycleStatus.DRAFT
        assert draft.artifact_version == "v1"
        assert draft.content_hash == compute_content_hash(proposal.markdown)
        with pytest.raises(ReleaseGateError):
            manager.mark_client_ready(draft.doc_id, actor_name="Consultant", actor_role="Lead", bundle=bundle)
        with pytest.raises(ReleaseGateError):
            manager.export_client_ready(draft.doc_id, tmp_path / "exports", bundle=bundle)

        # 2. Reviewer requests changes -> state moves to CHANGES_REQUESTED, release still blocked
        r1 = manager.submit_review(
            draft.doc_id,
            decision=ApprovalDecision.CHANGES_REQUESTED,
            reviewer_name="Priya",
            reviewer_role="Senior Consultant",
            bundle=bundle,
            notes="Clarify timeline dependency sentence.",
        )
        assert manager.get_document(draft.doc_id).status == DocumentLifecycleStatus.CHANGES_REQUESTED
        with pytest.raises(ReleaseGateError):
            manager.mark_client_ready(draft.doc_id, actor_name="Priya", actor_role="Senior Consultant", bundle=bundle)

        # 3. Human edits draft -> v2 in EDITED_PENDING_APPROVAL; stale hash check rejects outdated review
        edited_v2 = manager.edit_document(
            draft.doc_id,
            proposal.markdown + "\n*Reviewer note: Timeline assumes cleaned member Excel on kickoff.*\n",
            editor_name="Priya",
            edit_reason="Added kickoff Excel note",
        )
        assert edited_v2.artifact_version == "v2"
        assert edited_v2.status == DocumentLifecycleStatus.EDITED_PENDING_APPROVAL
        with pytest.raises(ApprovalRequiredError, match="Expected hash"):
            manager.submit_review(
                draft.doc_id,
                decision=ApprovalDecision.APPROVED,
                reviewer_name="Priya",
                reviewer_role="Senior Consultant",
                bundle=bundle,
                expected_content_hash=draft.content_hash,
            )

        # 4. Human approves v2 explicitly bound to exact SHA-256 hash
        open_ack = [d.open_id for d in bundle.open_decisions]
        apr_v2 = manager.submit_review(
            draft.doc_id,
            decision=ApprovalDecision.APPROVED,
            reviewer_name="Priya",
            reviewer_role="Senior Consultant",
            bundle=bundle,
            notes="Verified OPEN coverage and non-quote disclosures.",
            open_items_acknowledged=open_ack,
            expected_content_hash=edited_v2.content_hash,
        )
        approved_doc = manager.get_document(draft.doc_id)
        assert approved_doc.status == DocumentLifecycleStatus.APPROVED
        assert approved_doc.active_approval_id == apr_v2.approval_id
        assert approved_doc.approved_content_hash == edited_v2.content_hash

        # 5. Safeguard 1: Post-approval edit invalidates approval for release WHILE preserving immutable ApprovalRecord
        edited_v3 = manager.edit_document(
            draft.doc_id,
            edited_v2.markdown + "\n*Post-approval clarification added.*\n",
            editor_name="Alex",
            edit_reason="Minor post-approval phrasing update",
        )
        assert edited_v3.artifact_version == "v3"
        assert edited_v3.status == DocumentLifecycleStatus.EDITED_PENDING_APPROVAL
        assert edited_v3.active_approval_id is None
        assert edited_v3.approved_content_hash is None

        # Prior ApprovalRecord apr_v2 MUST still exist intact in immutable approval_records!
        all_records = storage.list_approval_records()
        assert len(all_records) == 2
        assert any(r.approval_id == apr_v2.approval_id for r in all_records)
        assert any(r.approval_id == r1.approval_id for r in all_records)

        # Release MUST remain blocked until v3 receives fresh human approval
        with pytest.raises(ReleaseGateError):
            manager.mark_client_ready(draft.doc_id, actor_name="Alex", actor_role="Lead", bundle=bundle)

        # 6. Fresh human approval on v3 -> CLIENT_READY -> export to disk
        apr_v3 = manager.submit_review(
            draft.doc_id,
            decision=ApprovalDecision.APPROVED,
            reviewer_name="Priya",
            reviewer_role="Senior Consultant",
            bundle=bundle,
            open_items_acknowledged=open_ack,
            expected_content_hash=edited_v3.content_hash,
        )
        ready_doc = manager.mark_client_ready(
            draft.doc_id,
            actor_name="Priya",
            actor_role="Senior Consultant",
            bundle=bundle,
        )
        assert ready_doc.status == DocumentLifecycleStatus.CLIENT_READY

        exported_path = manager.export_client_ready(
            draft.doc_id,
            tmp_path / "outputs",
            bundle=bundle,
            actor_name="Priya",
        )
        assert exported_path.exists()
        exported_text = exported_path.read_text(encoding="utf-8")
        assert "CLIENT_READY (v3)" in exported_text
        assert apr_v3.approval_id in exported_text
        assert edited_v3.content_hash in exported_text

        # 7. Audit trail & revision history preserved chronologically
        revisions = manager.list_revisions(draft.doc_id)
        assert [rev.artifact_version for rev in revisions] == ["v1", "v2", "v3"]

        audit = manager.list_audit_events(draft.doc_id)
        event_types = [e.event_type for e in audit]
        assert "DRAFT_CREATED" in event_types
        assert "REVIEW_CHANGES_REQUESTED" in event_types
        assert "DRAFT_EDITED" in event_types
        assert "APPROVAL_INVALIDATED" in event_types
        assert "REVIEW_APPROVED" in event_types
        assert "MARKED_CLIENT_READY" in event_types
        assert "EXPORTED_CLIENT_READY" in event_types
    finally:
        storage.close()
