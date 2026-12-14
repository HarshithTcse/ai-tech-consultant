"""Command-line interface for Task 3 (Meeting-to-Scope)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

from meeting_to_scope.comparator import compare_meetings_chronologically, save_scope_changes
from meeting_to_scope.composer import DocumentBundleInput, DocumentValidationError
from meeting_to_scope.config import ConfigurationError, Settings, get_settings
from meeting_to_scope.extractor import extract_and_save_transcript
from meeting_to_scope.ingestion import TranscriptIngestionError, chunk_transcript, ingest_transcript
from meeting_to_scope.knowledge_client import KnowledgeBrainClient, KnowledgeClientError, verify_requirements_batch
from meeting_to_scope.llm_client import ClaudeClient, ClaudeClientError
from meeting_to_scope.models import ApprovalDecision, OpenDecision, Phase
from meeting_to_scope.pipeline import (
    load_meeting_snapshots_from_fixture,
    run_end_to_end_pipeline,
)
from meeting_to_scope.storage import Task3Storage
from meeting_to_scope.task_planner import build_task_breakdown, save_developer_tasks
from meeting_to_scope.workflow import (
    ApprovalWorkflowManager,
    DocumentLifecycleStatus,
    WorkflowError,
)


_TASK3_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_FIXTURE_PATH = _TASK3_ROOT / "fixtures" / "actual_meetings_comparison.json"


def _default_extra_open_decisions() -> list[OpenDecision]:
    return [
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


def _ensure_cli_bundle_table(storage: Task3Storage) -> None:
    storage._conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cli_bundle_snapshots (
            doc_id TEXT PRIMARY KEY,
            bundle_json TEXT NOT NULL
        );
        """
    )


def _save_cli_bundle(storage: Task3Storage, doc_id: str, bundle: DocumentBundleInput) -> None:
    _ensure_cli_bundle_table(storage)
    with storage.transaction():
        storage._conn.execute(
            """
            INSERT INTO cli_bundle_snapshots (doc_id, bundle_json)
            VALUES (?, ?)
            ON CONFLICT(doc_id) DO UPDATE SET bundle_json = excluded.bundle_json
            """,
            (doc_id, bundle.model_dump_json()),
        )


def _load_cli_bundle(storage: Task3Storage, doc_id: str) -> DocumentBundleInput:
    _ensure_cli_bundle_table(storage)
    row = storage._conn.execute(
        "SELECT bundle_json FROM cli_bundle_snapshots WHERE doc_id = ?",
        (doc_id,),
    ).fetchone()
    if row is not None:
        return DocumentBundleInput.model_validate_json(row["bundle_json"])

    # Fallback reconstruction if documents were inserted outside generate-docs
    reqs = storage.list_requirements()
    opens = storage.list_open_decisions()
    changes = storage.list_scope_changes()
    checks = storage.list_knowledge_checks()
    plan = build_task_breakdown(
        reqs,
        open_decisions=opens,
        scope_changes=changes,
        kb_checks=checks,
    )
    return DocumentBundleInput(
        requirements=reqs,
        open_decisions=opens,
        scope_changes=changes,
        kb_checks=checks,
        task_plan=plan,
    )


def _make_settings(args: argparse.Namespace) -> Settings:
    overrides: dict[str, object] = {}
    if getattr(args, "db_path", None):
        overrides["db_path"] = Path(args.db_path)
    if getattr(args, "kb_url", None):
        overrides["kb_api_base_url"] = args.kb_url
    if getattr(args, "output_dir", None):
        overrides["output_dir"] = Path(args.output_dir)
    if overrides:
        base = get_settings()
        return base.model_copy(update=overrides)
    return get_settings()


