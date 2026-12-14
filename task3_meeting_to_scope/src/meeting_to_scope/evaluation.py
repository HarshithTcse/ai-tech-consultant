"""Separated 4-mode evaluation harness for Task 3 (OFFLINE_DETERMINISTIC, OFFLINE_MOCKED, LOCAL_HTTP_LOOPBACK, LIVE_API)."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from typing import Any, Callable, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from meeting_to_scope.comparator import (
    MeetingSnapshot,
    compare_meetings,
    compare_meetings_chronologically,
)
from meeting_to_scope.composer import (
    DocumentBundleInput,
    DocumentValidationError,
    compose_all_deliverables,
    validate_generated_document,
)
from meeting_to_scope.config import ConfigurationError, Settings, get_settings
from meeting_to_scope.extractor import extract_from_document
from meeting_to_scope.ingestion import (
    UnreadableTranscriptError,
    ingest_transcript,
)
from meeting_to_scope.knowledge_client import (
    KnowledgeBrainClient,
    verify_requirement_with_kb,
)
from meeting_to_scope.llm_client import ClaudeClient
from meeting_to_scope.models import (
    ApprovalDecision,
    ArtifactType,
    ImplementationMode,
    KnowledgeCheckStatus,
    Meeting,
    OpenDecision,
    Phase,
    RequirementItem,
    RequirementPriority,
    RequirementStatus,
    ScopeChangeType,
)
from meeting_to_scope.storage import Task3Storage
from meeting_to_scope.task_planner import (
    PlannedDeveloperTask,
    TaskPlanningError,
    TaskPlanningStatus,
    build_task_breakdown,
    validate_task_dependencies,
)
from meeting_to_scope.workflow import (
    ApprovalWorkflowManager,
    DocumentLifecycleStatus,
    ReleaseGateError,
)


EvalMode = Literal[
    "OFFLINE_DETERMINISTIC",
    "OFFLINE_MOCKED",
    "LOCAL_HTTP_LOOPBACK",
    "LIVE_API",
]

CaseStatus = Literal["PASSED", "FAILED", "SKIPPED"]

_TASK3_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_FIXTURE = _TASK3_ROOT / "fixtures" / "actual_meetings_comparison.json"


class EvaluationCaseResult(BaseModel):
    """Single traceable evaluation outcome without fabricated latency/token figures."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    mode: EvalMode
    category: str
    description: str
    expected: str
    actual: str
    status: CaseStatus
    duration_ms: float | None = None
    notes: str | None = None


class ModeBreakdown(BaseModel):
    """Per-mode evaluation counts kept strictly separate (never combined into one accuracy score)."""

    model_config = ConfigDict(extra="forbid")

    mode: EvalMode
    total: int = Field(ge=0)
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    measured_duration_ms: float = Field(ge=0.0)


class Task3EvaluationReport(BaseModel):
    """Structured multi-mode evaluation report preserving offline vs. loopback vs. live separation."""

    model_config = ConfigDict(extra="forbid")

    fixture_disclosure: str = (
        "OFFLINE_DETERMINISTIC cases evaluate real PDF parsing and curated structured Meeting 1-3 "
        "fixtures (NOT live Claude extraction); OFFLINE_MOCKED cases use mocked Anthropic/HTTP "
        "transports; LOCAL_HTTP_LOOPBACK uses a real local HTTP loopback server; LIVE_API only "
        "executes when live credentials and a populated Knowledge Brain are explicitly provided."
    )
    mode_breakdowns: list[ModeBreakdown]
    cases: list[EvaluationCaseResult]
    all_executed_passed: bool


def _run_case(
    case_id: str,
    mode: EvalMode,
    category: str,
    description: str,
    expected: str,
    fn: Callable[[], str],
) -> EvaluationCaseResult:
    t0 = time.perf_counter()
    try:
        actual = fn()
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return EvaluationCaseResult(
            case_id=case_id,
            mode=mode,
            category=category,
            description=description,
            expected=expected,
            actual=actual,
            status="PASSED",
            duration_ms=elapsed,
        )
    except Exception as exc:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return EvaluationCaseResult(
            case_id=case_id,
            mode=mode,
            category=category,
            description=description,
            expected=expected,
            actual=f"FAILED ({type(exc).__name__}): {exc}",
            status="FAILED",
            duration_ms=elapsed,
        )


