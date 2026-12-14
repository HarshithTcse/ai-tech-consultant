"""Unit tests for Task 3 Stage 1 isolated SQLite storage."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

_SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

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
    ScopeChange,
    ScopeChangeType,
)
from meeting_to_scope.storage import (
    DatabaseError,
    DuplicateRecordError,
    Task3Storage,
)


def test_storage_initialization_and_isolation(tmp_path: Path) -> None:
    with pytest.raises(DatabaseError):
        Task3Storage(tmp_path / "knowledge_brain.db")

    db_file = tmp_path / "task3.db"
    store = Task3Storage(db_file)
    try:
        tables = store.list_tables()
        assert tables == [
            "approval_records",
            "developer_tasks",
            "knowledge_checks",
            "meetings",
            "open_decisions",
            "requirements",
            "scope_changes",
        ]
    finally:
        store.close()


def test_storage_insert_retrieve_and_filter_all_entities(tmp_path: Path) -> None:
    db_file = tmp_path / "task3_entities.db"
    store = Task3Storage(db_file)
    try:
        store.insert_meeting(
            Meeting(
                meeting_id="mtg-1",
                meeting_number=1,
                title="Meeting 1",
                source_file="Meeting 1.pdf",
                participants=["Client", "Consultant"],
            )
        )
        loaded_mtg = store.get_meeting("mtg-1")
        assert loaded_mtg is not None
        assert loaded_mtg.title == "Meeting 1"
        assert len(store.list_meetings()) == 1

        req1 = RequirementItem(
            req_id="FR-01",
            title="Public Browsing",
            description="Visitors search without login.",
            evidence="Visitors should search without signing up.",
            category="Search",
            phase=Phase.PHASE_1,
            status=RequirementStatus.CONFIRMED,
            priority=RequirementPriority.P0,
            meeting_refs=["M1 Q14"],
        )
        req2 = RequirementItem(
            req_id="P2-01",
            title="WhatsApp Reminders",
            description="Send WhatsApp renewal reminders.",
            evidence="Keep WhatsApp renewal alerts for Phase 2.",
            category="Notifications",
            phase=Phase.PHASE_2,
            status=RequirementStatus.CONFIRMED,
            priority=RequirementPriority.P2,
            meeting_refs=["M3 Q16"],
        )
        store.insert_requirement(req1)
        store.insert_requirement(req2)

        assert store.get_requirement("FR-01") is not None
        assert len(store.list_requirements(phase=Phase.PHASE_1)) == 1
        assert len(store.list_requirements(phase=Phase.PHASE_2)) == 1
        assert (
            len(store.list_requirements(status=RequirementStatus.CONFIRMED)) == 2
        )

        store.insert_open_decision(
            OpenDecision(
                open_id="OPEN-01",
                topic="Plan Pricing",
                question="What are the Basic and Premium prices?",
                current_status_note="Committee voting next week.",
                meeting_refs=["M3 Q7"],
            )
        )
        open_list = store.list_open_decisions()
        assert len(open_list) == 1
        assert open_list[0].status == RequirementStatus.OPEN

        store.insert_scope_change(
            ScopeChange(
                change_id="CHG-01",
                topic="Premium Homepage Section",
                change_type=ScopeChangeType.NEW,
                from_meeting=1,
                to_meeting=3,
                original_summary="Homepage featured section tentative.",
                updated_summary="Dedicated Featured Businesses section required.",
                agreed_direction="Mandatory for Phase 1.",
                phase=Phase.PHASE_1,
                status=RequirementStatus.CONFIRMED,
                affected_modules=["Homepage"],
                meeting_refs=["M1 Q68", "M2 Q6", "M3 Q2"],
            )
        )
        assert len(store.list_scope_changes()) == 1

        store.insert_knowledge_check(
            KnowledgeCheck(
                check_id="KB-01",
                question="Featured members widget?",
                linked_req_ids=["FR-06"],
                status=KnowledgeCheckStatus.VERIFIED,
                answer="Supported via Featured Members widget.",
                abstained=False,
                citations=[
                    KnowledgeCitation(
                        article_id="101",
                        title="Featured Members",
                        source_url="https://support.brilliantdirectories.com/a/101",
                    )
                ],
            )
        )
        assert len(store.list_knowledge_checks()) == 1

        store.insert_developer_task(
            DeveloperTask(
                task_id="TASK-001",
                module="Homepage",
                title="Configure Featured Businesses section",
                description="Show active and grace-period Premium members.",
                phase=Phase.PHASE_1,
                implementation_mode=ImplementationMode.NATIVE_CONFIGURATION,
                linked_req_ids=["FR-06"],
                kb_check_ids=["KB-01"],
                estimated_hours_min=4.0,
                estimated_hours_max=8.0,
            )
        )
        assert len(store.list_developer_tasks(phase=Phase.PHASE_1)) == 1
        assert len(store.list_developer_tasks(phase=Phase.PHASE_2)) == 0

        store.insert_approval_record(
            ApprovalRecord(
                approval_id="APR-001",
                artifact_type=ArtifactType.SCOPE_BASELINE,
                artifact_version="1.0",
                decision=ApprovalDecision.APPROVED,
                reviewer_name="Owner",
                reviewer_role="Committee",
            )
        )
        assert len(store.list_approval_records()) == 1
    finally:
        store.close()

    # Reopen file DB to confirm persistence
    reopened = Task3Storage(db_file)
    try:
        assert reopened.get_requirement("FR-01") is not None
        assert len(reopened.list_approval_records()) == 1
    finally:
        reopened.close()


def test_storage_rejects_duplicate_ids_and_rolls_back_failed_transactions() -> None:
    store = Task3Storage(":memory:")
    try:
        req = RequirementItem(
            req_id="FR-01",
            title="Public Search",
            description="Search directory.",
            evidence="Search bar on homepage.",
            category="Search",
            status=RequirementStatus.CONFIRMED,
            meeting_refs=["M1 Q48"],
        )
        store.insert_requirement(req)

        with pytest.raises(DuplicateRecordError):
            store.insert_requirement(req)

        # Simulate a multi-statement transaction failing mid-way and verify rollback
        with pytest.raises(RuntimeError):
            with store.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO open_decisions (
                        open_id, topic, question, current_status_note, status,
                        phase, blocking_modules_json, meeting_refs_json,
                        uncertainty_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "OPEN-ROLLBACK",
                        "Gateway",
                        "Which gateway?",
                        "Pending",
                        "OPEN",
                        "PHASE_1",
                        "[]",
                        '["M3 Q15"]',
                        None,
                        "2026-12-13T12:00:00+00:00",
                    ),
                )
                raise RuntimeError("Simulated mid-transaction failure")

        assert store.list_open_decisions() == []
    finally:
        store.close()