def _cmd_ingest(args: argparse.Namespace) -> int:
    doc = ingest_transcript(args.file, meeting_number=args.meeting_number)
    chunks = chunk_transcript(doc, chunk_size=args.chunk_size, chunk_overlap=args.chunk_overlap)
    print(
        json.dumps(
            {
                "status": "ok",
                "source_file": doc.source_file,
                "format": doc.file_format.value,
                "meeting_number": doc.meeting_number,
                "title": doc.title,
                "pages": len(doc.pages),
                "headings": len(doc.headings),
                "chunks": len(chunks),
            },
            indent=2,
        )
    )
    return 0


def _cmd_extract(args: argparse.Namespace, settings: Settings) -> int:
    storage = Task3Storage(settings.db_path)
    try:
        llm = ClaudeClient(settings=settings)
        res, pers = extract_and_save_transcript(
            args.file,
            storage=storage,
            llm_client=llm,
            meeting_number=args.meeting_number,
        )
        print(
            json.dumps(
                {
                    "status": "ok",
                    "meeting_id": res.meeting.meeting_id,
                    "chunks_processed": res.chunks_processed,
                    "requirements_extracted": len(res.requirements),
                    "open_decisions_extracted": len(res.open_decisions),
                    "conflicts": len(res.conflicts),
                    "persistence": pers.model_dump(),
                },
                indent=2,
            )
        )
        return 0
    finally:
        storage.close()


def _cmd_compare(args: argparse.Namespace, settings: Settings) -> int:
    snapshots = load_meeting_snapshots_from_fixture(args.fixture)
    comp = compare_meetings_chronologically(snapshots)
    storage = Task3Storage(settings.db_path)
    try:
        pers = save_scope_changes(storage, comp.all_scope_changes)
        print(
            json.dumps(
                {
                    "status": "ok",
                    "source_mode": "STRUCTURED_FIXTURE",
                    "meetings_compared": comp.meeting_numbers,
                    "scope_changes_total": len(comp.all_scope_changes),
                    "latest_requirements": len(comp.latest_requirements),
                    "latest_open_decisions": len(comp.latest_open_decisions),
                    "persistence": pers.model_dump(),
                },
                indent=2,
            )
        )
        return 0
    finally:
        storage.close()


def _cmd_verify_kb(args: argparse.Namespace, settings: Settings) -> int:
    snapshots = load_meeting_snapshots_from_fixture(args.fixture)
    comp = compare_meetings_chronologically(snapshots)
    storage = Task3Storage(settings.db_path)
    client = KnowledgeBrainClient(settings=settings)
    try:
        health_status = "unreachable"
        try:
            h = client.health()
            health_status = f"{h.status} (db={h.database})"
        except KnowledgeClientError as exc:
            health_status = f"unavailable ({exc})"

        summary = verify_requirements_batch(
            comp.latest_requirements,
            client,
            storage=storage,
            include_open=False,
        )
        print(
            json.dumps(
                {
                    "status": "ok",
                    "kb_url": settings.kb_api_base_url,
                    "health": health_status,
                    "checked": summary.total_checked,
                    "verified_native": summary.verified_native_count,
                    "partially_supported": summary.partially_supported_count,
                    "unsupported": summary.unsupported_count,
                    "unverified_spike": summary.unverified_count,
                },
                indent=2,
            )
        )
        return 0
    finally:
        client.close()
        storage.close()


def _cmd_plan_tasks(args: argparse.Namespace, settings: Settings) -> int:
    snapshots = load_meeting_snapshots_from_fixture(args.fixture)
    comp = compare_meetings_chronologically(snapshots)
    storage = Task3Storage(settings.db_path)
    try:
        kb_checks = storage.list_knowledge_checks()
        plan = build_task_breakdown(
            comp.latest_requirements,
            open_decisions=comp.latest_open_decisions,
            scope_changes=comp.all_scope_changes,
            kb_checks=kb_checks,
        )
        pers = save_developer_tasks(storage, plan)
        print(
            json.dumps(
                {
                    "status": "ok",
                    "phase_1_tasks": len(plan.phase_1_tasks),
                    "phase_1_hours_preliminary": [
                        plan.phase_1_hours.hours_min,
                        plan.phase_1_hours.hours_max,
                    ],
                    "phase_2_tasks": len(plan.phase_2_tasks),
                    "phase_2_hours_preliminary": [
                        plan.phase_2_hours.hours_min,
                        plan.phase_2_hours.hours_max,
                    ],
                    "open_decisions_preserved": len(plan.preserved_open_decisions),
                    "persistence": pers.model_dump(),
                },
                indent=2,
            )
        )
        return 0
    finally:
        storage.close()


