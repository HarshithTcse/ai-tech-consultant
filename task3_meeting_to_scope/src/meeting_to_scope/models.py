"""Strict Pydantic v2 domain models for Task 3 (Meeting-to-Scope)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


_OPEN_SIGNAL_RE = re.compile(
    r"(\[\s*open\b|\bto confirm\b|\bundecided\b|\bpending confirmation\b|\bnot signed off\b)",
    re.IGNORECASE,
)


class Phase(str, Enum):
    """Delivery phase separation."""

    PHASE_1 = "PHASE_1"
    PHASE_2 = "PHASE_2"
    UNASSIGNED = "UNASSIGNED"


class RequirementStatus(str, Enum):
    """Decision lock status for extracted requirements."""

    CONFIRMED = "CONFIRMED"
    OPEN = "OPEN"
    EXCLUDED = "EXCLUDED"


class RequirementPriority(str, Enum):
    """Requirement delivery priority."""

    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    TBD = "TBD"


class RequirementType(str, Enum):
    """Functional vs. non-functional classification."""

    FUNCTIONAL = "FUNCTIONAL"
    NON_FUNCTIONAL = "NON_FUNCTIONAL"


class ScopeChangeType(str, Enum):
    """Classification of scope changes across meetings."""

    UNCHANGED = "UNCHANGED"
    NEW = "NEW"
    MODIFIED = "MODIFIED"
    REMOVED = "REMOVED"
    OPEN = "OPEN"


class KnowledgeCheckStatus(str, Enum):
    """Result state of a Task 1 Knowledge Brain verification query."""

    VERIFIED = "VERIFIED"
    ABSTAINED = "ABSTAINED"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    PENDING = "PENDING"


class ImplementationMode(str, Enum):
    """How a developer task is expected to be implemented."""

    NATIVE_CONFIGURATION = "NATIVE_CONFIGURATION"
    CUSTOM_EXTENSION = "CUSTOM_EXTENSION"
    UNVERIFIED_SPIKE = "UNVERIFIED_SPIKE"


class ApprovalDecision(str, Enum):
    """Human consultant / committee approval states."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"


class ArtifactType(str, Enum):
    """Release-gated output artifacts."""

    SCOPE_BASELINE = "SCOPE_BASELINE"
    SCOPE_OF_WORK = "SCOPE_OF_WORK"
    DEVELOPER_TASKS = "DEVELOPER_TASKS"
    CLIENT_PROPOSAL = "CLIENT_PROPOSAL"


