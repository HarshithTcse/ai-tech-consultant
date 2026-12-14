"""End-to-end pipeline, CLI, and real local Task 1 HTTP loopback integration tests."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

from pydantic import SecretStr

_TASK3_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = str(_TASK3_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)
_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from loopback_helper import run_isolated_task1_loopback
from meeting_to_scope import cli
from meeting_to_scope.config import Settings
from meeting_to_scope.knowledge_client import KnowledgeBrainClient
from meeting_to_scope.llm_client import ClaudeClient
from meeting_to_scope.models import ArtifactType, KnowledgeCheckStatus, OpenDecision, Phase
from meeting_to_scope.pipeline import (
    load_meeting_snapshots_from_fixture,
    run_end_to_end_pipeline,
)
from meeting_to_scope.storage import Task3Storage
from meeting_to_scope.workflow import DocumentLifecycleStatus


def test_end_to_end_pipeline_with_live_task1_http_loopback_and_fixture_mode(
    tmp_path: Path,
) -> None:
    fixture_path = _TASK3_ROOT / "fixtures" / "actual_meetings_comparison.json"
    snapshots = load_meeting_snapshots_from_fixture(fixture_path)
    extra_open = [
        OpenDecision(
            open_id="OPEN-05",
            topic="Tax and GST Receipt Details",
            question="Confirm tax or GST wording required on emailed receipts.",
            current_status_note="Pending accountant review [OPEN].",
            phase=Phase.PHASE_1,
            blocking_modules=["Payments"],
            meeting_refs=["Meeting 1, p. 8"],
        )
    ]

    with run_isolated_task1_loopback(tmp_path) as kb_url:
        settings = Settings(
            environment="test",
            kb_api_base_url=kb_url,
            kb_max_retries=0,
            db_path=tmp_path / "pipeline_loopback.db",
            output_dir=tmp_path / "outputs",
        )
        storage = Task3Storage(settings.db_path)
        kb_client = KnowledgeBrainClient(settings=settings)
        try:
            health = kb_client.health()
            assert health.status == "ok"
            assert health.database == "ok"

            summary = run_end_to_end_pipeline(
                storage=storage,
                kb_client=kb_client,
                snapshots=snapshots,
                settings=settings,
                extra_open_decisions=extra_open,
            )
            assert summary.source_mode == "STRUCTURED_FIXTURE"
            assert summary.meeting_numbers == [1, 2, 3]
            assert summary.kb_summary.total_checked >= 5
            assert summary.kb_summary.verified_native_count >= 1
            assert summary.kb_summary.unverified_count >= 1  # WhatsApp P2 triggers abstention in loopback

            # Every generated deliverable starts strictly in DRAFT
            assert set(summary.draft_documents.keys()) == {
                ArtifactType.SCOPE_OF_WORK,
                ArtifactType.DEVELOPER_TASKS,
                ArtifactType.CLIENT_PROPOSAL,
            }
            for doc in summary.draft_documents.values():
                assert doc.status == DocumentLifecycleStatus.DRAFT

            checks = storage.list_knowledge_checks()
            assert any(c.status == KnowledgeCheckStatus.VERIFIED and c.citations for c in checks)
            assert any(c.status == KnowledgeCheckStatus.ABSTAINED for c in checks)
        finally:
            kb_client.close()
            storage.close()


def test_pipeline_transcript_extraction_branch_with_stubbed_claude(tmp_path: Path) -> None:
    pdf_m3 = _TASK3_ROOT / "Meeting 3 Scope Validation and Final Approval.pdf"
    p1_txt = tmp_path / "m1.txt"
    p1_txt.write_text("1. Directory Search\nClient: Search by business name and area.\n", encoding="utf-8")

    def _stub_create(**kwargs: Any) -> Any:
        prompt = kwargs["messages"][0]["content"]
        if "Meeting Number: 1" in prompt:
            payload = {
                "meeting_summary": "M1 search confirmed.",
                "requirements": [
                    {
                        "title": "Public Directory Search",
                        "description": "Search businesses by name and area.",
                        "evidence": "Search by business name and area.",
                        "kind": "FUNCTIONAL",
                        "domain_category": "Directory",
                        "phase": "PHASE_1",
                        "status": "CONFIRMED",
                        "priority": "P0",
                    }
                ],
                "open_decisions": [],
            }
        else:
            payload = {
                "meeting_summary": "M3 validated search and added Phase 2 WhatsApp.",
                "requirements": [
                    {
                        "title": "Public Directory Search",
                        "description": "Search businesses by name, area, and nearby areas.",
                        "evidence": "Area filtering plus nearby businesses confirmed.",
                        "kind": "FUNCTIONAL",
                        "domain_category": "Directory",
                        "phase": "PHASE_1",
                        "status": "CONFIRMED",
                        "priority": "P0",
                    },
                    {
                        "title": "WhatsApp Alerts",
                        "description": "Move WhatsApp reminders to Phase 2.",
                        "evidence": "Keep WhatsApp renewal alerts for Phase 2.",
                        "kind": "FUNCTIONAL",
                        "domain_category": "Notifications",
                        "phase": "PHASE_2",
                        "status": "CONFIRMED",
                        "priority": "P2",
                    },
                ],
                "open_decisions": [
                    {
                        "topic": "Plan Pricing",
                        "question": "Final Basic and Premium fees?",
                        "current_status_note": "Pending committee vote [OPEN].",
                        "phase": "PHASE_1",
                        "blocking_modules": ["Payments"],
                    }
                ],
            }
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(payload))])

    fake_sdk = SimpleNamespace(messages=SimpleNamespace(create=_stub_create))
    settings = Settings(
        environment="test",
        anthropic_api_key=SecretStr("sk-ant-stub-key"),
        db_path=tmp_path / "extract_pipe.db",
        output_dir=tmp_path / "out",
    )
    storage = Task3Storage(settings.db_path)
    llm = ClaudeClient(settings=settings, sdk_client=fake_sdk, retry_base_delay_seconds=0.0)
    # Test KB unavailable fallback cleanly inside the same pipeline
    import httpx
    kb_client = KnowledgeBrainClient(
        settings=settings,
        transport=httpx.MockTransport(lambda req: httpx.Response(503, json={"detail": "offline"})),
        retry_base_delay_seconds=0.0,
    )
    try:
        res = run_end_to_end_pipeline(
            storage=storage,
            kb_client=kb_client,
            transcript_files=[p1_txt, pdf_m3],
            llm_client=llm,
            settings=settings,
        )
        assert res.source_mode == "LIVE_OR_STUB_EXTRACTION"
        assert res.meeting_numbers == [1, 2]
        assert len(res.task_plan.phase_1_tasks) == 1
        assert len(res.task_plan.phase_2_tasks) == 1
        assert res.kb_summary.unverified_count >= 1
    finally:
        kb_client.close()
        storage.close()


def test_cli_full_workflow_and_blocked_unapproved_export(
    tmp_path: Path,
    capsys: Any,
) -> None:
    db_file = tmp_path / "cli_workflow.db"
    out_dir = tmp_path / "cli_outputs"
    fixture_path = str(_TASK3_ROOT / "fixtures" / "actual_meetings_comparison.json")

    with run_isolated_task1_loopback(tmp_path) as kb_url:
        common = ["--db-path", str(db_file), "--kb-url", kb_url, "--output-dir", str(out_dir)]

        # 1. Ingest real PDF
        rc = cli.main([*common, "ingest", str(_TASK3_ROOT / "Meeting 3 Scope Validation and Final Approval.pdf")])
        assert rc == 0
        ingest_out = json.loads(capsys.readouterr().out)
        assert ingest_out["pages"] == 4

        # 2. Generate all 3 DRAFT documents
        rc = cli.main([*common, "generate-docs", "--fixture", fixture_path, "--include-extra-open"])
        assert rc == 0
        gen_out = json.loads(capsys.readouterr().out)
        prop_id = gen_out["documents"]["CLIENT_PROPOSAL"]["doc_id"]
        assert gen_out["documents"]["CLIENT_PROPOSAL"]["status"] == "DRAFT"

        # 3. Export MUST fail while in DRAFT (exit code 2)
        rc = cli.main([*common, "export", prop_id])
        assert rc == 2
        err_out = json.loads(capsys.readouterr().err)
        assert err_out["error_type"] == "ReleaseGateError"

        # 4. Approve via CLI
        rc = cli.main([*common, "approve", prop_id, "--reviewer", "Priya", "--role", "Senior Consultant"])
        assert rc == 0
        app_out = json.loads(capsys.readouterr().out)
        assert app_out["lifecycle_status"] == "APPROVED"

        # 5. Edit via CLI -> invalidates approval, blocks export until re-approved
        rc = cli.main([*common, "review", prop_id, "--show-markdown"])
        assert rc == 0
        rev_out = json.loads(capsys.readouterr().out)
        edited_md = tmp_path / "edited_proposal.md"
        edited_md.write_text(rev_out["markdown"] + "\n*Edited timeline footnote.*\n", encoding="utf-8")

        rc = cli.main([*common, "edit", prop_id, "--file", str(edited_md), "--editor", "Alex"])
        assert rc == 0
        edit_out = json.loads(capsys.readouterr().out)
        assert edit_out["lifecycle_status"] == "EDITED_PENDING_APPROVAL"
        assert edit_out["active_approval_id"] is None

        rc = cli.main([*common, "export", prop_id])
        assert rc == 2
        assert "ReleaseGateError" in capsys.readouterr().err

        # 6. Re-approve and export CLIENT_READY file
        rc = cli.main([*common, "approve", prop_id, "--reviewer", "Priya", "--role", "Senior Consultant"])
        assert rc == 0
        capsys.readouterr()

        rc = cli.main([*common, "export", prop_id, "--actor", "Priya"])
        assert rc == 0
        exp_out = json.loads(capsys.readouterr().out)
        assert exp_out["lifecycle_status"] == "CLIENT_READY"
        assert Path(exp_out["exported_path"]).exists()

        # 7. list-docs reports all 3 generated deliverables and full audit history
        rc = cli.main([*common, "list-docs"])
        assert rc == 0
        list_out = json.loads(capsys.readouterr().out)
        assert len(list_out["documents"]) == 3
        assert len(list_out["audit_events"]) >= 4