def _cmd_generate_docs(args: argparse.Namespace, settings: Settings) -> int:
    snapshots = load_meeting_snapshots_from_fixture(args.fixture)
    storage = Task3Storage(settings.db_path)
    kb_client = KnowledgeBrainClient(settings=settings)
    try:
        summary = run_end_to_end_pipeline(
            storage=storage,
            kb_client=kb_client,
            snapshots=snapshots,
            settings=settings,
            extra_open_decisions=_default_extra_open_decisions() if args.include_extra_open else (),
        )
        for doc in summary.draft_documents.values():
            _save_cli_bundle(storage, doc.doc_id, summary.bundle)

        print(
            json.dumps(
                {
                    "status": "ok",
                    "source_mode": summary.source_mode,
                    "note": "All generated documents start strictly in DRAFT and require human approval.",
                    "documents": {
                        k.value: {
                            "doc_id": v.doc_id,
                            "version": v.artifact_version,
                            "status": v.status.value,
                            "content_hash": v.content_hash,
                        }
                        for k, v in summary.draft_documents.items()
                    },
                },
                indent=2,
            )
        )
        return 0
    finally:
        kb_client.close()
        storage.close()


def _cmd_list_docs(settings: Settings) -> int:
    storage = Task3Storage(settings.db_path)
    try:
        wf = ApprovalWorkflowManager(storage)
        docs = wf.list_documents()
        payload = {
            "status": "ok",
            "db_path": str(settings.db_path),
            "output_dir": str(settings.output_dir),
            "anthropic_configured": bool(settings.anthropic_api_key),
            "kb_api_base_url": settings.kb_api_base_url,
            "documents": [
                {
                    "doc_id": d.doc_id,
                    "artifact_type": d.artifact_type.value,
                    "title": d.title,
                    "version": d.artifact_version,
                    "status": d.status.value,
                    "content_hash": d.content_hash,
                    "active_approval_id": d.active_approval_id,
                    "updated_at": d.updated_at.isoformat(),
                }
                for d in docs
            ],
            "audit_events": [
                {
                    "event_id": ev.event_id,
                    "doc_id": ev.doc_id,
                    "artifact_type": ev.artifact_type,
                    "version": ev.artifact_version,
                    "event_type": ev.event_type,
                    "actor": ev.actor_name,
                    "details": ev.details,
                    "occurred_at": ev.occurred_at.isoformat(),
                }
                for ev in wf.list_audit_events()
            ],
        }
        print(json.dumps(payload, indent=2))
        return 0
    finally:
        storage.close()


def _cmd_review(args: argparse.Namespace, settings: Settings) -> int:
    storage = Task3Storage(settings.db_path)
    try:
        wf = ApprovalWorkflowManager(storage)
        doc = wf.get_document(args.doc_id)
        revs = wf.list_revisions(args.doc_id)
        audits = wf.list_audit_events(args.doc_id)
        payload = {
            "doc_id": doc.doc_id,
            "artifact_type": doc.artifact_type.value,
            "version": doc.artifact_version,
            "status": doc.status.value,
            "content_hash": doc.content_hash,
            "active_approval_id": doc.active_approval_id,
            "revisions_count": len(revs),
            "audit_events_count": len(audits),
        }
        if args.show_markdown:
            payload["markdown"] = doc.markdown
        print(json.dumps(payload, indent=2))
        return 0
    finally:
        storage.close()


