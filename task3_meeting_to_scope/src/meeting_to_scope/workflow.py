"""Human-in-the-loop document lifecycle, immutable approvals, and release gating."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from pathlib import Path
from typing import Sequence
import uuid

from pydantic import BaseModel, ConfigDict, Field

from meeting_to_scope.composer import (
    DocumentBundleInput,
    GeneratedDeliverable,
    validate_generated_document,
)
from meeting_to_scope.models import (
    ApprovalDecision,
    ApprovalRecord,
    ArtifactType,
)
from meeting_to_scope.storage import Task3Storage


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def compute_content_hash(markdown: str) -> str:
    """Compute canonical SHA-256 hex digest of document Markdown content."""
    normalized = markdown.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class WorkflowError(Exception):
    """Base error for approval workflow failures."""


class DocumentNotFoundError(WorkflowError):
    """Raised when a managed document ID does not exist."""


class ApprovalRequiredError(WorkflowError):
    """Raised when an approval precondition fails or content hash drifted."""


class ReleaseGateError(WorkflowError):
    """Raised when unapproved, invalidated, or validation-failing documents attempt release."""


class DocumentLifecycleStatus(str, Enum):
    """Controlled lifecycle states governing draft -> approved -> client release."""

    DRAFT = "DRAFT"
    EDITED_PENDING_APPROVAL = "EDITED_PENDING_APPROVAL"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    REJECTED = "REJECTED"
    APPROVED = "APPROVED"
    CLIENT_READY = "CLIENT_READY"


class ManagedDocument(BaseModel):
    """Current controlled state of a Stage 5 deliverable."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    artifact_type: ArtifactType
    title: str
    artifact_version: str
    status: DocumentLifecycleStatus
    markdown: str
    content_hash: str
    active_approval_id: str | None = None
    approved_content_hash: str | None = None
    created_by: str
    created_at: datetime
    updated_at: datetime


class DocumentRevision(BaseModel):
    """Immutable snapshot of a single document version."""

    model_config = ConfigDict(extra="forbid")

    revision_id: str
    doc_id: str
    artifact_version: str
    markdown: str
    content_hash: str
    edited_by: str
    edit_reason: str
    created_at: datetime


class WorkflowAuditEvent(BaseModel):
    """Append-only audit log entry tracking every document and approval state transition."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    doc_id: str
    artifact_type: ArtifactType
    artifact_version: str
    event_type: str
    actor_name: str
    actor_role: str
    content_hash: str
    approval_id: str | None = None
    details: str
    occurred_at: datetime


_STAGE5_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS stage5_documents (
    doc_id TEXT PRIMARY KEY,
    artifact_type TEXT NOT NULL,
    title TEXT NOT NULL,
    artifact_version TEXT NOT NULL,
    status TEXT NOT NULL,
    markdown TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    active_approval_id TEXT,
    approved_content_hash TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stage5_revisions (
    revision_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    artifact_version TEXT NOT NULL,
    markdown TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    edited_by TEXT NOT NULL,
    edit_reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stage5_revisions_doc ON stage5_revisions(doc_id, created_at ASC);

CREATE TABLE IF NOT EXISTS stage5_audit_events (
    event_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    artifact_version TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor_name TEXT NOT NULL,
    actor_role TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    approval_id TEXT,
    details TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stage5_audit_doc ON stage5_audit_events(doc_id, occurred_at ASC);
"""


def _parse_version_number(version: str) -> int:
    if version.startswith("v") and version[1:].isdigit():
        return int(version[1:])
    return 1