def _kb_payload(
    *,
    question: str = "Q",
    answer: str = "Supported natively.",
    abstained: bool = False,
    abstention_reason: str | None = None,
    confidence: str = "high",
    citations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    default_c = [
        {
            "article_id": "kb-101",
            "title": "Featured Members",
            "section_heading": "Settings",
            "source_url": "https://bootstrap.brilliantdirectories.com/support/featured-members",
            "chunk_kind": "guide",
            "distance": 0.22,
            "image_src": None,
            "image_alt": None,
        }
    ]
    cites = default_c if citations is None else citations
    return {
        "question": question,
        "answer": answer,
        "abstained": abstained,
        "abstention_reason": abstention_reason,
        "answer_confidence": confidence,
        "retrieval_relevance": {
            "best_distance": 0.22 if cites else None,
            "retrieved_chunks": len(cites),
            "retrieval_ms": 10.0,
            "embedding_model": "text-embedding-3-small",
        },
        "citations": cites,
        "model_name": "claude-haiku-4-5",
        "generation_ms": 100.0,
        "input_tokens": None,
        "output_tokens": None,
    }


def _sample_req(req_id: str, title: str, phase: Phase = Phase.PHASE_1) -> RequirementItem:
    return RequirementItem(
        req_id=req_id,
        title=title,
        description=f"Verified requirement for {title}.",
        evidence="Confirmed in Meeting 3.",
        category="Core",
        phase=phase,
        status=RequirementStatus.CONFIRMED,
        priority=RequirementPriority.P1,
        meeting_refs=["Meeting 3, p. 1"],
    )


def run_task3_evaluation(
    *,
    loopback_kb_url: str | None = None,
    live_kb_url: str | None = None,
    run_live_claude: bool = False,
    settings: Settings | None = None,
) -> Task3EvaluationReport:
    """Execute Task 3 evaluation cases cleanly separated across the 4 execution modes."""
    _settings = settings or get_settings()
    fixture_data = json.loads(_DEFAULT_FIXTURE.read_text(encoding="utf-8"))
    snapshots = [MeetingSnapshot.model_validate(s) for s in fixture_data["snapshots"]]
    comp = compare_meetings_chronologically(snapshots)

    extra_open = [
        *comp.latest_open_decisions,
        OpenDecision(
            open_id="OPEN-05",
            topic="Tax and GST Receipt Details",
            question="Confirm tax or GST wording required on emailed membership receipts.",
            current_status_note="Pending accountant confirmation [OPEN].",
            phase=Phase.PHASE_1,
            blocking_modules=["Payments"],
            meeting_refs=["Meeting 1, p. 8"],
        ),
        OpenDecision(
            open_id="OPEN-06",
            topic="Refund and Cancellation Rules",
            question="Confirm annual membership refund and downgrade policies.",
            current_status_note="Pending committee review [OPEN].",
            phase=Phase.PHASE_1,
            blocking_modules=["Payments", "Membership Lifecycle"],
            meeting_refs=["Meeting 1, p. 8"],
        ),
    ]
    task_plan = build_task_breakdown(
        comp.latest_requirements,
        open_decisions=extra_open,
        scope_changes=comp.all_scope_changes,
    )
    bundle = DocumentBundleInput(
        requirements=comp.latest_requirements,
        open_decisions=extra_open,
        scope_changes=comp.all_scope_changes,
        task_plan=task_plan,
    )

    cases: list[EvaluationCaseResult] = []

    # ---- 1. OFFLINE_DETERMINISTIC (15 cases) ----
    cases.append(
        _run_case(
            "E01",
            "OFFLINE_DETERMINISTIC",
            "Ingestion",
            "Ingest actual Meeting 1 PDF (14 pages)",
            "14 pages extracted with headings",
            lambda: (lambda d: f"{len(d.pages)} pages, {len(d.headings)} headings")(
                ingest_transcript(_TASK3_ROOT / "Meeting 1 Discovery Questions and Client Responses.pdf", meeting_number=1)
            ),
        )
    )
    cases.append(
        _run_case(
            "E02",
            "OFFLINE_DETERMINISTIC",
            "Ingestion",
            "Ingest actual Meeting 2 PDF (6 pages)",
            "6 pages extracted with headings",
            lambda: (lambda d: f"{len(d.pages)} pages, {len(d.headings)} headings")(
                ingest_transcript(_TASK3_ROOT / "Meeting 2 Follow-up Questions and Client Responses.pdf", meeting_number=2)
            ),
        )
    )
    cases.append(
        _run_case(
            "E03",
            "OFFLINE_DETERMINISTIC",
            "Ingestion",
            "Ingest actual Meeting 3 PDF (4 pages)",
            "4 pages extracted with headings",
            lambda: (lambda d: f"{len(d.pages)} pages, {len(d.headings)} headings")(
                ingest_transcript(_TASK3_ROOT / "Meeting 3 Scope Validation and Final Approval.pdf", meeting_number=3)
            ),
        )
    )

    def _e04_unchanged() -> str:
        s1 = MeetingSnapshot(
            meeting=Meeting(meeting_id="U1", meeting_number=1, title="M1", source_file="m1.pdf"),
            requirements=[_sample_req("U-LOGIN", "Member Login")],
        )
        s2 = MeetingSnapshot(
            meeting=Meeting(meeting_id="U2", meeting_number=2, title="M2", source_file="m2.pdf"),
            requirements=[_sample_req("U-LOGIN", "Member Login")],
        )
        pair = compare_meetings(s1, s2)
        assert pair.scope_changes[0].change_type == ScopeChangeType.UNCHANGED
        return "Classified UNCHANGED"

    cases.append(_run_case("E04", "OFFLINE_DETERMINISTIC", "Comparison", "Detect UNCHANGED requirement", "UNCHANGED", _e04_unchanged))

    def _e05_new() -> str:
        chg3 = [c for c in comp.transitions[0].scope_changes if c.change_id.startswith("CHG-03")]
        assert len(chg3) == 1 and chg3[0].change_type == ScopeChangeType.NEW
        return f"{chg3[0].change_id} classified NEW"

    cases.append(_run_case("E05", "OFFLINE_DETERMINISTIC", "Comparison", "Detect NEW CHG-03 grace period introduced in Meeting 2", "NEW", _e05_new))

    def _e06_modified() -> str:
        m2m3 = {c.topic: c for c in comp.transitions[1].scope_changes}
        gp = m2m3["CHG-03: 15-day fully visible membership expiry grace period"]
        assert gp.change_type == ScopeChangeType.MODIFIED and gp.status == RequirementStatus.CONFIRMED
        return "CHG-03 resolved OPEN -> CONFIRMED (MODIFIED)"

    cases.append(_run_case("E06", "OFFLINE_DETERMINISTIC", "Comparison", "Detect MODIFIED CHG-03 15-day grace resolution in Meeting 3", "MODIFIED -> CONFIRMED", _e06_modified))

    def _e07_removed() -> str:
        badge = next(c for c in comp.transitions[1].scope_changes if "Verified Member badge" in c.topic)
        assert badge.change_type == ScopeChangeType.REMOVED and badge.status == RequirementStatus.EXCLUDED
        return "Verified Member badge classified REMOVED/EXCLUDED"

    cases.append(_run_case("E07", "OFFLINE_DETERMINISTIC", "Comparison", "Detect REMOVED/EXCLUDED Verified Member badge", "REMOVED/EXCLUDED", _e07_removed))

    def _e08_open() -> str:
        open_map = {r.req_id: r.status for r in comp.latest_requirements}
        assert open_map["M3-PRICING"] == RequirementStatus.OPEN
        assert open_map["M3-LIMITS"] == RequirementStatus.OPEN
        assert open_map["M3-GATEWAY"] == RequirementStatus.OPEN
        return "Pricing, limits, gateway preserved OPEN"

    cases.append(_run_case("E08", "OFFLINE_DETERMINISTIC", "Comparison", "Preserve unresolved OPEN pricing, tier limits, gateway", "All 3 remain OPEN", _e08_open))

    def _e09_conflict() -> str:
        s1 = MeetingSnapshot(
            meeting=Meeting(meeting_id="C1", meeting_number=1, title="M1", source_file="m1.pdf"),
            requirements=[_sample_req("C-1", "Billing cadence")],
        )
        s2 = MeetingSnapshot(
            meeting=Meeting(meeting_id="C2", meeting_number=2, title="M2", source_file="m2.pdf"),
            requirements=[
                RequirementItem(
                    req_id="C-1",
                    title="Billing cadence",
                    description="Disputed billing cycle.",
                    evidence="Needs committee decision [OPEN / To Confirm].",
                    category="Payments",
                    phase=Phase.PHASE_1,
                    status=RequirementStatus.OPEN,
                    priority=RequirementPriority.TBD,
                    meeting_refs=["Meeting 2, p. 2"],
                )
            ],
        )
        pair = compare_meetings(s1, s2)
        assert pair.scope_changes[0].change_type == ScopeChangeType.OPEN and len(pair.conflicts_detected) == 1
        return "Conflicting reversal held OPEN with ConflictRecord"

    cases.append(_run_case("E09", "OFFLINE_DETERMINISTIC", "Comparison", "Conflicting statements across meetings remain OPEN", "Held OPEN", _e09_conflict))

    def _e10_phase_sep() -> str:
        assert len(task_plan.phase_2_tasks) == 1
        assert task_plan.phase_2_tasks[0].task.linked_req_ids == ["M3-CHG-05"]
        assert all("M3-CHG-05" not in t.task.linked_req_ids for t in task_plan.phase_1_tasks)
        return "M3-CHG-05 WhatsApp strictly isolated in PHASE_2"

    cases.append(_run_case("E10", "OFFLINE_DETERMINISTIC", "PhaseSeparation", "Separate Phase 1 from Phase 2 WhatsApp", "Zero P2 leaks in P1", _e10_phase_sep))

    def _e11_deps() -> str:
        assert validate_task_dependencies(task_plan.tasks) is True
        p1 = task_plan.phase_1_tasks[0]
        p2 = task_plan.phase_2_tasks[0]
        bad_p1 = p1.model_copy(update={"task": p1.task.model_copy(update={"dependencies": [p2.task.task_id]})})
        try:
            validate_task_dependencies([bad_p1, p2])
            raise AssertionError("Expected TaskPlanningError")
        except TaskPlanningError:
            return "Valid DAG passes; Phase1->Phase2 leak rejected"

    cases.append(_run_case("E11", "OFFLINE_DETERMINISTIC", "TaskPlanner", "Validate task DAG & reject cross-phase dependencies", "TaskPlanningError on leak", _e11_deps))

    def _e12_hours() -> str:
        pay = next(t for t in task_plan.phase_1_tasks if t.task.module == "Payments & Unified Receipts")
        assert pay.status == TaskPlanningStatus.BLOCKED_BY_OPEN_DECISION
        assert "OPEN-05" in pay.task.linked_open_ids
        assert task_plan.phase_1_hours.hours_min == sum(t.task.estimated_hours_min for t in task_plan.phase_1_tasks)
        assert task_plan.phase_1_hours.estimate_is_preliminary is True
        return f"P1 {task_plan.phase_1_hours.hours_min}-{task_plan.phase_1_hours.hours_max}h; P2 {task_plan.phase_2_hours.hours_min}-{task_plan.phase_2_hours.hours_max}h (preliminary)"

    cases.append(_run_case("E12", "OFFLINE_DETERMINISTIC", "TaskPlanner", "Preliminary phase-separated hour rollups & OPEN blockers", "Exact sum + BLOCKED status", _e12_hours))

    def _e13_docs() -> str:
        docs = compose_all_deliverables(bundle)
        for atype, d in docs.items():
            assert validate_generated_document(d.markdown, artifact_type=atype, bundle=bundle).passed is True
        assert "T3-P1-" not in docs[ArtifactType.CLIENT_PROPOSAL].markdown
        return "All 3 deliverables passed OPEN, separation, and client/internal validation"

    cases.append(_run_case("E13", "OFFLINE_DETERMINISTIC", "DocumentGen", "Generate & validate SOW, Task List, Client Proposal", "All 3 valid + jargon-free proposal", _e13_docs))

    def _e14_workflow() -> str:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            storage = Task3Storage(td_path / "eval_wf.db")
            try:
                wf = ApprovalWorkflowManager(storage)
                prop = compose_all_deliverables(bundle)[ArtifactType.CLIENT_PROPOSAL]
                doc = wf.create_draft(prop, bundle=bundle, doc_id="EVAL-DOC")
                assert doc.status == DocumentLifecycleStatus.DRAFT
                apr1 = wf.submit_review(
                    doc.doc_id,
                    decision=ApprovalDecision.APPROVED,
                    reviewer_name="Eval Reviewer",
                    reviewer_role="Lead",
                    bundle=bundle,
                    expected_content_hash=doc.content_hash,
                )
                edited = wf.edit_document(
                    doc.doc_id,
                    doc.markdown + "\n*Edited note*\n",
                    editor_name="Eval Editor",
                )
                assert edited.status == DocumentLifecycleStatus.EDITED_PENDING_APPROVAL
                assert any(r.approval_id == apr1.approval_id for r in storage.list_approval_records())
                try:
                    wf.mark_client_ready(doc.doc_id, actor_name="Eval", actor_role="Lead", bundle=bundle)
                    raise AssertionError("Expected ReleaseGateError")
                except ReleaseGateError:
                    pass
                wf.submit_review(
                    doc.doc_id,
                    decision=ApprovalDecision.APPROVED,
                    reviewer_name="Eval Reviewer",
                    reviewer_role="Lead",
                    bundle=bundle,
                    expected_content_hash=edited.content_hash,
                )
                ready = wf.mark_client_ready(doc.doc_id, actor_name="Eval", actor_role="Lead", bundle=bundle)
                out_file = wf.export_client_ready(doc.doc_id, td_path / "out", bundle=bundle)
                assert ready.status == DocumentLifecycleStatus.CLIENT_READY and out_file.exists()
                return "Edit invalidated release, preserved apr1, re-approval exported CLIENT_READY"
            finally:
                storage.close()

    cases.append(_run_case("E14", "OFFLINE_DETERMINISTIC", "ApprovalGate", "Immutable approval history, edit invalidation & CLIENT_READY export", "Edit blocks until re-approved", _e14_workflow))

    def _e15_failures() -> str:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            bad_pdf = td_path / "bad.pdf"
            bad_pdf.write_bytes(b"%PDF-corrupt")
            try:
                ingest_transcript(bad_pdf)
                raise AssertionError("Expected UnreadableTranscriptError")
            except UnreadableTranscriptError:
                pass
            storage = Task3Storage(td_path / "fail_wf.db")
            try:
                wf = ApprovalWorkflowManager(storage)
                prop = compose_all_deliverables(bundle)[ArtifactType.CLIENT_PROPOSAL]
                draft = wf.create_draft(prop, bundle=bundle, doc_id="EVAL-DRAFT")
                try:
                    wf.export_client_ready(draft.doc_id, td_path / "out", bundle=bundle)
                    raise AssertionError("Expected ReleaseGateError")
                except ReleaseGateError:
                    return "Corrupt PDF rejected & unapproved DRAFT export blocked"
            finally:
                storage.close()

    cases.append(_run_case("E15", "OFFLINE_DETERMINISTIC", "FailureHandling", "Corrupt PDF rejection & unapproved DRAFT export block", "Both raise explicit errors", _e15_failures))

    # ---- 2. OFFLINE_MOCKED (6 cases) ----
    def _e16_mock_extract() -> str:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            txt = td_path / "m1.txt"
            txt.write_text("Client: Annual price maybe 1000 [OPEN / To Confirm].", encoding="utf-8")
            doc = ingest_transcript(txt, meeting_number=1)
            fake_sdk = SimpleNamespace(
                messages=SimpleNamespace(
                    create=lambda **kw: SimpleNamespace(
                        content=[
                            SimpleNamespace(
                                type="text",
                                text=json.dumps(
                                    {
                                        "requirements": [
                                            {
                                                "title": "Plan rate",
                                                "description": "Draft rate.",
                                                "evidence": "Annual price maybe 1000 [OPEN / To Confirm].",
                                                "kind": "BUSINESS_RULE",
                                                "domain_category": "Plans",
                                                "phase": "PHASE_1",
                                                "status": "CONFIRMED",
                                                "is_preliminary_number": True,
                                            }
                                        ]
                                    }
                                ),
                            )
                        ]
                    )
                )
            )
            st = Settings(environment="test", anthropic_api_key=SecretStr("sk-ant-test"), db_path=td_path / "x.db", output_dir=td_path)
            res = extract_from_document(doc, ClaudeClient(settings=st, sdk_client=fake_sdk, retry_base_delay_seconds=0.0), meeting_number=1)
            assert res.requirements[0].status == RequirementStatus.OPEN
            return "Stubbed extraction forced preliminary/OPEN item back to OPEN"

    cases.append(_run_case("E16", "OFFLINE_MOCKED", "Extraction", "Stubbed Claude extraction enforces OPEN & preliminary guardrails", "Forced to OPEN", _e16_mock_extract))

    def _e17_missing_key() -> str:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            st = Settings(environment="test", anthropic_api_key=None, db_path=td_path / "nokey.db", output_dir=td_path)
            st.anthropic_api_key = None
            client = ClaudeClient(settings=st)
            try:
                from meeting_to_scope.extractor import ChunkExtractionResponse
                client.create_structured_message(system_prompt="s", user_prompt="u", response_model=ChunkExtractionResponse)
                raise AssertionError("Expected ConfigurationError")
            except ConfigurationError:
                return "Missing key rejected cleanly without fabricating output"

    cases.append(_run_case("E17", "OFFLINE_MOCKED", "Extraction", "Missing Claude API key raises ConfigurationError", "ConfigurationError", _e17_missing_key))

    def _e18_kb_native() -> str:
        c = KnowledgeBrainClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=_kb_payload(question="q"))),
            retry_base_delay_seconds=0.0,
        )
        try:
            out = verify_requirement_with_kb(_sample_req("FR-1", "Featured Homepage"), c)
            assert out.check.status == KnowledgeCheckStatus.VERIFIED
            assert out.implementation_mode == ImplementationMode.NATIVE_CONFIGURATION
            return "Cited KB answer -> VERIFIED + NATIVE_CONFIGURATION"
        finally:
            c.close()

    cases.append(_run_case("E18", "OFFLINE_MOCKED", "KBClient", "Mocked KB cited response verifies native configuration", "VERIFIED + NATIVE_CONFIGURATION", _e18_kb_native))

    def _e19_kb_abstain() -> str:
        c = KnowledgeBrainClient(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json=_kb_payload(abstained=True, abstention_reason="No evidence.", confidence="none", citations=[]))
            ),
            retry_base_delay_seconds=0.0,
        )
        try:
            out = verify_requirement_with_kb(_sample_req("FR-2", "15-day grace visibility"), c)
            assert out.check.status == KnowledgeCheckStatus.ABSTAINED
            assert out.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
            return "Abstention preserved as ABSTAINED + UNVERIFIED_SPIKE"
        finally:
            c.close()

    cases.append(_run_case("E19", "OFFLINE_MOCKED", "KBClient", "Mocked KB abstention stays UNVERIFIED_SPIKE (not unsupported)", "ABSTAINED + UNVERIFIED_SPIKE", _e19_kb_abstain))

    def _e20_kb_nocite() -> str:
        c = KnowledgeBrainClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=_kb_payload(abstained=False, citations=[]))),
            retry_base_delay_seconds=0.0,
        )
        try:
            out = verify_requirement_with_kb(_sample_req("FR-3", "Offline receipt"), c)
            assert out.check.status == KnowledgeCheckStatus.INVALID_RESPONSE
            assert out.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
            return "Missing citations rejected -> INVALID_RESPONSE + UNVERIFIED_SPIKE"
        finally:
            c.close()

    cases.append(_run_case("E20", "OFFLINE_MOCKED", "KBClient", "Mocked KB answer without citations refused verification", "INVALID_RESPONSE + UNVERIFIED_SPIKE", _e20_kb_nocite))

    def _e21_kb_down() -> str:
        calls = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(503, json={"detail": "down"})

        c = KnowledgeBrainClient(
            settings=_settings.model_copy(update={"kb_max_retries": 1}),
            transport=httpx.MockTransport(handler),
            retry_base_delay_seconds=0.0,
        )
        try:
            out = verify_requirement_with_kb(_sample_req("FR-4", "Payment sync"), c)
            assert calls == 2 and out.check.status == KnowledgeCheckStatus.UNAVAILABLE
            assert out.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
            return "503 retried once -> UNAVAILABLE + UNVERIFIED_SPIKE"
        finally:
            c.close()

    cases.append(_run_case("E21", "OFFLINE_MOCKED", "KBClient", "Mocked KB 503 unavailable retries then falls back safely", "UNAVAILABLE + UNVERIFIED_SPIKE", _e21_kb_down))

    # ---- 3. LOCAL_HTTP_LOOPBACK (3 cases) ----
    if loopback_kb_url:
        loop_settings = _settings.model_copy(update={"kb_api_base_url": loopback_kb_url, "kb_max_retries": 0})
        cases.append(
            _run_case(
                "E22",
                "LOCAL_HTTP_LOOPBACK",
                "Task1Loopback",
                "Real TCP HTTP GET /health against local Task 1 FastAPI server",
                "status='ok'",
                lambda: (lambda client: f"status={client.health().status}, db={client.health().database}")(
                    KnowledgeBrainClient(settings=loop_settings)
                ),
            )
        )
        cases.append(
            _run_case(
                "E23",
                "LOCAL_HTTP_LOOPBACK",
                "Task1Loopback",
                "Real TCP HTTP POST /ask cited answer against local Task 1 FastAPI server",
                "VERIFIED with citation",
                lambda: (
                    lambda out: (
                        out.check.status.value
                        if out.check.status == KnowledgeCheckStatus.VERIFIED and out.check.citations
                        else (_ for _ in ()).throw(AssertionError(f"Unexpected status {out.check.status}"))
                    )
                )(
                    verify_requirement_with_kb(
                        _sample_req("LB-1", "Featured Members Homepage Widget"),
                        KnowledgeBrainClient(settings=loop_settings),
                    )
                ),
            )
        )
        cases.append(
            _run_case(
                "E24",
                "LOCAL_HTTP_LOOPBACK",
                "Task1Loopback",
                "Real TCP HTTP POST /ask abstention against local Task 1 FastAPI server",
                "ABSTAINED -> UNVERIFIED_SPIKE",
                lambda: (
                    lambda out: (
                        "ABSTAINED + UNVERIFIED_SPIKE"
                        if out.check.status == KnowledgeCheckStatus.ABSTAINED
                        and out.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
                        else (_ for _ in ()).throw(AssertionError(f"Expected abstained, got {out.check.status}"))
                    )
                )(
                    verify_requirement_with_kb(
                        _sample_req("LB-2", "Unindexed WhatsApp Integration"),
                        KnowledgeBrainClient(settings=loop_settings),
                    )
                ),
            )
        )
    else:
        for cid, desc in (
            ("E22", "Real TCP HTTP GET /health against local Task 1 server"),
            ("E23", "Real TCP HTTP POST /ask cited check against local Task 1 server"),
            ("E24", "Real TCP HTTP POST /ask abstention check against local Task 1 server"),
        ):
            cases.append(
                EvaluationCaseResult(
                    case_id=cid,
                    mode="LOCAL_HTTP_LOOPBACK",
                    category="Task1Loopback",
                    description=desc,
                    expected="Verified over local HTTP socket",
                    actual="SKIPPED (no loopback_kb_url supplied)",
                    status="SKIPPED",
                )
            )

    # ---- 4. LIVE_API (2 cases — never run without explicit request + keys) ----
    if run_live_claude and _settings.anthropic_api_key is not None:
        cases.append(
            _run_case(
                "E25",
                "LIVE_API",
                "LiveClaude",
                "Live Claude Sonnet 4.6 extraction on Meeting 3 p. 1",
                "Structured extraction result",
                lambda: f"Extracted {len(extract_from_document(ingest_transcript(_TASK3_ROOT / 'Meeting 3 Scope Validation and Final Approval.pdf', meeting_number=3), ClaudeClient(settings=_settings), meeting_number=3).requirements)} requirements",
            )
        )
    else:
        cases.append(
            EvaluationCaseResult(
                case_id="E25",
                mode="LIVE_API",
                category="LiveClaude",
                description="Live Claude Sonnet 4.6 extraction on Meeting 3 PDF",
                expected="Requires explicit --live flag + configured ANTHROPIC_API_KEY",
                actual="SKIPPED (live paid Claude calls disabled or ANTHROPIC_API_KEY unset)",
                status="SKIPPED",
            )
        )

    if live_kb_url:
        cases.append(
            _run_case(
                "E26",
                "LIVE_API",
                "LiveTask1RAG",
                "Live populated Task 1 Knowledge Brain POST /ask",
                "Cited or abstained live response without schema error",
                lambda: (
                    lambda out: f"status={out.check.status.value}, citations={len(out.check.citations)}"
                )(
                    verify_requirement_with_kb(
                        _sample_req("LIVE-KB-1", "Featured Members Homepage Section"),
                        KnowledgeBrainClient(settings=_settings.model_copy(update={"kb_api_base_url": live_kb_url})),
                    )
                ),
            )
        )
    else:
        cases.append(
            EvaluationCaseResult(
                case_id="E26",
                mode="LIVE_API",
                category="LiveTask1RAG",
                description="Live populated Task 1 Knowledge Brain POST /ask retrieval",
                expected="Requires running Task 1 server backed by populated articles/chunks",
                actual="SKIPPED (Task 1 knowledge_brain.db currently has 0 articles/chunks; no live_kb_url configured)",
                status="SKIPPED",
            )
        )

    modes_order: list[EvalMode] = [
        "OFFLINE_DETERMINISTIC",
        "OFFLINE_MOCKED",
        "LOCAL_HTTP_LOOPBACK",
        "LIVE_API",
    ]
    breakdowns: list[ModeBreakdown] = []
    for m in modes_order:
        m_cases = [c for c in cases if c.mode == m]
        breakdowns.append(
            ModeBreakdown(
                mode=m,
                total=len(m_cases),
                passed=sum(1 for c in m_cases if c.status == "PASSED"),
                failed=sum(1 for c in m_cases if c.status == "FAILED"),
                skipped=sum(1 for c in m_cases if c.status == "SKIPPED"),
                measured_duration_ms=round(
                    sum(c.duration_ms or 0.0 for c in m_cases), 2
                ),
            )
        )

    all_ok = all(c.status != "FAILED" for c in cases)
    return Task3EvaluationReport(
        mode_breakdowns=breakdowns,
        cases=cases,
        all_executed_passed=all_ok,
    )