def _cmd_edit(args: argparse.Namespace, settings: Settings) -> int:
    md_path = Path(args.file)
    if not md_path.exists():
        raise FileNotFoundError(f"Edited markdown file not found: {md_path}")
    new_md = md_path.read_text(encoding="utf-8")
    storage = Task3Storage(settings.db_path)
    try:
        wf = ApprovalWorkflowManager(storage)
        updated = wf.edit_document(
            args.doc_id,
            new_md,
            editor_name=args.editor,
            edit_reason=args.reason,
        )
        print(
            json.dumps(
                {
                    "status": "ok",
                    "doc_id": updated.doc_id,
                    "version": updated.artifact_version,
                    "lifecycle_status": updated.status.value,
                    "content_hash": updated.content_hash,
                    "active_approval_id": updated.active_approval_id,
                },
                indent=2,
            )
        )
        return 0
    finally:
        storage.close()


def _cmd_approve(args: argparse.Namespace, settings: Settings) -> int:
    decision = ApprovalDecision(args.decision)
    storage = Task3Storage(settings.db_path)
    try:
        wf = ApprovalWorkflowManager(storage)
        bundle = _load_cli_bundle(storage, args.doc_id)
        ack = [d.open_id for d in bundle.open_decisions]
        rec = wf.submit_review(
            args.doc_id,
            decision=decision,
            reviewer_name=args.reviewer,
            reviewer_role=args.role,
            bundle=bundle,
            notes=args.notes,
            open_items_acknowledged=ack,
        )
        doc = wf.get_document(args.doc_id)
        print(
            json.dumps(
                {
                    "status": "ok",
                    "approval_id": rec.approval_id,
                    "decision": rec.decision.value,
                    "doc_id": doc.doc_id,
                    "version": doc.artifact_version,
                    "lifecycle_status": doc.status.value,
                    "content_hash": doc.content_hash,
                },
                indent=2,
            )
        )
        return 0
    finally:
        storage.close()


def _cmd_export(args: argparse.Namespace, settings: Settings) -> int:
    storage = Task3Storage(settings.db_path)
    try:
        wf = ApprovalWorkflowManager(storage)
        bundle = _load_cli_bundle(storage, args.doc_id)
        doc = wf.get_document(args.doc_id)
        if doc.status == DocumentLifecycleStatus.APPROVED:
            wf.mark_client_ready(
                args.doc_id,
                actor_name=args.actor,
                actor_role=args.role,
                bundle=bundle,
            )
        exported_path = wf.export_client_ready(
            args.doc_id,
            settings.output_dir,
            bundle=bundle,
            actor_name=args.actor,
        )
        print(
            json.dumps(
                {
                    "status": "ok",
                    "doc_id": args.doc_id,
                    "lifecycle_status": wf.get_document(args.doc_id).status.value,
                    "exported_path": str(exported_path),
                },
                indent=2,
            )
        )
        return 0
    finally:
        storage.close()