class ApprovalWorkflowManager:
    """Manages DRAFT -> review -> APPROVED -> CLIENT_READY transitions on Task3Storage."""

    def __init__(self, storage: Task3Storage) -> None:
        self._storage = storage
        self._init_stage5_tables()

    def _init_stage5_tables(self) -> None:
        self._storage._conn.executescript(_STAGE5_SCHEMA_SQL)

    def _append_audit(
        self,
        *,
        doc_id: str,
        artifact_type: ArtifactType,
        artifact_version: str,
        event_type: str,
        actor_name: str,
        actor_role: str,
        content_hash: str,
        details: str,
        approval_id: str | None = None,
        occurred_at: datetime | None = None,
    ) -> WorkflowAuditEvent:
        ts = occurred_at or _utc_now()
        event = WorkflowAuditEvent(
            event_id=f"AUD-{uuid.uuid4().hex[:10]}",
            doc_id=doc_id,
            artifact_type=artifact_type,
            artifact_version=artifact_version,
            event_type=event_type,
            actor_name=actor_name.strip() or "Unknown",
            actor_role=actor_role.strip() or "Unspecified",
            content_hash=content_hash,
            approval_id=approval_id,
            details=details,
            occurred_at=ts,
        )
        self._storage._conn.execute(
            """
            INSERT INTO stage5_audit_events (
                event_id, doc_id, artifact_type, artifact_version, event_type,
                actor_name, actor_role, content_hash, approval_id, details, occurred_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.event_id,
                event.doc_id,
                event.artifact_type.value,
                event.artifact_version,
                event.event_type,
                event.actor_name,
                event.actor_role,
                event.content_hash,
                event.approval_id,
                event.details,
                event.occurred_at.isoformat(),
            ),
        )
        return event

    def create_draft(
        self,
        deliverable: GeneratedDeliverable,
        *,
        bundle: DocumentBundleInput,
        created_by: str = "AI Tech Consultant",
        doc_id: str | None = None,
    ) -> ManagedDocument:
        """Create a new versioned deliverable starting strictly in DRAFT."""
        validate_generated_document(
            deliverable.markdown,
            artifact_type=deliverable.artifact_type,
            bundle=bundle,
        )

        now = _utc_now()
        resolved_doc_id = doc_id or f"DOC-{deliverable.artifact_type.value[:3]}-{uuid.uuid4().hex[:8]}"
        version = "v1"
        c_hash = compute_content_hash(deliverable.markdown)

        doc = ManagedDocument(
            doc_id=resolved_doc_id,
            artifact_type=deliverable.artifact_type,
            title=deliverable.title,
            artifact_version=version,
            status=DocumentLifecycleStatus.DRAFT,
            markdown=deliverable.markdown,
            content_hash=c_hash,
            active_approval_id=None,
            approved_content_hash=None,
            created_by=created_by.strip() or "AI Tech Consultant",
            created_at=now,
            updated_at=now,
        )

        with self._storage.transaction():
            self._storage._conn.execute(
                """
                INSERT INTO stage5_documents (
                    doc_id, artifact_type, title, artifact_version, status,
                    markdown, content_hash, active_approval_id, approved_content_hash,
                    created_by, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc.doc_id,
                    doc.artifact_type.value,
                    doc.title,
                    doc.artifact_version,
                    doc.status.value,
                    doc.markdown,
                    doc.content_hash,
                    None,
                    None,
                    doc.created_by,
                    doc.created_at.isoformat(),
                    doc.updated_at.isoformat(),
                ),
            )
            self._storage._conn.execute(
                """
                INSERT INTO stage5_revisions (
                    revision_id, doc_id, artifact_version, markdown, content_hash,
                    edited_by, edit_reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"REV-{uuid.uuid4().hex[:10]}",
                    doc.doc_id,
                    version,
                    doc.markdown,
                    c_hash,
                    doc.created_by,
                    "Initial DRAFT generation",
                    now.isoformat(),
                ),
            )
            self._append_audit(
                doc_id=doc.doc_id,
                artifact_type=doc.artifact_type,
                artifact_version=version,
                event_type="DRAFT_CREATED",
                actor_name=doc.created_by,
                actor_role="Generator",
                content_hash=c_hash,
                details="Initial deliverable generated in DRAFT status.",
                occurred_at=now,
            )

        return doc

    def get_document(self, doc_id: str) -> ManagedDocument:
        row = self._storage._conn.execute(
            "SELECT * FROM stage5_documents WHERE doc_id = ?", (doc_id,)
        ).fetchone()
        if row is None:
            raise DocumentNotFoundError(f"Document '{doc_id}' not found.")
        return ManagedDocument(
            doc_id=row["doc_id"],
            artifact_type=row["artifact_type"],
            title=row["title"],
            artifact_version=row["artifact_version"],
            status=row["status"],
            markdown=row["markdown"],
            content_hash=row["content_hash"],
            active_approval_id=row["active_approval_id"],
            approved_content_hash=row["approved_content_hash"],
            created_by=row["created_by"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_documents(self) -> list[ManagedDocument]:
        rows = self._storage._conn.execute(
            "SELECT * FROM stage5_documents ORDER BY updated_at DESC, rowid DESC"
        ).fetchall()
        return [
            ManagedDocument(
                doc_id=row["doc_id"],
                artifact_type=row["artifact_type"],
                title=row["title"],
                artifact_version=row["artifact_version"],
                status=row["status"],
                markdown=row["markdown"],
                content_hash=row["content_hash"],
                active_approval_id=row["active_approval_id"],
                approved_content_hash=row["approved_content_hash"],
                created_by=row["created_by"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def list_revisions(self, doc_id: str) -> list[DocumentRevision]:
        rows = self._storage._conn.execute(
            "SELECT * FROM stage5_revisions WHERE doc_id = ? ORDER BY rowid ASC",
            (doc_id,),
        ).fetchall()
        return [
            DocumentRevision(
                revision_id=r["revision_id"],
                doc_id=r["doc_id"],
                artifact_version=r["artifact_version"],
                markdown=r["markdown"],
                content_hash=r["content_hash"],
                edited_by=r["edited_by"],
                edit_reason=r["edit_reason"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def list_audit_events(self, doc_id: str | None = None) -> list[WorkflowAuditEvent]:
        if doc_id is not None:
            rows = self._storage._conn.execute(
                "SELECT * FROM stage5_audit_events WHERE doc_id = ? ORDER BY rowid ASC",
                (doc_id,),
            ).fetchall()
        else:
            rows = self._storage._conn.execute(
                "SELECT * FROM stage5_audit_events ORDER BY rowid ASC"
            ).fetchall()
        return [
            WorkflowAuditEvent(
                event_id=r["event_id"],
                doc_id=r["doc_id"],
                artifact_type=r["artifact_type"],
                artifact_version=r["artifact_version"],
                event_type=r["event_type"],
                actor_name=r["actor_name"],
                actor_role=r["actor_role"],
                content_hash=r["content_hash"],
                approval_id=r["approval_id"],
                details=r["details"],
                occurred_at=r["occurred_at"],
            )
            for r in rows
        ]

    def edit_document(
        self,
        doc_id: str,
        new_markdown: str,
        *,
        editor_name: str,
        edit_reason: str = "Human reviewer revision",
        editor_role: str = "Human Reviewer",
    ) -> ManagedDocument:
        """Record a human edit, bump version, and invalidate any prior approval for release."""
        if not new_markdown.strip():
            raise WorkflowError("Edited markdown must not be blank.")

        current = self.get_document(doc_id)
        now = _utc_now()
        next_num = _parse_version_number(current.artifact_version) + 1
        next_version = f"v{next_num}"
        new_hash = compute_content_hash(new_markdown)
        was_approved = current.status in (
            DocumentLifecycleStatus.APPROVED,
            DocumentLifecycleStatus.CLIENT_READY,
        ) or current.active_approval_id is not None

        prior_approval_id = current.active_approval_id

        with self._storage.transaction():
            self._storage._conn.execute(
                """
                UPDATE stage5_documents
                SET artifact_version = ?,
                    status = ?,
                    markdown = ?,
                    content_hash = ?,
                    active_approval_id = NULL,
                    approved_content_hash = NULL,
                    updated_at = ?
                WHERE doc_id = ?
                """,
                (
                    next_version,
                    DocumentLifecycleStatus.EDITED_PENDING_APPROVAL.value,
                    new_markdown,
                    new_hash,
                    now.isoformat(),
                    doc_id,
                ),
            )
            self._storage._conn.execute(
                """
                INSERT INTO stage5_revisions (
                    revision_id, doc_id, artifact_version, markdown, content_hash,
                    edited_by, edit_reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"REV-{uuid.uuid4().hex[:10]}",
                    doc_id,
                    next_version,
                    new_markdown,
                    new_hash,
                    editor_name.strip() or "Reviewer",
                    edit_reason.strip() or "Edited content",
                    now.isoformat(),
                ),
            )
            self._append_audit(
                doc_id=doc_id,
                artifact_type=current.artifact_type,
                artifact_version=next_version,
                event_type="DRAFT_EDITED",
                actor_name=editor_name,
                actor_role=editor_role,
                content_hash=new_hash,
                details=f"Document edited from {current.artifact_version} -> {next_version}: {edit_reason}",
                occurred_at=now,
            )
            # Safeguard 1: invalidate for release while keeping prior ApprovalRecord untouched!
            if was_approved:
                self._append_audit(
                    doc_id=doc_id,
                    artifact_type=current.artifact_type,
                    artifact_version=next_version,
                    event_type="APPROVAL_INVALIDATED",
                    actor_name=editor_name,
                    actor_role=editor_role,
                    content_hash=new_hash,
                    approval_id=prior_approval_id,
                    details=(
                        f"Edit invalidated prior approval '{prior_approval_id}' "
                        f"(from {current.artifact_version}) for client release; "
                        "original ApprovalRecord preserved in immutable approval history."
                    ),
                    occurred_at=now,
                )

        return self.get_document(doc_id)

    def submit_review(
        self,
        doc_id: str,
        *,
        decision: ApprovalDecision,
        reviewer_name: str,
        reviewer_role: str,
        bundle: DocumentBundleInput,
        notes: str | None = None,
        open_items_acknowledged: Sequence[str] = (),
        expected_content_hash: str | None = None,
    ) -> ApprovalRecord:
        """Record an immutable human review decision bound to version and SHA-256 hash."""
        doc = self.get_document(doc_id)
        actual_hash = compute_content_hash(doc.markdown)
        if actual_hash != doc.content_hash:
            raise ApprovalRequiredError(
                "Stored document hash mismatch; refusing approval until state is reconciled."
            )
        if expected_content_hash is not None and expected_content_hash != doc.content_hash:
            raise ApprovalRequiredError(
                f"Expected hash '{expected_content_hash}' does not match current version '{doc.artifact_version}' hash '{doc.content_hash}'."
            )

        if decision == ApprovalDecision.APPROVED:
            # Safeguard 2 & 3: Cannot approve a document that fails OPEN or client/internal checks.
            validate_generated_document(
                doc.markdown,
                artifact_type=doc.artifact_type,
                bundle=bundle,
            )
            new_status = DocumentLifecycleStatus.APPROVED
        elif decision == ApprovalDecision.CHANGES_REQUESTED:
            new_status = DocumentLifecycleStatus.CHANGES_REQUESTED
        elif decision == ApprovalDecision.REJECTED:
            new_status = DocumentLifecycleStatus.REJECTED
        else:
            new_status = doc.status

        now = _utc_now()
        approval = ApprovalRecord(
            approval_id=f"APR-{doc.artifact_type.value[:3]}-{doc.artifact_version}-{uuid.uuid4().hex[:8]}",
            artifact_type=doc.artifact_type,
            artifact_version=f"{doc.doc_id}:{doc.artifact_version}:{doc.content_hash[:12]}",
            decision=decision,
            reviewer_name=reviewer_name,
            reviewer_role=reviewer_role,
            notes=notes,
            open_items_acknowledged=list(dict.fromkeys(open_items_acknowledged)),
            decided_at=now,
        )

        # Immutable insert into Stage 1 approval_records table (never updated or deleted)
        self._storage.insert_approval_record(approval)

        active_id = approval.approval_id if decision == ApprovalDecision.APPROVED else None
        approved_hash = doc.content_hash if decision == ApprovalDecision.APPROVED else None

        with self._storage.transaction():
            self._storage._conn.execute(
                """
                UPDATE stage5_documents
                SET status = ?,
                    active_approval_id = ?,
                    approved_content_hash = ?,
                    updated_at = ?
                WHERE doc_id = ?
                """,
                (
                    new_status.value,
                    active_id,
                    approved_hash,
                    now.isoformat(),
                    doc_id,
                ),
            )
            self._append_audit(
                doc_id=doc_id,
                artifact_type=doc.artifact_type,
                artifact_version=doc.artifact_version,
                event_type=f"REVIEW_{decision.value}",
                actor_name=reviewer_name,
                actor_role=reviewer_role,
                content_hash=doc.content_hash,
                approval_id=approval.approval_id,
                details=notes or f"Human review recorded decision={decision.value}.",
                occurred_at=now,
            )

        return approval

    def mark_client_ready(
        self,
        doc_id: str,
        *,
        actor_name: str,
        actor_role: str,
        bundle: DocumentBundleInput,
    ) -> ManagedDocument:
        """Promote an APPROVED deliverable to CLIENT_READY only if validation and exact hash approval match."""
        doc = self.get_document(doc_id)
        if doc.status != DocumentLifecycleStatus.APPROVED:
            raise ReleaseGateError(
                f"Cannot mark document '{doc_id}' CLIENT_READY from status '{doc.status.value}'. Human approval is required."
            )
        if not doc.active_approval_id or not doc.approved_content_hash:
            raise ReleaseGateError(
                f"Document '{doc_id}' lacks an active approval binding."
            )

        actual_hash = compute_content_hash(doc.markdown)
        if actual_hash != doc.approved_content_hash or actual_hash != doc.content_hash:
            raise ReleaseGateError(
                "Document content hash does not match approved SHA-256 hash; re-approval is required."
            )

        records = self._storage.list_approval_records()
        expected_ver_key = f"{doc.doc_id}:{doc.artifact_version}:{doc.content_hash[:12]}"
        matching_record = next(
            (
                r
                for r in records
                if r.approval_id == doc.active_approval_id
                and r.decision == ApprovalDecision.APPROVED
                and r.artifact_type == doc.artifact_type
                and r.artifact_version == expected_ver_key
            ),
            None,
        )
        if matching_record is None:
            raise ReleaseGateError(
                f"No matching immutable APPROVED ApprovalRecord '{doc.active_approval_id}' found for {doc.artifact_version}."
            )

        # Re-run full document validation right at release boundary.
        validate_generated_document(
            doc.markdown,
            artifact_type=doc.artifact_type,
            bundle=bundle,
        )

        now = _utc_now()
        with self._storage.transaction():
            self._storage._conn.execute(
                """
                UPDATE stage5_documents
                SET status = ?,
                    updated_at = ?
                WHERE doc_id = ?
                """,
                (DocumentLifecycleStatus.CLIENT_READY.value, now.isoformat(), doc_id),
            )
            self._append_audit(
                doc_id=doc_id,
                artifact_type=doc.artifact_type,
                artifact_version=doc.artifact_version,
                event_type="MARKED_CLIENT_READY",
                actor_name=actor_name,
                actor_role=actor_role,
                content_hash=doc.content_hash,
                approval_id=matching_record.approval_id,
                details=(
                    f"Promoted {doc.artifact_version} to CLIENT_READY after verifying "
                    f"ApprovalRecord '{matching_record.approval_id}' and SHA-256 hash."
                ),
                occurred_at=now,
            )

        return self.get_document(doc_id)

    def export_client_ready(
        self,
        doc_id: str,
        output_dir: Path | str,
        *,
        bundle: DocumentBundleInput,
        actor_name: str = "Release Operator",
        filename: str | None = None,
    ) -> Path:
        """Export a CLIENT_READY document to disk; blocks DRAFT/EDITED/invalid documents."""
        doc = self.get_document(doc_id)
        if doc.status != DocumentLifecycleStatus.CLIENT_READY:
            raise ReleaseGateError(
                f"Export blocked: document '{doc_id}' is '{doc.status.value}', must be CLIENT_READY."
            )
        if not doc.active_approval_id or doc.approved_content_hash != compute_content_hash(doc.markdown):
            raise ReleaseGateError(
                f"Export blocked: approval hash mismatch for document '{doc_id}'."
            )

        validate_generated_document(
            doc.markdown,
            artifact_type=doc.artifact_type,
            bundle=bundle,
        )

        records = self._storage.list_approval_records()
        approval = next((r for r in records if r.approval_id == doc.active_approval_id), None)
        if approval is None or approval.decision != ApprovalDecision.APPROVED:
            raise ReleaseGateError("Export blocked: immutable APPROVED ApprovalRecord not found.")

        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        target_name = filename or f"{doc.artifact_type.value.lower()}_{doc.artifact_version}.md"
        file_path = out_path / target_name

        # Replace draft header banner cleanly in exported client copy while preserving approved content hash check
        release_body = doc.markdown.replace(
            "DRAFT — REQUIRES HUMAN APPROVAL BEFORE CLIENT RELEASE",
            f"CLIENT_READY ({doc.artifact_version}) — Approved by {approval.reviewer_name} ({approval.reviewer_role})",
        ).replace(
            "DRAFT — REQUIRES HUMAN CONSULTANT APPROVAL BEFORE CLIENT RELEASE",
            f"CLIENT_READY ({doc.artifact_version}) — Approved by {approval.reviewer_name} ({approval.reviewer_role})",
        ).replace(
            "DRAFT — REQUIRES HUMAN APPROVAL BEFORE RELEASE",
            f"CLIENT_READY ({doc.artifact_version}) — Approved by {approval.reviewer_name} ({approval.reviewer_role})",
        )
        attestation = (
            "\n\n---\n"
            "## Release Approval Record\n"
            f"- **Document ID:** `{doc.doc_id}` (`{doc.artifact_version}`)\n"
            f"- **Approval ID:** `{approval.approval_id}`\n"
            f"- **Approved By:** {approval.reviewer_name} ({approval.reviewer_role})\n"
            f"- **Decided At:** {approval.decided_at.isoformat()}\n"
            f"- **Approved Content SHA-256:** `{doc.approved_content_hash}`\n"
        )
        file_path.write_text(release_body + attestation, encoding="utf-8")

        self._append_audit(
            doc_id=doc_id,
            artifact_type=doc.artifact_type,
            artifact_version=doc.artifact_version,
            event_type="EXPORTED_CLIENT_READY",
            actor_name=actor_name,
            actor_role="Release Operator",
            content_hash=doc.content_hash,
            approval_id=approval.approval_id,
            details=json.dumps({"exported_path": str(file_path)}),
        )
        return file_path