def _require_non_blank(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be blank")
    return cleaned


class Meeting(BaseModel):
    """Metadata for a single client discovery or validation meeting."""

    model_config = ConfigDict(extra="forbid")

    meeting_id: str
    meeting_number: int = Field(..., ge=1)
    title: str
    source_file: str
    held_at: datetime | None = None
    participants: list[str] = Field(default_factory=list)
    raw_summary: str | None = None
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("meeting_id", "title", "source_file")
    @classmethod
    def _non_blank_fields(cls, value: str, info: object) -> str:
        name = getattr(info, "field_name", "field")
        return _require_non_blank(value, name)


class RequirementItem(BaseModel):
    """Single traceable requirement extracted from meeting records."""

    model_config = ConfigDict(extra="forbid")

    req_id: str
    title: str
    description: str
    evidence: str
    req_type: RequirementType = RequirementType.FUNCTIONAL
    category: str
    phase: Phase = Phase.PHASE_1
    status: RequirementStatus = RequirementStatus.OPEN
    priority: RequirementPriority = RequirementPriority.TBD
    meeting_refs: list[str] = Field(..., min_length=1)
    estimated_hours_min: float | None = Field(default=None, ge=0.0)
    estimated_hours_max: float | None = Field(default=None, ge=0.0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    uncertainty_note: str | None = None
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("req_id", "title", "description", "evidence", "category")
    @classmethod
    def _non_blank_strings(cls, value: str, info: object) -> str:
        name = getattr(info, "field_name", "field")
        return _require_non_blank(value, name)

    @field_validator("meeting_refs")
    @classmethod
    def _non_blank_refs(cls, refs: list[str]) -> list[str]:
        cleaned = [r.strip() for r in refs if r.strip()]
        if not cleaned:
            raise ValueError("meeting_refs must contain at least one non-blank reference")
        return cleaned

    @model_validator(mode="after")
    def _validate_consistency(self) -> RequirementItem:
        if (
            self.estimated_hours_min is not None
            and self.estimated_hours_max is not None
            and self.estimated_hours_max < self.estimated_hours_min
        ):
            raise ValueError("estimated_hours_max must be >= estimated_hours_min")

        # Prevent OPEN / To Confirm evidence from accidentally slipping in as CONFIRMED
        if self.status == RequirementStatus.CONFIRMED:
            if _OPEN_SIGNAL_RE.search(self.evidence):
                raise ValueError(
                    "Requirement cannot be marked CONFIRMED when evidence indicates OPEN / To Confirm."
                )
            if self.uncertainty_note and _OPEN_SIGNAL_RE.search(self.uncertainty_note):
                raise ValueError(
                    "Requirement cannot be marked CONFIRMED while uncertainty_note contains OPEN / To Confirm signals."
                )

        if self.status == RequirementStatus.OPEN and self.uncertainty_note is None:
            self.uncertainty_note = "Awaiting explicit client or committee confirmation."

        return self


def promote_open_requirement(
    item: RequirementItem,
    *,
    confirmation_ref: str,
    confirmed_evidence: str,
    priority: RequirementPriority | None = None,
    confidence: float = 1.0,
) -> RequirementItem:
    """Explicitly promote an OPEN requirement to CONFIRMED only with new confirmation evidence."""
    cleaned_ref = _require_non_blank(confirmation_ref, "confirmation_ref")
    cleaned_evidence = _require_non_blank(confirmed_evidence, "confirmed_evidence")
    if _OPEN_SIGNAL_RE.search(cleaned_evidence):
        raise ValueError("Cannot promote requirement with unresolved OPEN wording in confirmed_evidence.")

    updated_refs = list(dict.fromkeys([*item.meeting_refs, cleaned_ref]))
    return item.model_copy(
        update={
            "status": RequirementStatus.CONFIRMED,
            "evidence": cleaned_evidence,
            "meeting_refs": updated_refs,
            "priority": priority if priority is not None else item.priority,
            "confidence": confidence,
            "uncertainty_note": None,
        }
    )


class OpenDecision(BaseModel):
    """Unresolved client decision; status is locked strictly to OPEN."""

    model_config = ConfigDict(extra="forbid")

    open_id: str
    topic: str
    question: str
    current_status_note: str
    status: Literal[RequirementStatus.OPEN] = RequirementStatus.OPEN
    phase: Phase = Phase.PHASE_1
    blocking_modules: list[str] = Field(default_factory=list)
    meeting_refs: list[str] = Field(..., min_length=1)
    uncertainty_note: str | None = None
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("open_id", "topic", "question", "current_status_note")
    @classmethod
    def _non_blank_strings(cls, value: str, info: object) -> str:
        name = getattr(info, "field_name", "field")
        return _require_non_blank(value, name)


class ScopeChange(BaseModel):
    """Tracked change or clarification between meetings (e.g., CHG-01..CHG-05)."""

    model_config = ConfigDict(extra="forbid")

    change_id: str
    topic: str
    change_type: ScopeChangeType
    from_meeting: int = Field(..., ge=1)
    to_meeting: int = Field(..., ge=1)
    original_summary: str
    updated_summary: str
    agreed_direction: str
    phase: Phase = Phase.PHASE_1
    status: RequirementStatus = RequirementStatus.OPEN
    affected_modules: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    estimated_hours_min: float | None = Field(default=None, ge=0.0)
    estimated_hours_max: float | None = Field(default=None, ge=0.0)
    meeting_refs: list[str] = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator(
        "change_id",
        "topic",
        "original_summary",
        "updated_summary",
        "agreed_direction",
    )
    @classmethod
    def _non_blank_strings(cls, value: str, info: object) -> str:
        name = getattr(info, "field_name", "field")
        return _require_non_blank(value, name)

    @model_validator(mode="after")
    def _validate_change_bounds(self) -> ScopeChange:
        if self.to_meeting < self.from_meeting:
            raise ValueError("to_meeting must be >= from_meeting")
        if (
            self.estimated_hours_min is not None
            and self.estimated_hours_max is not None
            and self.estimated_hours_max < self.estimated_hours_min
        ):
            raise ValueError("estimated_hours_max must be >= estimated_hours_min")
        return self


class KnowledgeCitation(BaseModel):
    """Verified Task 1 citation stored alongside a KnowledgeCheck."""

    model_config = ConfigDict(extra="forbid")

    article_id: str | None = None
    title: str | None = None
    section_heading: str | None = None
    source_url: str
    distance: float | None = None

    @field_validator("source_url")
    @classmethod
    def _non_blank_url(cls, value: str) -> str:
        return _require_non_blank(value, "source_url")


class KnowledgeCheck(BaseModel):
    """Verification check against Task 1 Knowledge Brain HTTP API."""

    model_config = ConfigDict(extra="forbid")

    check_id: str
    question: str
    linked_req_ids: list[str] = Field(default_factory=list)
    status: KnowledgeCheckStatus = KnowledgeCheckStatus.PENDING
    answer: str | None = None
    abstained: bool = False
    abstention_reason: str | None = None
    answer_confidence: str | None = None
    citations: list[KnowledgeCitation] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=utc_now)

    @field_validator("check_id", "question")
    @classmethod
    def _non_blank_strings(cls, value: str, info: object) -> str:
        name = getattr(info, "field_name", "field")
        return _require_non_blank(value, name)

    @model_validator(mode="after")
    def _enforce_citation_grounding(self) -> KnowledgeCheck:
        if self.status == KnowledgeCheckStatus.VERIFIED:
            if self.abstained:
                raise ValueError("A VERIFIED KnowledgeCheck cannot have abstained=True")
            if not self.citations:
                raise ValueError("A VERIFIED KnowledgeCheck must include at least one citation")
        return self


class DeveloperTask(BaseModel):
    """Actionable engineering task with preliminary hour bounds and traceability."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    module: str
    title: str
    description: str
    phase: Phase = Phase.PHASE_1
    implementation_mode: ImplementationMode = ImplementationMode.UNVERIFIED_SPIKE
    linked_req_ids: list[str] = Field(..., min_length=1)
    linked_open_ids: list[str] = Field(default_factory=list)
    kb_check_ids: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    estimated_hours_min: float = Field(..., ge=0.0)
    estimated_hours_max: float = Field(..., ge=0.0)
    estimate_is_preliminary: bool = True
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("task_id", "module", "title", "description")
    @classmethod
    def _non_blank_strings(cls, value: str, info: object) -> str:
        name = getattr(info, "field_name", "field")
        return _require_non_blank(value, name)

    @model_validator(mode="after")
    def _validate_hours(self) -> DeveloperTask:
        if self.estimated_hours_max < self.estimated_hours_min:
            raise ValueError("estimated_hours_max must be >= estimated_hours_min")
        return self


class ApprovalRecord(BaseModel):
    """Human sign-off record governing release of scope, tasks, SOW, or proposal."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str
    artifact_type: ArtifactType
    artifact_version: str
    decision: ApprovalDecision = ApprovalDecision.PENDING
    reviewer_name: str
    reviewer_role: str
    notes: str | None = None
    open_items_acknowledged: list[str] = Field(default_factory=list)
    decided_at: datetime = Field(default_factory=utc_now)

    @field_validator(
        "approval_id",
        "artifact_version",
        "reviewer_name",
        "reviewer_role",
    )
    @classmethod
    def _non_blank_strings(cls, value: str, info: object) -> str:
        name = getattr(info, "field_name", "field")
        return _require_non_blank(value, name)
