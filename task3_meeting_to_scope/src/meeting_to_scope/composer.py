"""Deterministic document assembly and strict validation for Stage 5 deliverables."""

from __future__ import annotations

from collections import defaultdict
import re
from typing import Sequence

from pydantic import BaseModel, ConfigDict, Field

from meeting_to_scope.knowledge_client import KnowledgeVerificationOutcome
from meeting_to_scope.llm_client import ClaudeClient
from meeting_to_scope.models import (
    ArtifactType,
    ImplementationMode,
    KnowledgeCheck,
    KnowledgeCheckStatus,
    OpenDecision,
    Phase,
    RequirementItem,
    RequirementPriority,
    RequirementStatus,
    RequirementType,
    ScopeChange,
)
from meeting_to_scope.task_planner import PlannedDeveloperTask, TaskBreakdownPlan


class DocumentValidationError(Exception):
    """Raised when a generated or edited deliverable violates Task 3 safety rules."""

    def __init__(self, message: str, *, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or [message]


class DocumentBundleInput(BaseModel):
    """Verified inputs required to assemble Stage 5 client and engineering deliverables."""

    model_config = ConfigDict(extra="forbid")

    project_name: str = Field(default="Membership Directory Website", min_length=1)
    client_name: str = Field(default="Business Association (~500 Members)", min_length=1)
    requirements: list[RequirementItem] = Field(default_factory=list)
    open_decisions: list[OpenDecision] = Field(default_factory=list)
    scope_changes: list[ScopeChange] = Field(default_factory=list)
    kb_outcomes: list[KnowledgeVerificationOutcome] = Field(default_factory=list)
    kb_checks: list[KnowledgeCheck] = Field(default_factory=list)
    task_plan: TaskBreakdownPlan


class GeneratedDeliverable(BaseModel):
    """Generated deliverable package with traceability metadata for validation and workflow gating."""

    model_config = ConfigDict(extra="forbid")

    artifact_type: ArtifactType
    title: str = Field(min_length=1)
    markdown: str = Field(min_length=1)
    expected_open_ids: list[str] = Field(default_factory=list)
    expected_open_topics: list[str] = Field(default_factory=list)
    phase_1_req_ids: list[str] = Field(default_factory=list)
    phase_2_req_ids: list[str] = Field(default_factory=list)


class ValidationReport(BaseModel):
    """Result of deterministic document guardrail checks."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    artifact_type: ArtifactType
    open_decisions_checked: int = Field(ge=0)
    missing_open_items: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


# Internal engineering identifiers/tokens that MUST NOT leak into CLIENT_PROPOSAL prose.
_INTERNAL_PROPOSAL_LEAK_RE = re.compile(
    r"(\bUNVERIFIED_SPIKE\b|\bNATIVE_CONFIGURATION\b|\bCUSTOM_EXTENSION\b|"
    r"\bBLOCKED_BY_OPEN_DECISION\b|\bNEEDS_KB_VERIFICATION\b|"
    r"\bT3-P[12]-[A-Z0-9]+-\d+\b|formula=base\(|\bbest_distance\b|\bretrieved_chunks\b|"
    r"\bKnowledgeCheckStatus\b|\bTraceback \(most recent|\bKB-[A-Z0-9-]{4,}\b)",
    re.IGNORECASE,
)

# Prevent invented annual/project price quotes (e.g., "$2,500", "Rs. 5000", "₹1500").
_INVENTED_CURRENCY_RE = re.compile(
    r"(\$\s?\d[\d,]*(?:\.\d+)?|₹\s?\d[\d,]*(?:\.\d+)?|\bRs\.?\s?\d[\d,]*(?:\.\d+)?|"
    r"\bUSD\s?\d[\d,]*|\bINR\s?\d[\d,]*)",
    re.IGNORECASE,
)

_PRIORITY_ORDER: dict[RequirementPriority, int] = {
    RequirementPriority.P0: 0,
    RequirementPriority.P1: 1,
    RequirementPriority.P2: 2,
    RequirementPriority.TBD: 3,
}


class _ProposalNarrativePolish(BaseModel):
    executive_summary: str = Field(min_length=20)
    problem_and_solution_overview: str = Field(min_length=20)


def _dedupe(items: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(s.strip() for s in items if s and s.strip()))


def _collect_open_expectation(
    bundle: DocumentBundleInput,
) -> tuple[list[str], list[str]]:
    open_ids: list[str] = []
    open_topics: list[str] = []
    for dec in bundle.open_decisions:
        open_ids.append(dec.open_id)
        open_topics.append(dec.topic)
    for req in bundle.requirements:
        if req.status == RequirementStatus.OPEN:
            open_ids.append(req.req_id)
            open_topics.append(req.title)
    for req in bundle.task_plan.unconverted_open_requirements:
        open_ids.append(req.req_id)
        open_topics.append(req.title)
    return _dedupe(open_ids), _dedupe(open_topics)


def _kb_summary_rows(bundle: DocumentBundleInput) -> list[tuple[str, str, str, str]]:
    """Return (check_id, question, status_label, evidence_summary) safely."""
    rows: list[tuple[str, str, str, str]] = []
    seen: set[str] = set()

    for outcome in bundle.kb_outcomes:
        chk = outcome.check
        seen.add(chk.check_id)
        if chk.status == KnowledgeCheckStatus.VERIFIED and not chk.abstained and chk.citations:
            urls = ", ".join(c.source_url for c in chk.citations[:2])
            label = f"VERIFIED ({outcome.support_level})"
            evidence = f"{chk.answer or outcome.explanation} (Citations: {urls})"
        else:
            label = f"{chk.status.value} -> UNVERIFIED_SPIKE"
            evidence = (
                f"{chk.abstention_reason or outcome.explanation} "
                "(Cannot claim feature supported or unsupported without cited KB evidence.)"
            )
        rows.append((chk.check_id, chk.question, label, evidence))

    for chk in bundle.kb_checks:
        if chk.check_id in seen:
            continue
        if chk.status == KnowledgeCheckStatus.VERIFIED and not chk.abstained and chk.citations:
            urls = ", ".join(c.source_url for c in chk.citations[:2])
            label = "VERIFIED"
            evidence = f"{chk.answer or 'Verified.'} (Citations: {urls})"
        else:
            label = f"{chk.status.value} -> UNVERIFIED_SPIKE"
            evidence = (
                f"{chk.abstention_reason or 'Insufficient or uncited KB response.'} "
                "(Requires verification spike.)"
            )
        rows.append((chk.check_id, chk.question, label, evidence))

    return rows


def _human_module_notes(tasks: Sequence[PlannedDeveloperTask]) -> list[tuple[str, str]]:
    """Map technical Phase 1 task modules into client-friendly capability descriptions."""
    by_mod: dict[str, list[PlannedDeveloperTask]] = defaultdict(list)
    for t in tasks:
        by_mod[t.task.module].append(t)

    lines: list[tuple[str, str]] = []
    for mod, items in by_mod.items():
        req_refs = _dedupe([rid for p in items for rid in p.task.linked_req_ids])
        open_refs = _dedupe([oid for p in items for oid in p.task.linked_open_ids])
        status_note = (
            f"Pending client decision(s): {', '.join(open_refs)}"
            if open_refs
            else "Confirmed Phase 1 capability"
        )
        lines.append((mod, f"Covers {len(req_refs)} confirmed requirement(s) ({', '.join(req_refs)}). {status_note}."))
    return lines


def _render_open_section_lines(bundle: DocumentBundleInput) -> list[str]:
    lines: list[str] = []
    if not bundle.open_decisions and not bundle.task_plan.unconverted_open_requirements and not any(
        r.status == RequirementStatus.OPEN for r in bundle.requirements
    ):
        lines.append("- None identified in the current input snapshot.")
        return lines

    lines.append("| ID | Topic / Unresolved Decision | Current Client Status | Needed Before Build / Sign-Off | Source Refs |")
    lines.append("| :--- | :--- | :--- | :--- | :--- |")
    seen_ids: set[str] = set()
    for dec in bundle.open_decisions:
        seen_ids.add(dec.open_id)
        refs = ", ".join(dec.meeting_refs)
        lines.append(
            f"| {dec.open_id} | **{dec.topic}**: {dec.question} | `{dec.status.value}` — {dec.current_status_note} | "
            f"{', '.join(dec.blocking_modules) or 'General'} | {refs} |"
        )
    all_open_reqs = [
        r
        for r in (*bundle.requirements, *bundle.task_plan.unconverted_open_requirements)
        if r.status == RequirementStatus.OPEN
    ]
    for req in all_open_reqs:
        if req.req_id in seen_ids:
            continue
        seen_ids.add(req.req_id)
        refs = ", ".join(req.meeting_refs)
        note = req.uncertainty_note or req.evidence
        lines.append(
            f"| {req.req_id} | **{req.title}**: {req.description} | `OPEN` — {note} | {req.category} | {refs} |"
        )
    return lines


def compose_scope_of_work(
    bundle: DocumentBundleInput,
    *,
    llm_client: ClaudeClient | None = None,
) -> GeneratedDeliverable:
    """Assemble the Scope of Work (SOW) deterministically from verified Stage 1-4 records."""
    _ = llm_client  # Reserved; deterministic SOW prevents accidental invention of scope/prices.
    confirmed_p1 = [
        r
        for r in bundle.requirements
        if r.status == RequirementStatus.CONFIRMED and r.phase == Phase.PHASE_1
    ]
    confirmed_p2 = [
        r
        for r in bundle.requirements
        if r.status == RequirementStatus.CONFIRMED and r.phase == Phase.PHASE_2
    ]
    excluded = [
        r
        for r in (*bundle.requirements, *bundle.task_plan.excluded_requirements)
        if r.status == RequirementStatus.EXCLUDED
    ]
    dedup_excluded: list[RequirementItem] = []
    seen_excl: set[str] = set()
    for item in excluded:
        if item.req_id not in seen_excl:
            seen_excl.add(item.req_id)
            dedup_excluded.append(item)

    p1_fr = sorted(
        [r for r in confirmed_p1 if r.req_type == RequirementType.FUNCTIONAL],
        key=lambda r: (_PRIORITY_ORDER[r.priority], r.req_id),
    )
    p1_nfr = sorted(
        [r for r in confirmed_p1 if r.req_type == RequirementType.NON_FUNCTIONAL],
        key=lambda r: (_PRIORITY_ORDER[r.priority], r.req_id),
    )

    lines: list[str] = [
        f"# Scope of Work (SOW) — {bundle.project_name}",
        "",
        f"**Client:** {bundle.client_name}  ",
        "**Status:** DRAFT — REQUIRES HUMAN APPROVAL BEFORE CLIENT RELEASE  ",
        "",
        "## 1. Project Overview and Objectives",
        (
            f"Design and launch the online **{bundle.project_name}** for **{bundle.client_name}** to replace "
            "manual Excel-spreadsheet lookups with a searchable public business directory, member self-service "
            "accounts, dual-tier plans (Basic and Premium), online and office payment recording, and role-based administration."
        ),
        "",
        "## 2. Confirmed Phase 1 Scope",
    ]
    if bundle.task_plan.phase_1_tasks:
        lines.append("| Module | Task ID | Linked Requirements | Implementation Mode | Status |")
        lines.append("| :--- | :--- | :--- | :--- | :--- |")
        for planned in bundle.task_plan.phase_1_tasks:
            reqs_str = ", ".join(planned.task.linked_req_ids)
            lines.append(
                f"| {planned.task.module} | {planned.task.task_id} | {reqs_str} | "
                f"{planned.task.implementation_mode.value} | {planned.status.value} |"
            )
    else:
        lines.append("- No confirmed Phase 1 deliverables recorded yet.")

    lines.extend(["", "## 3. Phase 2 Exclusions and Future Enhancements"])
    if confirmed_p2:
        lines.append(
            "The following **Phase 2 (`PHASE_2`)** items are confirmed as **excluded from Phase 1 launch** "
            "and scoped strictly as future / optional follow-on deliverables:"
        )
        for req in sorted(confirmed_p2, key=lambda r: r.req_id):
            lines.append(
                f"- **{req.req_id} — {req.title}** (`PHASE_2`, `{req.priority.value}`): "
                f"{req.description} *(Refs: {', '.join(req.meeting_refs)})*"
            )
    else:
        lines.append("- No Phase 2 items specified in current input.")

    lines.extend(["", "## 4. Functional and Non-Functional Requirements", "### 4.1 Phase 1 Functional Requirements"])
    if p1_fr:
        for req in p1_fr:
            lines.append(
                f"- **{req.req_id} [{req.priority.value} | {req.category}] {req.title}:** "
                f"{req.description} *(Refs: {', '.join(req.meeting_refs)})*"
            )
    else:
        lines.append("- None listed.")

    lines.extend(["", "### 4.2 Phase 1 Non-Functional Requirements, Constraints & Risks"])
    if p1_nfr:
        for req in p1_nfr:
            lines.append(
                f"- **{req.req_id} [{req.priority.value} | {req.category}] {req.title}:** "
                f"{req.description} *(Refs: {', '.join(req.meeting_refs)})*"
            )
    else:
        lines.append("- None explicitly recorded.")

    lines.extend(["", "## 5. Deliverables & Traceability Summary"])
    p1_hours = bundle.task_plan.phase_1_hours
    p2_hours = bundle.task_plan.phase_2_hours
    lines.append(
        f"- **Phase 1 Preliminary Engineering Effort Range:** `{p1_hours.hours_min:.1f}–{p1_hours.hours_max:.1f}` hours "
        f"across `{p1_hours.task_count}` workstream task(s) (*preliminary estimate only; not a fixed commercial quote*)."
    )
    lines.append(
        f"- **Phase 2 Optional Add-On Effort Range (Separate):** `{p2_hours.hours_min:.1f}–{p2_hours.hours_max:.1f}` hours "
        f"across `{p2_hours.task_count}` Phase 2 task(s)."
    )
    if bundle.scope_changes:
        lines.append("")
        lines.append("### Approved Scope-Change Audit Summary")
        for sc in bundle.scope_changes:
            lines.append(
                f"- **{sc.change_id} (`M{sc.from_meeting}->M{sc.to_meeting}` | {sc.change_type.value} | {sc.phase.value} | {sc.status.value}):** "
                f"{sc.topic} — {sc.agreed_direction} *(Refs: {', '.join(sc.meeting_refs)})*"
            )

    lines.extend(["", "## 6. Assumptions, External Dependencies & Knowledge Brain Verification"])
    kb_rows = _kb_summary_rows(bundle)
    if kb_rows:
        lines.append("| Check ID | Verification Question | KB Status | Grounded Summary & Citations |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for cid, q, lbl, ev in kb_rows:
            lines.append(f"| {cid} | {q} | {lbl} | {ev} |")
    else:
        lines.append(
            "- Knowledge Brain checks have not yet been executed for this bundle; affected build tasks remain flagged `UNVERIFIED_SPIKE`."
        )

    lines.extend(
        [
            "",
            "## 7. Client Responsibilities",
            "- Executive committee votes on final annual pricing (`Basic`/`Premium`) and tier limits (`photo`/`category` caps).",
            "- Treasurer confirmation of the selected online payment gateway provider and settlement rules.",
            "- Accountant confirmation of GST / tax receipt details and official refund/cancellation wording.",
            "- Provision of association logo, official brand colours, nearby-neighbourhood mapping list, and cleaned ~500-member Excel import sheet.",
            "",
            "## 8. Open Decisions and Explicit Exclusions",
            "### 8.1 Explicitly Excluded Items",
        ]
    )
    if dedup_excluded:
        for req in dedup_excluded:
            lines.append(
                f"- **{req.req_id} ({req.title}):** EXCLUDED — {req.description} *(Refs: {', '.join(req.meeting_refs)})*"
            )
    else:
        lines.append("- Separate 'Verified Member' badge, GPS distance tracking, visitor accounts, and visitor enquiry forms remain excluded where confirmed.")

    lines.extend(["", "### 8.2 Unresolved OPEN Decisions (Must Not Be Assumed)"])
    lines.extend(_render_open_section_lines(bundle))

    open_ids, open_topics = _collect_open_expectation(bundle)
    return GeneratedDeliverable(
        artifact_type=ArtifactType.SCOPE_OF_WORK,
        title=f"Scope of Work — {bundle.project_name}",
        markdown="\n".join(lines),
        expected_open_ids=open_ids,
        expected_open_topics=open_topics,
        phase_1_req_ids=[r.req_id for r in confirmed_p1],
        phase_2_req_ids=[r.req_id for r in confirmed_p2],
    )


def _format_task_block(planned: PlannedDeveloperTask) -> list[str]:
    t = planned.task
    deps = ", ".join(t.dependencies) if t.dependencies else "None"
    reqs = ", ".join(t.linked_req_ids)
    refs = ", ".join(planned.source_meeting_refs)
    open_str = ", ".join(t.linked_open_ids) if t.linked_open_ids else "None"
    block = [
        f"### {t.task_id}: {t.title}",
        f"- **Module:** {t.module}",
        f"- **Phase:** `{t.phase.value}` | **Status:** `{planned.status.value}` | **Priority:** `{planned.priority.value}` | **Mode:** `{t.implementation_mode.value}`",
        f"- **Related Requirements:** {reqs}",
        f"- **Source Meeting Refs:** {refs}",
        f"- **Dependencies:** {deps}",
        f"- **Linked OPEN Blockers:** {open_str}",
        f"- **Estimated Hours (Preliminary Range):** `{t.estimated_hours_min:.1f}–{t.estimated_hours_max:.1f}h` (`estimate_is_preliminary={t.estimate_is_preliminary}`)",
        f"- **Estimation Basis:** {planned.estimation_basis}",
        f"- **Description:** {t.description}",
        "- **Acceptance Criteria:**",
    ]
    for crit in planned.acceptance_criteria:
        block.append(f"  - {crit}")
    if planned.open_decision_notes:
        block.append("- **Unresolved Blocker Details:**")
        for note in planned.open_decision_notes:
            block.append(f"  - {note}")
    block.append("")
    return block


def compose_developer_task_list(bundle: DocumentBundleInput) -> GeneratedDeliverable:
    """Assemble the engineering Developer Task List deliverable with strict phase isolation."""
    plan = bundle.task_plan
    p1h = plan.phase_1_hours
    p2h = plan.phase_2_hours

    lines: list[str] = [
        f"# Developer Task List — {bundle.project_name}",
        "",
        f"**Client:** {bundle.client_name}  ",
        "**Status:** DRAFT — REQUIRES HUMAN APPROVAL BEFORE RELEASE  ",
        f"**Estimate Notice:** {p1h.disclaimer}",
        "",
        "## 1. Phase-Separated Preliminary Hour Rollup",
        "| Phase | Tasks | Blocked by OPEN | Unverified Spikes | Preliminary Hours (Min–Max) |",
        "| :--- | ---: | ---: | ---: | ---: |",
        f"| `PHASE_1` | {p1h.task_count} | {p1h.blocked_task_count} | {p1h.unverified_spike_count} | {p1h.hours_min:.1f}–{p1h.hours_max:.1f}h |",
        f"| `PHASE_2` (Separate Add-On) | {p2h.task_count} | {p2h.blocked_task_count} | {p2h.unverified_spike_count} | {p2h.hours_min:.1f}–{p2h.hours_max:.1f}h |",
        "",
        "## 2. Phase 1 Engineering Tasks",
    ]
    if plan.phase_1_tasks:
        for planned in plan.phase_1_tasks:
            lines.extend(_format_task_block(planned))
    else:
        lines.append("- No confirmed Phase 1 tasks.\n")

    lines.extend(["## 3. Phase 2 Tasks (Strictly Separate Post-Launch Scope)"])
    if plan.phase_2_tasks:
        for planned in plan.phase_2_tasks:
            lines.extend(_format_task_block(planned))
    else:
        lines.append("- No Phase 2 tasks.\n")

    lines.extend(["## 4. Unresolved OPEN Decisions & Preserved Scope-Change History"])
    lines.extend(_render_open_section_lines(bundle))
    if plan.scope_change_history:
        lines.extend(["", "### Scope Change Traceability"])
        for sc in plan.scope_change_history:
            lines.append(
                f"- **{sc.change_id}** (`M{sc.from_meeting}->M{sc.to_meeting}`, {sc.change_type.value}, `{sc.status.value}`): {sc.topic}"
            )

    open_ids, open_topics = _collect_open_expectation(bundle)
    return GeneratedDeliverable(
        artifact_type=ArtifactType.DEVELOPER_TASKS,
        title=f"Developer Task List — {bundle.project_name}",
        markdown="\n".join(lines),
        expected_open_ids=open_ids,
        expected_open_topics=open_topics,
        phase_1_req_ids=[rid for t in plan.phase_1_tasks for rid in t.task.linked_req_ids],
        phase_2_req_ids=[rid for t in plan.phase_2_tasks for rid in t.task.linked_req_ids],
    )


def compose_client_proposal(
    bundle: DocumentBundleInput,
    *,
    llm_client: ClaudeClient | None = None,
) -> GeneratedDeliverable:
    """Assemble the non-technical Client-Ready Proposal with zero internal jargon or invented pricing."""
    plan = bundle.task_plan
    p1h = plan.phase_1_hours
    p2h = plan.phase_2_hours

    exec_summary = (
        f"This proposal outlines the **Phase 1 {bundle.project_name}** for **{bundle.client_name}** (~500 member businesses) "
        "within the targeted 2–3 month delivery window, alongside a separate, optional **Phase 2 WhatsApp Renewal Alerts** add-on. "
        "All confirmed scope decisions from Meetings 1–3 are locked in for delivery, while unresolved commercial and policy items remain "
        "transparently marked `[OPEN]` awaiting committee confirmation."
    )
    problem_overview = (
        "Currently, member records live in office spreadsheets and customers must phone the association office to find local businesses, "
        "causing repetitive manual lookups, outdated member details, and missed after-hours enquiries. Our proposed platform provides a "
        "mobile-friendly public search directory, member self-service logins, admin moderation for sensitive profile changes, a 15-day "
        "visible expiry grace period, online payments plus restricted Owner/Treasurer office payment entry, and automated email receipts."
    )

    if llm_client is not None:
        polished = llm_client.create_structured_message(
            system_prompt=(
                "Write concise, plain-English client proposal prose. "
                "NEVER invent prices, currency numbers, tier limits, gateway names, or mention internal task/KB codes. "
                'Return valid JSON matching {"executive_summary": "...", "problem_and_solution_overview": "..."}.'
            ),
            user_prompt=(
                f"Project: {bundle.project_name}\nClient: {bundle.client_name}\n"
                f"Phase 1 workstreams: {', '.join(m for m, _ in _human_module_notes(plan.phase_1_tasks))}\n"
                f"Phase 2 optional items: {', '.join(r.title for r in bundle.requirements if r.phase == Phase.PHASE_2)}"
            ),
            response_model=_ProposalNarrativePolish,
        )
        exec_summary = polished.executive_summary.strip()
        problem_overview = polished.problem_and_solution_overview.strip()

    lines: list[str] = [
        f"# Project Proposal — {bundle.project_name}",
        "",
        f"**Prepared For:** {bundle.client_name}  ",
        "**Document Status:** DRAFT — REQUIRES HUMAN CONSULTANT APPROVAL BEFORE CLIENT RELEASE  ",
        "",
        "## 1. Executive Summary",
        exec_summary,
        "",
        "## 2. Client Problem and Proposed Solution",
        problem_overview,
        "",
        "## 3. Project Scope (Phase 1 Core vs. Optional Phase 2)",
        "### 3.1 Phase 1 Launch Scope",
    ]
    for mod, summary in _human_module_notes(plan.phase_1_tasks):
        lines.append(f"- **{mod}:** {summary}")

    confirmed_p2 = [
        r
        for r in bundle.requirements
        if r.status == RequirementStatus.CONFIRMED and r.phase == Phase.PHASE_2
    ]
    lines.extend(["", "### 3.2 Optional Phase 2 Line Item (Deferred Post-Launch)"])
    if confirmed_p2:
        for req in confirmed_p2:
            lines.append(
                f"- **{req.req_id} — {req.title}:** {req.description} *(Refs: {', '.join(req.meeting_refs)})*"
            )
    else:
        lines.append("- WhatsApp renewal notifications and post-launch enhancements quoted separately from Phase 1.")

    lines.extend(
        [
            "",
            "## 4. Implementation Approach",
            "1. **Platform Configuration & Search Setup:** Configure the public directory, area/neighbourhood filters, nearby-area suggestions, and Premium spotlight.",
            "2. **Workflow & Access Control Extensions:** Implement two-tier staff vs. Owner/Treasurer permissions, critical profile-edit review, and the 15-day visible grace period with automatic hiding on Day 16.",
            "3. **Data Import & Pre-Launch Validation:** Import the cleaned ~500-member spreadsheet, test payment receipts end-to-end once the treasurer finalizes gateway selection, and invite members to claim profiles.",
            "",
            "## 5. Timeline",
            "- **Target Delivery Window:** **2 to 3 months** for Phase 1 launch (confirmed in Meeting 3), subject to timely executive committee confirmation of pending decisions and receipt of the cleaned Excel spreadsheet.",
            "- **Phase 2 Scheduling:** Optional Phase 2 WhatsApp integration is scheduled independently after Phase 1 launch.",
            "",
            "## 6. Cost, Budget and Preliminary Effort Disclosure",
            f"- **Phase 1 Preliminary Engineering Effort Range:** `{p1h.hours_min:.1f}–{p1h.hours_max:.1f}` estimated hours *(preliminary range only)*.",
            f"- **Optional Phase 2 (WhatsApp & Deferred Add-Ons) Effort Range:** `{p2h.hours_min:.1f}–{p2h.hours_max:.1f}` estimated hours *(preliminary range only, priced separately)*.",
            "- **Commercial Non-Quote Disclosure:** Preliminary engineering hour ranges are **NOT a final commercial quote or fixed price**. Final project pricing requires an approved billing rate, completion of pending verification items, and formal executive committee budget sign-off (`[PENDING COMMITTEE VOTE / BUDGET SIGN-OFF]`).",
            "",
            "## 7. Payment Assumptions and Pending Commercial Decisions",
            "The following unresolved client decisions remain **OPEN** and are preserved without assumption:",
        ]
    )
    lines.extend(_render_open_section_lines(bundle))

    lines.extend(
        [
            "",
            "## 8. Risks and External Dependencies",
            "- **Spreadsheet Readiness:** Delayed cleanup of duplicate or missing-email member rows impacts migration timing.",
            "- **Gateway & Policy Lead Time:** Payment gateway verification, merchant KYC, GST/tax invoice formatting, and refund rules must be finalized ahead of checkout testing.",
            "- **Brand & Area Inputs:** Association logo, brand colours, and approved adjacent-neighbourhood list must be provided by the association office.",
            "",
            "## 9. Approval and Committee Sign-Off",
            "| Role | Name | Decision | Date |",
            "| :--- | :--- | :--- | :--- |",
            "| Association Owner | ____________________ | `[ ] Approved`  `[ ] Changes Requested` | ____________ |",
            "| Treasurer | ____________________ | `[ ] Approved`  `[ ] Changes Requested` | ____________ |",
            "| Secretary | ____________________ | `[ ] Approved`  `[ ] Changes Requested` | ____________ |",
        ]
    )

    open_ids, open_topics = _collect_open_expectation(bundle)
    return GeneratedDeliverable(
        artifact_type=ArtifactType.CLIENT_PROPOSAL,
        title=f"Client Proposal — {bundle.project_name}",
        markdown="\n".join(lines),
        expected_open_ids=open_ids,
        expected_open_topics=open_topics,
        phase_1_req_ids=[rid for t in plan.phase_1_tasks for rid in t.task.linked_req_ids],
        phase_2_req_ids=[rid for t in plan.phase_2_tasks for rid in t.task.linked_req_ids],
    )


def compose_all_deliverables(
    bundle: DocumentBundleInput,
    *,
    llm_client: ClaudeClient | None = None,
) -> dict[ArtifactType, GeneratedDeliverable]:
    """Generate SOW, Developer Task List, and Client Proposal bundles together."""
    return {
        ArtifactType.SCOPE_OF_WORK: compose_scope_of_work(bundle, llm_client=llm_client),
        ArtifactType.DEVELOPER_TASKS: compose_developer_task_list(bundle),
        ArtifactType.CLIENT_PROPOSAL: compose_client_proposal(bundle, llm_client=llm_client),
    }


def _check_phase_leak_in_section(markdown: str, header_prefix: str, phase_2_ids: Sequence[str]) -> list[str]:
    if not phase_2_ids:
        return []
    header_level = len(header_prefix) - len(header_prefix.lstrip("#"))
    lines = markdown.splitlines()
    in_section = False
    section_text: list[str] = []
    for line in lines:
        if line.startswith(header_prefix):
            in_section = True
            continue
        heading_match = re.match(r"^(#{1,6})\s+", line)
        if in_section and heading_match and len(heading_match.group(1)) <= header_level:
            break
        if in_section:
            section_text.append(line)

    body = "\n".join(section_text)
    leaks = []
    for p2_id in phase_2_ids:
        if re.search(rf"\b{re.escape(p2_id)}\b", body):
            leaks.append(f"Phase 2 ID '{p2_id}' leaked inside Phase 1 section '{header_prefix}'.")
    return leaks


def validate_generated_document(
    markdown: str,
    *,
    artifact_type: ArtifactType,
    bundle: DocumentBundleInput,
) -> ValidationReport:
    """Strictly validate OPEN coverage, phase separation, client/internal boundary, and non-quote rules."""
    errors: list[str] = []
    missing_open: list[str] = []
    lower_md = markdown.lower()

    # Safeguard 2: Every unresolved OPEN decision and OPEN requirement must appear visibly.
    seen_checked: set[str] = set()
    for dec in bundle.open_decisions:
        seen_checked.add(dec.open_id)
        if dec.open_id.lower() not in lower_md or dec.topic.lower() not in lower_md:
            missing_open.append(f"{dec.open_id} ({dec.topic})")

    for req in (*bundle.requirements, *bundle.task_plan.unconverted_open_requirements):
        if req.status != RequirementStatus.OPEN or req.req_id in seen_checked:
            continue
        seen_checked.add(req.req_id)
        if req.req_id.lower() not in lower_md and req.title.lower() not in lower_md:
            missing_open.append(f"{req.req_id} ({req.title})")

    if missing_open:
        errors.append(
            "Missing unresolved OPEN decision(s) in document: " + "; ".join(missing_open)
        )

    # Check Phase 1 vs Phase 2 separation in Phase 1 sections
    phase_2_ids = _dedupe(
        [
            *(r.req_id for r in bundle.requirements if r.phase == Phase.PHASE_2),
            *(t.task.task_id for t in bundle.task_plan.phase_2_tasks),
            *(rid for t in bundle.task_plan.phase_2_tasks for rid in t.task.linked_req_ids),
        ]
    )
    if artifact_type == ArtifactType.SCOPE_OF_WORK:
        errors.extend(_check_phase_leak_in_section(markdown, "## 2. Confirmed Phase 1 Scope", phase_2_ids))
    elif artifact_type == ArtifactType.DEVELOPER_TASKS:
        errors.extend(_check_phase_leak_in_section(markdown, "## 2. Phase 1 Engineering Tasks", phase_2_ids))
    elif artifact_type == ArtifactType.CLIENT_PROPOSAL:
        errors.extend(_check_phase_leak_in_section(markdown, "### 3.1 Phase 1 Launch Scope", phase_2_ids))

    # Preliminary hour disclosure & anti-invented-pricing check
    if artifact_type in (ArtifactType.DEVELOPER_TASKS, ArtifactType.CLIENT_PROPOSAL):
        if "preliminary" not in lower_md:
            errors.append("Preliminary effort disclosure is missing.")
        currency_hits = _INVENTED_CURRENCY_RE.findall(markdown)
        if currency_hits:
            errors.append(
                f"Document contains unapproved currency/price figures ({currency_hits[:3]}); "
                "must not convert preliminary hours into a price or invent fees."
            )

    # Safeguard 3: Client Proposal must NOT expose internal technical jargon/codes
    if artifact_type == ArtifactType.CLIENT_PROPOSAL:
        leak_hits = _INTERNAL_PROPOSAL_LEAK_RE.findall(markdown)
        if leak_hits:
            errors.append(
                f"Client Proposal exposed internal technical identifier(s)/details: {_dedupe(leak_hits)}"
            )

    # KB honesty check: abstained/unavailable/no-citation items must not be claimed supported
    if artifact_type == ArtifactType.SCOPE_OF_WORK:
        for outcome in bundle.kb_outcomes:
            chk = outcome.check
            if chk.status != KnowledgeCheckStatus.VERIFIED or chk.abstained or not chk.citations:
                if f"{chk.check_id}" in markdown and "VERIFIED (" in markdown and f"| {chk.check_id} | VERIFIED" in markdown:
                    errors.append(f"Unverified/abstained KB check '{chk.check_id}' falsely marked VERIFIED.")

    report = ValidationReport(
        passed=len(errors) == 0,
        artifact_type=artifact_type,
        open_decisions_checked=len(seen_checked),
        missing_open_items=missing_open,
        errors=errors,
    )
    if not report.passed:
        raise DocumentValidationError("; ".join(errors), errors=errors)
    return report
