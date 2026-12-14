"""End-to-end Task 3 orchestration connecting Stages 1-5 without modifying stage contracts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field

from meeting_to_scope.comparator import (
    ChronologicalComparisonResult,
    MeetingSnapshot,
    compare_meetings_chronologically,
    save_scope_changes,
)
from meeting_to_scope.composer import (
    DocumentBundleInput,
    compose_all_deliverables,
)
from meeting_to_scope.config import Settings, get_settings
from meeting_to_scope.extractor import extract_and_save_transcript
from meeting_to_scope.ingestion import TranscriptDocument, chunk_transcript, ingest_transcript
from meeting_to_scope.knowledge_client import (
    KnowledgeBatchSummary,
    KnowledgeBrainClient,
    verify_requirements_batch,
)
from meeting_to_scope.llm_client import ClaudeClient
from meeting_to_scope.models import (
    ArtifactType,
    OpenDecision,
    Phase,
    RequirementItem,
    RequirementStatus,
)
from meeting_to_scope.storage import Task3Storage
from meeting_to_scope.task_planner import (
    TaskBreakdownPlan,
    build_task_breakdown,
    save_developer_tasks,
)
from meeting_to_scope.workflow import ApprovalWorkflowManager, ManagedDocument


SourceExecutionMode = Literal["STRUCTURED_FIXTURE", "LIVE_OR_STUB_EXTRACTION"]


class PipelineRunSummary(BaseModel):
    """Structured summary of a full Stage 1-5 DRAFT pipeline execution."""

    model_config = ConfigDict(extra="forbid")

    source_mode: SourceExecutionMode
    meeting_numbers: list[int]
    requirements_total: int = Field(ge=0)
    open_decisions_total: int = Field(ge=0)
    scope_changes_count: int = Field(ge=0)
    kb_summary: KnowledgeBatchSummary
    task_plan: TaskBreakdownPlan
    bundle: DocumentBundleInput
    draft_documents: dict[ArtifactType, ManagedDocument]


def load_meeting_snapshots_from_fixture(fixture_path: Path | str) -> list[MeetingSnapshot]:
    """Load structured MeetingSnapshot fixtures (NOT live Claude extraction output)."""
    path = Path(fixture_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw_snaps = payload.get("snapshots", [])
    if not isinstance(raw_snaps, list) or not raw_snaps:
        raise ValueError(f"Fixture '{path}' does not contain non-empty 'snapshots'.")
    return [MeetingSnapshot.model_validate(item) for item in raw_snaps]


def ingest_meeting_files(
    file_paths: Sequence[Path | str],
    *,
    chunk_size: int = 3500,
    chunk_overlap: int = 350,
) -> list[tuple[TranscriptDocument, int]]:
    """Deterministically ingest PDF/TXT/MD transcripts and report chunk counts."""
    results: list[tuple[TranscriptDocument, int]] = []
    for idx, fp in enumerate(file_paths, start=1):
        doc = ingest_transcript(fp, meeting_number=idx)
        chunks = chunk_transcript(doc, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        results.append((doc, len(chunks)))
    return results


def run_end_to_end_pipeline(
    *,
    storage: Task3Storage,
    kb_client: KnowledgeBrainClient,
    snapshots: Sequence[MeetingSnapshot] | None = None,
    transcript_files: Sequence[Path | str] | None = None,
    llm_client: ClaudeClient | None = None,
    settings: Settings | None = None,
    extra_open_decisions: Sequence[OpenDecision] = (),
    project_name: str = "Membership Directory Website",
    client_name: str = "Business Association (~500 Members)",
    persist_extracted_meetings: bool = True,
) -> PipelineRunSummary:
    """Execute Stages 1-5 end-to-end and leave all deliverables strictly in DRAFT."""
    _settings = settings or get_settings()

    if snapshots is not None and transcript_files is not None:
        raise ValueError("Provide either 'snapshots' OR 'transcript_files', not both.")
    if snapshots is None and transcript_files is None:
        raise ValueError("One of 'snapshots' or 'transcript_files' is required.")

    if transcript_files is not None:
        if llm_client is None:
            llm_client = ClaudeClient(settings=_settings)
        source_mode: SourceExecutionMode = "LIVE_OR_STUB_EXTRACTION"
        built_snapshots: list[MeetingSnapshot] = []
        for idx, file_path in enumerate(transcript_files, start=1):
            res, _ = extract_and_save_transcript(
                file_path,
                storage=storage,
                llm_client=llm_client,
                meeting_number=idx,
            )
            built_snapshots.append(
                MeetingSnapshot(
                    meeting=res.meeting,
                    requirements=res.requirements,
                    open_decisions=res.open_decisions,
                    conflicts=res.conflicts,
                )
            )
        ordered_snapshots = built_snapshots
    else:
        source_mode = "STRUCTURED_FIXTURE"
        ordered_snapshots = sorted(snapshots or (), key=lambda s: s.meeting.meeting_number)
        if persist_extracted_meetings:
            existing_mtgs = {m.meeting_number for m in storage.list_meetings()}
            existing_reqs = {r.req_id for r in storage.list_requirements()}
            existing_opens = {o.open_id for o in storage.list_open_decisions()}
            for snap in ordered_snapshots:
                if snap.meeting.meeting_number not in existing_mtgs:
                    storage.insert_meeting(snap.meeting)
                    existing_mtgs.add(snap.meeting.meeting_number)
                for req in snap.requirements:
                    if req.req_id not in existing_reqs:
                        storage.insert_requirement(req)
                        existing_reqs.add(req.req_id)
                for od in snap.open_decisions:
                    if od.open_id not in existing_opens:
                        storage.insert_open_decision(od)
                        existing_opens.add(od.open_id)

    comparison: ChronologicalComparisonResult = compare_meetings_chronologically(
        ordered_snapshots,
        llm_client=None,  # Deterministic matching by default; avoid unapproved paid calls
    )
    save_scope_changes(storage, comparison.all_scope_changes)

    merged_open_decisions: list[OpenDecision] = list(comparison.latest_open_decisions)
    seen_open_ids = {o.open_id for o in merged_open_decisions}
    existing_storage_opens = {o.open_id for o in storage.list_open_decisions()}
    for extra_od in extra_open_decisions:
        if extra_od.open_id not in seen_open_ids:
            merged_open_decisions.append(extra_od)
            seen_open_ids.add(extra_od.open_id)
        if extra_od.open_id not in existing_storage_opens:
            storage.insert_open_decision(extra_od)
            existing_storage_opens.add(extra_od.open_id)

    kb_summary = verify_requirements_batch(
        comparison.latest_requirements,
        kb_client,
        storage=storage,
        include_open=False,
    )

    task_plan = build_task_breakdown(
        comparison.latest_requirements,
        open_decisions=merged_open_decisions,
        scope_changes=comparison.all_scope_changes,
        kb_outcomes=kb_summary.outcomes,
    )
    save_developer_tasks(storage, task_plan)

    bundle = DocumentBundleInput(
        project_name=project_name,
        client_name=client_name,
        requirements=comparison.latest_requirements,
        open_decisions=merged_open_decisions,
        scope_changes=comparison.all_scope_changes,
        kb_outcomes=kb_summary.outcomes,
        kb_checks=[o.check for o in kb_summary.outcomes],
        task_plan=task_plan,
    )

    deliverables = compose_all_deliverables(bundle)
    wf = ApprovalWorkflowManager(storage)
    draft_documents: dict[ArtifactType, ManagedDocument] = {}
    for artifact_type, deliverable in deliverables.items():
        draft_documents[artifact_type] = wf.create_draft(
            deliverable,
            bundle=bundle,
            created_by=f"Pipeline ({source_mode})",
        )

    return PipelineRunSummary(
        source_mode=source_mode,
        meeting_numbers=comparison.meeting_numbers,
        requirements_total=len(comparison.latest_requirements),
        open_decisions_total=len(merged_open_decisions),
        scope_changes_count=len(comparison.all_scope_changes),
        kb_summary=kb_summary,
        task_plan=task_plan,
        bundle=bundle,
        draft_documents=draft_documents,
    )