def _cmd_run_eval(args: argparse.Namespace, settings: Settings) -> int:
    from meeting_to_scope.evaluation import run_task3_evaluation

    report = run_task3_evaluation(
        live_kb_url=args.kb_url if args.live else None,
        run_live_claude=bool(args.live),
        settings=settings,
    )
    rendered = report.model_dump_json(indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0 if report.all_executed_passed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="meeting_to_scope",
        description="Task 3 Meeting-to-Scope CLI (Stages 1-6).",
    )
    parser.add_argument("--db-path", default=None, help="Override isolated Task 3 SQLite DB path.")
    parser.add_argument("--kb-url", default=None, help="Override Task 1 HTTP base URL.")
    parser.add_argument("--output-dir", default=None, help="Override Task 3 outputs directory.")

    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Parse and chunk a PDF/TXT/MD transcript.")
    p_ingest.add_argument("file", help="Path to transcript file.")
    p_ingest.add_argument("--meeting-number", type=int, default=None)
    p_ingest.add_argument("--chunk-size", type=int, default=3500)
    p_ingest.add_argument("--chunk-overlap", type=int, default=350)

    p_extract = sub.add_parser("extract", help="Extract requirements using Stage 2 Claude client.")
    p_extract.add_argument("file", help="Path to transcript file.")
    p_extract.add_argument("--meeting-number", type=int, default=None)

    p_compare = sub.add_parser("compare", help="Compare Meetings 1-3 chronologically from structured fixtures.")
    p_compare.add_argument("--fixture", default=str(DEFAULT_FIXTURE_PATH))

    p_kb = sub.add_parser("verify-kb", help="Verify requirements against Task 1 HTTP API.")
    p_kb.add_argument("--fixture", default=str(DEFAULT_FIXTURE_PATH))

    p_plan = sub.add_parser("plan-tasks", help="Build Phase 1 & Phase 2 preliminary developer tasks.")
    p_plan.add_argument("--fixture", default=str(DEFAULT_FIXTURE_PATH))

    p_gen = sub.add_parser("generate-docs", help="Run full pipeline and create SOW, Task List & Proposal DRAFTs.")
    p_gen.add_argument("--fixture", default=str(DEFAULT_FIXTURE_PATH))
    p_gen.add_argument("--include-extra-open", action="store_true")

    sub.add_parser("list-docs", help="List managed Task 3 documents and audit history.")

    p_rev = sub.add_parser("review", help="Inspect document draft status, hash, revisions & audit log.")
    p_rev.add_argument("doc_id")
    p_rev.add_argument("--show-markdown", action="store_true")

    p_edit = sub.add_parser("edit", help="Update draft markdown from file and invalidate any prior approval.")
    p_edit.add_argument("doc_id")
    p_edit.add_argument("--file", required=True)
    p_edit.add_argument("--editor", required=True)
    p_edit.add_argument("--reason", default="Human reviewer revision")

    p_app = sub.add_parser("approve", help="Submit explicit human review decision for a document.")
    p_app.add_argument("doc_id")
    p_app.add_argument("--reviewer", required=True)
    p_app.add_argument("--role", default="Senior Consultant")
    p_app.add_argument(
        "--decision",
        choices=[d.value for d in ApprovalDecision],
        default=ApprovalDecision.APPROVED.value,
    )
    p_app.add_argument("--notes", default=None)

    p_exp = sub.add_parser("export", help="Mark APPROVED document CLIENT_READY and export Markdown.")
    p_exp.add_argument("doc_id")
    p_exp.add_argument("--actor", default="Lead Consultant")
    p_exp.add_argument("--role", default="Release Reviewer")

    p_eval = sub.add_parser("run-eval", help="Execute the Task 3 multi-mode evaluation suite.")
    p_eval.add_argument("--output", default=None)
    p_eval.add_argument("--live", action="store_true", help="Attempt LIVE_API checks when keys/KB exist.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = _make_settings(args)

    try:
        if args.command == "ingest":
            return _cmd_ingest(args)
        if args.command == "extract":
            return _cmd_extract(args, settings)
        if args.command == "compare":
            return _cmd_compare(args, settings)
        if args.command == "verify-kb":
            return _cmd_verify_kb(args, settings)
        if args.command == "plan-tasks":
            return _cmd_plan_tasks(args, settings)
        if args.command == "generate-docs":
            return _cmd_generate_docs(args, settings)
        if args.command == "list-docs":
            return _cmd_list_docs(settings)
        if args.command == "review":
            return _cmd_review(args, settings)
        if args.command == "edit":
            return _cmd_edit(args, settings)
        if args.command == "approve":
            return _cmd_approve(args, settings)
        if args.command == "export":
            return _cmd_export(args, settings)
        if args.command == "run-eval":
            return _cmd_run_eval(args, settings)
    except (
        ConfigurationError,
        TranscriptIngestionError,
        ClaudeClientError,
        KnowledgeClientError,
        DocumentValidationError,
        WorkflowError,
        FileNotFoundError,
        ValueError,
    ) as exc:
        print(json.dumps({"status": "error", "error_type": type(exc).__name__, "detail": str(exc)}), file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
