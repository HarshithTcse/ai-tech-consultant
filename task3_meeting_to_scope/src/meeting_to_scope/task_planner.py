"""Deterministic developer task breakdown, dependency validation, and preliminary hour estimation."""

from __future__ import annotations

from collections import defaultdict
from enum import Enum
import re
from typing import Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field, model_validator

from meeting_to_scope.knowledge_client import KnowledgeVerificationOutcome
from meeting_to_scope.llm_client import ClaudeClient
from meeting_to_scope.models import (
    DeveloperTask,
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
from meeting_to_scope.storage import Task3Storage


class TaskPlanningError(Exception):
    """Raised when task dependencies or phase boundaries fail validation."""


class TaskPlanningStatus(str, Enum):
    """Execution readiness status for a planned developer task."""

    READY = "READY"
    BLOCKED_BY_OPEN_DECISION = "BLOCKED_BY_OPEN_DECISION"
    NEEDS_KB_VERIFICATION = "NEEDS_KB_VERIFICATION"
    DEFERRED_PHASE_2 = "DEFERRED_PHASE_2"


class PlannedDeveloperTask(BaseModel):
    """Stage 4 enriched task view wrapping Stage 1 DeveloperTask without altering Stage 1 schemas."""

    model_config = ConfigDict(extra="forbid")

    task: DeveloperTask
    source_meeting_refs: list[str] = Field(..., min_length=1)
    priority: RequirementPriority
    acceptance_criteria: list[str] = Field(..., min_length=1)
    status: TaskPlanningStatus
    scope_change_ids: list[str] = Field(default_factory=list)
    open_decision_notes: list[str] = Field(default_factory=list)
    estimation_assumptions: list[str] = Field(..., min_length=1)
    estimation_basis: str = Field(..., min_length=1)

    @model_validator(mode="after")
    def _enforce_safeguards(self) -> PlannedDeveloperTask:
        if not self.task.estimate_is_preliminary:
            raise ValueError("All Stage 4 task estimates must keep estimate_is_preliminary=True.")
        if self.task.linked_open_ids and self.task.phase == Phase.PHASE_1:
            if self.status != TaskPlanningStatus.BLOCKED_BY_OPEN_DECISION:
                raise ValueError(
                    "Phase 1 tasks with linked OPEN decisions must stay BLOCKED_BY_OPEN_DECISION."
                )
        if self.task.phase == Phase.PHASE_2 and self.status != TaskPlanningStatus.DEFERRED_PHASE_2:
            raise ValueError("Phase 2 tasks must remain DEFERRED_PHASE_2.")
        return self


class ModuleHourSummary(BaseModel):
    """Preliminary effort rollup grouped by Phase and Module."""

    model_config = ConfigDict(extra="forbid")

    phase: Phase
    module: str
    task_count: int = Field(ge=0)
    blocked_task_count: int = Field(ge=0)
    unverified_spike_count: int = Field(ge=0)
    hours_min: float = Field(ge=0.0)
    hours_max: float = Field(ge=0.0)


class PhaseHourTotals(BaseModel):
    """Strictly phase-isolated preliminary hour totals."""

    model_config = ConfigDict(extra="forbid")

    phase: Phase
    task_count: int = Field(ge=0)
    blocked_task_count: int = Field(ge=0)
    unverified_spike_count: int = Field(ge=0)
    hours_min: float = Field(ge=0.0)
    hours_max: float = Field(ge=0.0)
    hours_by_mode: dict[str, tuple[float, float]] = Field(default_factory=dict)
    estimate_is_preliminary: Literal[True] = True
    disclaimer: str = (
        "Preliminary engineering effort range only; not a final commercial quote "
        "until OPEN decisions and KB verification spikes are resolved."
    )


class TaskBreakdownPlan(BaseModel):
    """Complete verified task plan preserving Phase separation, OPEN decisions, and change history."""

    model_config = ConfigDict(extra="forbid")

    tasks: list[PlannedDeveloperTask] = Field(default_factory=list)
    phase_1_tasks: list[PlannedDeveloperTask] = Field(default_factory=list)
    phase_2_tasks: list[PlannedDeveloperTask] = Field(default_factory=list)
    module_summaries: list[ModuleHourSummary] = Field(default_factory=list)
    phase_1_hours: PhaseHourTotals
    phase_2_hours: PhaseHourTotals
    preserved_open_decisions: list[OpenDecision] = Field(default_factory=list)
    unconverted_open_requirements: list[RequirementItem] = Field(default_factory=list)
    excluded_requirements: list[RequirementItem] = Field(default_factory=list)
    scope_change_history: list[ScopeChange] = Field(default_factory=list)
    dependency_validation_passed: bool = True


class TaskPersistenceSummary(BaseModel):
    """Counts of newly inserted vs skipped duplicate DeveloperTask rows."""

    saved: int = Field(ge=0)
    skipped: int = Field(ge=0)


class _SemanticTaskCopy(BaseModel):
    task_id: str
    title: str
    description: str
    acceptance_criteria: list[str] = Field(..., min_length=1)


class _SemanticRefinementResponse(BaseModel):
    tasks: list[_SemanticTaskCopy] = Field(default_factory=list)


_MODULE_CODE_MAP: dict[str, str] = {
    "Platform & Non-Functional": "PLAT",
    "Admin RBAC & Audit Logging": "RBAC",
    "Registration & Split Profile Moderation": "MOD",
    "Public Directory & Search": "DIR",
    "Homepage & Plan Visibility": "HOME",
    "Membership Lifecycle & Grace Period": "LIFE",
    "Notifications & Reminders": "NOTIF",
    "Payments & Unified Receipts": "PAY",
    "Migration & Member Invites": "MIG",
    "Phase 2 Notifications & Add-Ons": "P2ADD",
}

_MODULE_ORDER: list[str] = [
    "Platform & Non-Functional",
    "Admin RBAC & Audit Logging",
    "Registration & Split Profile Moderation",
    "Public Directory & Search",
    "Homepage & Plan Visibility",
    "Membership Lifecycle & Grace Period",
    "Notifications & Reminders",
    "Payments & Unified Receipts",
    "Migration & Member Invites",
    "Phase 2 Notifications & Add-Ons",
]

# Architectural dependency graph: module -> prerequisite modules within/across phases.
_MODULE_PREREQUISITES: dict[str, list[str]] = {
    "Admin RBAC & Audit Logging": ["Platform & Non-Functional"],
    "Registration & Split Profile Moderation": ["Admin RBAC & Audit Logging"],
    "Public Directory & Search": ["Registration & Split Profile Moderation"],
    "Homepage & Plan Visibility": ["Registration & Split Profile Moderation"],
    "Membership Lifecycle & Grace Period": ["Registration & Split Profile Moderation"],
    "Notifications & Reminders": ["Membership Lifecycle & Grace Period"],
    "Payments & Unified Receipts": ["Membership Lifecycle & Grace Period", "Admin RBAC & Audit Logging"],
    "Migration & Member Invites": ["Registration & Split Profile Moderation", "Membership Lifecycle & Grace Period"],
    "Phase 2 Notifications & Add-Ons": ["Notifications & Reminders", "Membership Lifecycle & Grace Period"],
}

# Transparent base hour ranges by ImplementationMode (min, max)
_BASE_HOURS_BY_MODE: dict[ImplementationMode, tuple[float, float]] = {
    ImplementationMode.NATIVE_CONFIGURATION: (4.0, 8.0),
    ImplementationMode.CUSTOM_EXTENSION: (10.0, 18.0),
    ImplementationMode.UNVERIFIED_SPIKE: (8.0, 16.0),
}

_PRIORITY_RANK: dict[RequirementPriority, int] = {
    RequirementPriority.P0: 0,
    RequirementPriority.P1: 1,
    RequirementPriority.P2: 2,
    RequirementPriority.TBD: 3,
}

# Topic keywords mapping unresolved OPEN decisions/requirements to affected implementation modules.
_OPEN_KEYWORDS_BY_MODULE: dict[str, tuple[str, ...]] = {
    "Payments & Unified Receipts": (
        "pricing",
        "price",
        "fee",
        "gateway",
        "payment",
        "tax",
        "gst",
        "invoice",
        "receipt",
        "refund",
        "cancel",
        "downgrade",
        "renewal",
        "budget",
    ),
    "Membership Lifecycle & Grace Period": (
        "limit",
        "photo",
        "category",
        "tier",
        "grace",
        "expiry",
        "downgrade",
        "renewal",
        "reminder",
        "pricing",
    ),
    "Registration & Split Profile Moderation": (
        "sensitive edit",
        "pending",
        "moderation",
        "login",
        "phone",
        "approval",
        "privacy",
    ),
    "Migration & Member Invites": ("excel", "import", "missing email", "migration"),
    "Homepage & Plan Visibility": ("limit", "photo", "category", "pricing", "tier"),
    "Notifications & Reminders": ("reminder", "grace", "notification"),
    "Admin RBAC & Audit Logging": ("retention", "privacy", "permission", "role"),
    "Phase 2 Notifications & Add-Ons": ("whatsapp", "language", "analytics", "gps"),
}


def _dedupe(items: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(s.strip() for s in items if s.strip()))


def _canonical_module(req: RequirementItem) -> str:
    if req.phase == Phase.PHASE_2:
        return "Phase 2 Notifications & Add-Ons"

    text = f"{req.category} {req.title} {req.description}".lower()
    if any(k in text for k in ("payment", "gateway", "receipt", "cash", "cheque", "checkout", "billing")):
        return "Payments & Unified Receipts"
    if any(k in text for k in ("rbac", "treasurer", "owner", "audit log", "access control", "permission", "staff")):
        return "Admin RBAC & Audit Logging"
    if any(k in text for k in ("excel", "csv", "migration", "import", "invite", "500 member")):
        return "Migration & Member Invites"
    if any(k in text for k in ("grace", "expir", "day 16", "plan", "tier", "upgrade", "downgrade")):
        return "Membership Lifecycle & Grace Period"
    if any(k in text for k in ("homepage", "featured", "spotlight", "badge")):
        return "Homepage & Plan Visibility"
    if any(k in text for k in ("search", "directory", "neighbourhood", "neighborhood", "area", "fuzzy")):
        return "Public Directory & Search"
    if any(k in text for k in ("registration", "signup", "profile", "edit", "login", "approval")):
        return "Registration & Split Profile Moderation"
    if any(k in text for k in ("email", "reminder", "notification", "alert")):
        return "Notifications & Reminders"
    if req.req_type == RequirementType.NON_FUNCTIONAL or req.category.upper().startswith(("CONSTRAINT", "RISK")):
        return "Platform & Non-Functional"
    return "Public Directory & Search"


def _index_kb_assessments(
    kb_outcomes: Sequence[KnowledgeVerificationOutcome] | None,
    kb_checks: Sequence[KnowledgeCheck] | None,
) -> dict[str, tuple[ImplementationMode, list[str], str]]:
    """Map req_id -> (safe ImplementationMode, kb_check_ids, kb_note).

    Safeguard: abstained, unavailable, invalid, missing-citation, or absent checks
    ALWAYS resolve to UNVERIFIED_SPIKE and never mark a feature unsupported.
    """
    result: dict[str, tuple[ImplementationMode, list[str], str]] = {}

    if kb_outcomes:
        for outcome in kb_outcomes:
            check = outcome.check
            safe_mode = outcome.implementation_mode
            if (
                check.status != KnowledgeCheckStatus.VERIFIED
                or check.abstained
                or not check.citations
            ):
                safe_mode = ImplementationMode.UNVERIFIED_SPIKE
                note = (
                    f"{check.check_id}: {check.status.value} — kept UNVERIFIED_SPIKE "
                    "(not treated as unsupported without cited evidence)."
                )
            elif outcome.support_level == "verified_native":
                safe_mode = ImplementationMode.NATIVE_CONFIGURATION
                note = f"{check.check_id}: VERIFIED native config ({len(check.citations)} citation(s))."
            else:
                safe_mode = ImplementationMode.CUSTOM_EXTENSION
                note = f"{check.check_id}: VERIFIED ({outcome.support_level}; {len(check.citations)} citation(s))."

            for req_id in check.linked_req_ids:
                prev = result.get(req_id)
                if prev is None:
                    result[req_id] = (safe_mode, [check.check_id], note)
                else:
                    # Conservative escalation across multiple checks for the same requirement
                    modes = {prev[0], safe_mode}
                    if ImplementationMode.UNVERIFIED_SPIKE in modes:
                        merged_mode = ImplementationMode.UNVERIFIED_SPIKE
                    elif ImplementationMode.CUSTOM_EXTENSION in modes:
                        merged_mode = ImplementationMode.CUSTOM_EXTENSION
                    else:
                        merged_mode = ImplementationMode.NATIVE_CONFIGURATION
                    result[req_id] = (
                        merged_mode,
                        _dedupe([*prev[1], check.check_id]),
                        f"{prev[2]} | {note}",
                    )

    if kb_checks:
        for check in kb_checks:
            if (
                check.status == KnowledgeCheckStatus.VERIFIED
                and not check.abstained
                and check.citations
            ):
                safe_mode = ImplementationMode.NATIVE_CONFIGURATION
                note = f"{check.check_id}: VERIFIED raw check ({len(check.citations)} citation(s))."
            else:
                safe_mode = ImplementationMode.UNVERIFIED_SPIKE
                note = (
                    f"{check.check_id}: {check.status.value} — kept UNVERIFIED_SPIKE "
                    "(missing citations, abstained, or unavailable)."
                )
            for req_id in check.linked_req_ids:
                if req_id not in result:
                    result[req_id] = (safe_mode, [check.check_id], note)

    return result


def _resolve_open_blockers_for_module(
    module: str,
    phase: Phase,
    reqs: Sequence[RequirementItem],
    open_decisions: Sequence[OpenDecision],
    open_reqs: Sequence[RequirementItem],
) -> tuple[list[str], list[str]]:
    """Find OPEN decisions and OPEN requirements that affect a module without guessing answers."""
    if phase == Phase.UNASSIGNED:
        return [], []

    req_text = " ".join(f"{r.title} {r.description} {r.category}" for r in reqs).lower()
    keywords = _OPEN_KEYWORDS_BY_MODULE.get(module, ())

    linked_ids: list[str] = []
    notes: list[str] = []

    for dec in open_decisions:
        dec_text = f"{dec.topic} {dec.question} {dec.current_status_note}".lower()
        module_hit = any(module.lower() in m.lower() or m.lower() in module.lower() for m in dec.blocking_modules)
        kw_hit = any(kw in dec_text and (kw in req_text or kw in module.lower()) for kw in keywords)
        if module_hit or kw_hit:
            linked_ids.append(dec.open_id)
            notes.append(f"{dec.open_id} ({dec.topic}): {dec.question}")

    for oreq in open_reqs:
        if oreq.phase != phase and oreq.phase != Phase.UNASSIGNED:
            continue
        oreq_module = _canonical_module(oreq)
        oreq_text = f"{oreq.title} {oreq.description}".lower()
        kw_hit = any(kw in oreq_text and (kw in req_text or kw in module.lower()) for kw in keywords)
        if oreq_module == module or kw_hit:
            linked_ids.append(oreq.req_id)
            notes.append(f"{oreq.req_id} ({oreq.title}): {oreq.uncertainty_note or oreq.evidence}")

    return _dedupe(linked_ids), _dedupe(notes)


def _match_scope_changes(
    reqs: Sequence[RequirementItem],
    scope_changes: Sequence[ScopeChange],
) -> list[str]:
    req_tokens = {
        w
        for r in reqs
        for w in re.findall(r"[a-z0-9]+", f"{r.req_id} {r.title}".lower())
        if len(w) > 2
    }
    matched_ids: list[str] = []
    for chg in scope_changes:
        if chg.status == RequirementStatus.EXCLUDED:
            continue
        chg_tokens = set(re.findall(r"[a-z0-9]+", f"{chg.change_id} {chg.topic}".lower()))
        overlap = req_tokens & chg_tokens
        if any(r.req_id in chg.topic for r in reqs) or len(overlap) >= 2:
            matched_ids.append(chg.change_id)
    return _dedupe(matched_ids)


def _estimate_hours(
    mode: ImplementationMode,
    reqs: Sequence[RequirementItem],
    *,
    has_scope_change: bool,
    has_open_blockers: bool,
) -> tuple[float, float, float, list[str], str]:
    """Deterministic preliminary hour calculation with transparent basis."""
    base_min, base_max = _BASE_HOURS_BY_MODE[mode]
    assumptions: list[str] = [
        f"Base {mode.value} range: {base_min:.1f}–{base_max:.1f}h (setup/build + verification).",
    ]

    extra_reqs = min(3, max(0, len(reqs) - 1))
    extra_min = 2.0 * extra_reqs
    extra_max = 4.0 * extra_reqs
    if extra_reqs > 0:
        assumptions.append(
            f"Multi-requirement bundle (+{extra_reqs} additional confirmed item(s)): +{extra_min:.1f}–{extra_max:.1f}h."
        )

    is_critical = any(r.priority == RequirementPriority.P0 for r in reqs) or has_scope_change
    crit_min = 2.0 if is_critical else 0.0
    crit_max = 4.0 if is_critical else 0.0
    if is_critical:
        assumptions.append(
            f"P0 / scope-change workflow hardening (edge cases & QA): +{crit_min:.1f}–{crit_max:.1f}h."
        )

    blocker_min = 1.0 if has_open_blockers else 0.0
    blocker_max = 2.0 if has_open_blockers else 0.0
    if has_open_blockers:
        assumptions.append(
            f"Admin-configurable parameterization for linked OPEN decision(s): +{blocker_min:.1f}–{blocker_max:.1f}h."
        )

    total_min = base_min + extra_min + crit_min + blocker_min
    total_max = base_max + extra_max + crit_max + blocker_max

    if mode == ImplementationMode.NATIVE_CONFIGURATION:
        confidence = 0.85 if not has_open_blockers else 0.70
    elif mode == ImplementationMode.CUSTOM_EXTENSION:
        confidence = 0.70 if not has_open_blockers else 0.60
    else:
        confidence = 0.50
        assumptions.append(
            "Includes 2.0–4.0h technical verification spike because KB support was abstained, unavailable, or unchecked."
        )

    assumptions.append("Preliminary range only (unapproved); not a final commercial quote.")
    basis = (
        f"Mode={mode.value}; formula=base({base_min:.0f}-{base_max:.0f}h)"
        f"+bundle({extra_min:.0f}-{extra_max:.0f}h)"
        f"+hardening({crit_min:.0f}-{crit_max:.0f}h)"
        f"+configurable_open({blocker_min:.0f}-{blocker_max:.0f}h) = {total_min:.1f}-{total_max:.1f}h "
        "(preliminary range, not a final quote)."
    )
    return total_min, total_max, confidence, assumptions, basis


def _build_acceptance_criteria(
    module: str,
    reqs: Sequence[RequirementItem],
    mode: ImplementationMode,
    open_ids: Sequence[str],
) -> list[str]:
    criteria = [
        f"All linked requirement(s) ({', '.join(r.req_id for r in reqs)}) operate end-to-end for '{module}'."
    ]
    for r in reqs[:3]:
        criteria.append(f"Verified behavior for {r.req_id}: {r.description}")
    if mode == ImplementationMode.UNVERIFIED_SPIKE:
        criteria.append(
            "Complete documented Brilliant Directories verification spike before final implementation lock."
        )
    if open_ids:
        criteria.append(
            f"Keep configuration flexible until client resolves OPEN decision(s): {', '.join(open_ids)}."
        )
    return criteria


def validate_task_dependencies(tasks: Sequence[PlannedDeveloperTask]) -> bool:
    """Validate dependency existence, acyclicity, and Phase 1 -> Phase 2 isolation."""
    by_id = {p.task.task_id: p for p in tasks}
    if len(by_id) != len(tasks):
        raise TaskPlanningError("Duplicate task_id detected in task plan.")

    for planned in tasks:
        for dep_id in planned.task.dependencies:
            if dep_id not in by_id:
                raise TaskPlanningError(
                    f"Task '{planned.task.task_id}' references unknown dependency '{dep_id}'."
                )
            if dep_id == planned.task.task_id:
                raise TaskPlanningError(
                    f"Task '{planned.task.task_id}' cannot depend on itself."
                )
            dep_phase = by_id[dep_id].task.phase
            if planned.task.phase == Phase.PHASE_1 and dep_phase == Phase.PHASE_2:
                raise TaskPlanningError(
                    f"Phase isolation violation: Phase 1 task '{planned.task.task_id}' "
                    f"cannot depend on Phase 2 task '{dep_id}'."
                )

    # Cycle detection via DFS coloring (0=unvisited, 1=visiting, 2=done)
    state: dict[str, int] = {tid: 0 for tid in by_id}

    def visit(tid: str) -> None:
        if state[tid] == 2:
            return
        if state[tid] == 1:
            raise TaskPlanningError(f"Circular dependency detected involving task '{tid}'.")
        state[tid] = 1
        for dep_id in by_id[tid].task.dependencies:
            visit(dep_id)
        state[tid] = 2

    for tid in by_id:
        visit(tid)

    return True


def _rollup_phase_hours(phase: Phase, tasks: Sequence[PlannedDeveloperTask]) -> PhaseHourTotals:
    phase_tasks = [t for t in tasks if t.task.phase == phase]
    by_mode: dict[str, list[float]] = {}
    for p in phase_tasks:
        key = p.task.implementation_mode.value
        if key not in by_mode:
            by_mode[key] = [0.0, 0.0]
        by_mode[key][0] += p.task.estimated_hours_min
        by_mode[key][1] += p.task.estimated_hours_max

    return PhaseHourTotals(
        phase=phase,
        task_count=len(phase_tasks),
        blocked_task_count=sum(
            1 for t in phase_tasks if t.status == TaskPlanningStatus.BLOCKED_BY_OPEN_DECISION
        ),
        unverified_spike_count=sum(
            1 for t in phase_tasks if t.task.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
        ),
        hours_min=round(sum(p.task.estimated_hours_min for p in phase_tasks), 2),
        hours_max=round(sum(p.task.estimated_hours_max for p in phase_tasks), 2),
        hours_by_mode={k: (round(v[0], 2), round(v[1], 2)) for k, v in sorted(by_mode.items())},
    )


def _refine_task_copy_with_claude(
    planned_tasks: list[PlannedDeveloperTask],
    llm_client: ClaudeClient,
) -> list[PlannedDeveloperTask]:
    """Optional semantic wording polish only; never alters IDs, phases, hours, OPEN blockers, or deps."""
    if not planned_tasks:
        return planned_tasks

    prompt_items = "\n".join(
        f"- {p.task.task_id} ({p.task.module} | {p.task.phase.value}): "
        f"Title='{p.task.title}'; Reqs={p.task.linked_req_ids}; Open={p.task.linked_open_ids}"
        for p in planned_tasks
    )
    response = llm_client.create_structured_message(
        system_prompt=(
            "Refine engineering task titles, descriptions, and acceptance criteria for clarity. "
            "Never invent prices, limits, gateways, or resolve OPEN items. Return JSON only matching "
            '{"tasks": [{"task_id": "...", "title": "...", "description": "...", "acceptance_criteria": ["..."]}]}.'
        ),
        user_prompt=f"Tasks to refine:\n{prompt_items}",
        response_model=_SemanticRefinementResponse,
    )
    updates_by_id = {u.task_id: u for u in response.tasks}
    refined: list[PlannedDeveloperTask] = []
    for p in planned_tasks:
        upd = updates_by_id.get(p.task.task_id)
        if upd is not None and upd.title.strip() and upd.description.strip():
            new_task = p.task.model_copy(
                update={
                    "title": upd.title.strip(),
                    "description": upd.description.strip(),
                }
            )
            refined.append(
                p.model_copy(
                    update={
                        "task": new_task,
                        "acceptance_criteria": _dedupe(upd.acceptance_criteria) or p.acceptance_criteria,
                    }
                )
            )
        else:
            refined.append(p)
    return refined


def build_task_breakdown(
    requirements: Sequence[RequirementItem],
    *,
    open_decisions: Sequence[OpenDecision] = (),
    scope_changes: Sequence[ScopeChange] = (),
    kb_outcomes: Sequence[KnowledgeVerificationOutcome] | None = None,
    kb_checks: Sequence[KnowledgeCheck] | None = None,
    llm_client: ClaudeClient | None = None,
) -> TaskBreakdownPlan:
    """Convert confirmed Phase 1 & Phase 2 requirements into validated, preliminary developer tasks."""
    confirmed_reqs = [r for r in requirements if r.status == RequirementStatus.CONFIRMED]
    open_reqs = [r for r in requirements if r.status == RequirementStatus.OPEN]
    excluded_reqs = [r for r in requirements if r.status == RequirementStatus.EXCLUDED]

    kb_map = _index_kb_assessments(kb_outcomes, kb_checks)

    # Group strictly by (Phase, Canonical Module, ImplementationMode)
    grouped: dict[tuple[Phase, str, ImplementationMode], list[RequirementItem]] = defaultdict(list)
    for req in confirmed_reqs:
        target_phase = req.phase if req.phase in (Phase.PHASE_1, Phase.PHASE_2) else Phase.PHASE_1
        module = _canonical_module(req)
        mode, _, _ = kb_map.get(
            req.req_id,
            (ImplementationMode.UNVERIFIED_SPIKE, [], "No KB check run yet."),
        )
        grouped[(target_phase, module, mode)].append(req)

    # Deterministic sort order by phase, predefined module order, then mode
    module_rank = {m: idx for idx, m in enumerate(_MODULE_ORDER)}
    sorted_keys = sorted(
        grouped.keys(),
        key=lambda k: (
            0 if k[0] == Phase.PHASE_1 else 1,
            module_rank.get(k[1], 99),
            k[1],
            k[2].value,
        ),
    )

    per_prefix_seq: dict[str, int] = defaultdict(int)
    preliminary_tasks: list[PlannedDeveloperTask] = []
    task_ids_by_phase_module: dict[tuple[Phase, str], list[str]] = defaultdict(list)

    for phase, module, mode in sorted_keys:
        reqs = sorted(grouped[(phase, module, mode)], key=lambda r: r.req_id)
        phase_tag = "P1" if phase == Phase.PHASE_1 else "P2"
        mod_code = _MODULE_CODE_MAP.get(module, "GEN")
        prefix = f"T3-{phase_tag}-{mod_code}"
        per_prefix_seq[prefix] += 1
        task_id = f"{prefix}-{per_prefix_seq[prefix]:03d}"

        kb_ids: list[str] = []
        kb_notes: list[str] = []
        for r in reqs:
            if r.req_id in kb_map:
                kb_ids.extend(kb_map[r.req_id][1])
                kb_notes.append(kb_map[r.req_id][2])
        kb_ids = _dedupe(kb_ids)
        kb_notes = _dedupe(kb_notes)

        open_ids, open_notes = _resolve_open_blockers_for_module(
            module, phase, reqs, open_decisions, open_reqs
        )
        matched_changes = _match_scope_changes(reqs, scope_changes)
        hours_min, hours_max, confidence, assumptions, basis = _estimate_hours(
            mode,
            reqs,
            has_scope_change=bool(matched_changes),
            has_open_blockers=bool(open_ids),
        )
        if kb_notes:
            assumptions = [*kb_notes, *assumptions]

        top_priority = min(reqs, key=lambda r: _PRIORITY_RANK[r.priority]).priority
        refs = _dedupe([ref for r in reqs for ref in r.meeting_refs])
        for sc in scope_changes:
            if sc.change_id in matched_changes:
                refs = _dedupe([*refs, *sc.meeting_refs])

        if phase == Phase.PHASE_2:
            plan_status = TaskPlanningStatus.DEFERRED_PHASE_2
        elif open_ids:
            plan_status = TaskPlanningStatus.BLOCKED_BY_OPEN_DECISION
        elif mode == ImplementationMode.UNVERIFIED_SPIKE:
            plan_status = TaskPlanningStatus.NEEDS_KB_VERIFICATION
        else:
            plan_status = TaskPlanningStatus.READY

        req_titles = "; ".join(r.title for r in reqs[:3])
        if len(reqs) > 3:
            req_titles += f" (+{len(reqs) - 3} more)"
        mode_label = {
            ImplementationMode.NATIVE_CONFIGURATION: "Native Configuration",
            ImplementationMode.CUSTOM_EXTENSION: "Custom Extension",
            ImplementationMode.UNVERIFIED_SPIKE: "Verification Spike & Implementation",
        }[mode]
        title = f"{module} — {mode_label}"
        desc = (
            f"Implement confirmed {phase.value} scope for {module}: {req_titles}. "
            f"Linked requirements: {', '.join(r.req_id for r in reqs)}."
        )
        if open_ids:
            desc += f" Pending OPEN decisions (keep configurable): {', '.join(open_ids)}."

        dev_task = DeveloperTask(
            task_id=task_id,
            module=module,
            title=title,
            description=desc,
            phase=phase,
            implementation_mode=mode,
            linked_req_ids=[r.req_id for r in reqs],
            linked_open_ids=open_ids,
            kb_check_ids=kb_ids,
            dependencies=[],
            estimated_hours_min=hours_min,
            estimated_hours_max=hours_max,
            estimate_is_preliminary=True,
            confidence=confidence,
        )
        planned = PlannedDeveloperTask(
            task=dev_task,
            source_meeting_refs=refs,
            priority=top_priority,
            acceptance_criteria=_build_acceptance_criteria(module, reqs, mode, open_ids),
            status=plan_status,
            scope_change_ids=matched_changes,
            open_decision_notes=open_notes,
            estimation_assumptions=assumptions,
            estimation_basis=basis,
        )
        preliminary_tasks.append(planned)
        task_ids_by_phase_module[(phase, module)].append(task_id)

    # Wire deterministic dependencies without ever letting PHASE_1 depend on PHASE_2
    wired_tasks: list[PlannedDeveloperTask] = []
    for planned in preliminary_tasks:
        phase = planned.task.phase
        module = planned.task.module
        deps: list[str] = []

        # Intra-module spike/custom dependency: if module also has a NATIVE_CONFIGURATION task, wait on it.
        if planned.task.implementation_mode != ImplementationMode.NATIVE_CONFIGURATION:
            for sibling in preliminary_tasks:
                if (
                    sibling.task.phase == phase
                    and sibling.task.module == module
                    and sibling.task.task_id != planned.task.task_id
                    and sibling.task.implementation_mode == ImplementationMode.NATIVE_CONFIGURATION
                ):
                    deps.append(sibling.task.task_id)

        for prereq_mod in _MODULE_PREREQUISITES.get(module, []):
            allowed_phases = [Phase.PHASE_1] if phase == Phase.PHASE_1 else [Phase.PHASE_1, Phase.PHASE_2]
            for p_cand in allowed_phases:
                for cand_id in task_ids_by_phase_module.get((p_cand, prereq_mod), []):
                    deps.append(cand_id)

        wired_tasks.append(
            planned.model_copy(
                update={"task": planned.task.model_copy(update={"dependencies": _dedupe(deps)})}
            )
        )

    if llm_client is not None:
        wired_tasks = _refine_task_copy_with_claude(wired_tasks, llm_client)

    validation_ok = validate_task_dependencies(wired_tasks)

    phase_1_tasks = [t for t in wired_tasks if t.task.phase == Phase.PHASE_1]
    phase_2_tasks = [t for t in wired_tasks if t.task.phase == Phase.PHASE_2]

    # Deterministic per-(phase, module) summaries
    summary_groups: dict[tuple[Phase, str], list[PlannedDeveloperTask]] = defaultdict(list)
    for t in wired_tasks:
        summary_groups[(t.task.phase, t.task.module)].append(t)

    module_summaries: list[ModuleHourSummary] = []
    for (p, mod), items in sorted(
        summary_groups.items(),
        key=lambda kv: (0 if kv[0][0] == Phase.PHASE_1 else 1, module_rank.get(kv[0][1], 99), kv[0][1]),
    ):
        module_summaries.append(
            ModuleHourSummary(
                phase=p,
                module=mod,
                task_count=len(items),
                blocked_task_count=sum(
                    1 for x in items if x.status == TaskPlanningStatus.BLOCKED_BY_OPEN_DECISION
                ),
                unverified_spike_count=sum(
                    1 for x in items if x.task.implementation_mode == ImplementationMode.UNVERIFIED_SPIKE
                ),
                hours_min=round(sum(x.task.estimated_hours_min for x in items), 2),
                hours_max=round(sum(x.task.estimated_hours_max for x in items), 2),
            )
        )

    return TaskBreakdownPlan(
        tasks=wired_tasks,
        phase_1_tasks=phase_1_tasks,
        phase_2_tasks=phase_2_tasks,
        module_summaries=module_summaries,
        phase_1_hours=_rollup_phase_hours(Phase.PHASE_1, wired_tasks),
        phase_2_hours=_rollup_phase_hours(Phase.PHASE_2, wired_tasks),
        preserved_open_decisions=list(open_decisions),
        unconverted_open_requirements=open_reqs,
        excluded_requirements=excluded_reqs,
        scope_change_history=list(scope_changes),
        dependency_validation_passed=validation_ok,
    )


def save_developer_tasks(
    storage: Task3Storage,
    plan: TaskBreakdownPlan,
) -> TaskPersistenceSummary:
    """Persist DeveloperTask records idempotently into Task3Storage."""
    existing_ids = {t.task_id for t in storage.list_developer_tasks()}
    saved = 0
    skipped = 0
    for planned in plan.tasks:
        if planned.task.task_id in existing_ids:
            skipped += 1
            continue
        storage.insert_developer_task(planned.task)
        existing_ids.add(planned.task.task_id)
        saved += 1
    return TaskPersistenceSummary(saved=saved, skipped=skipped)
