"""Isolated SQLite persistence and repositories for Task 3."""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Iterator

from meeting_to_scope.models import (
    ApprovalRecord,
    DeveloperTask,
    KnowledgeCheck,
    KnowledgeCitation,
    Meeting,
    OpenDecision,
    Phase,
    RequirementItem,
    RequirementStatus,
    ScopeChange,
)


class DatabaseError(Exception):
    """Raised on SQLite connection, schema, or query failures."""


class DuplicateRecordError(DatabaseError):
    """Raised when attempting to insert a record whose primary or unique key exists."""


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meetings (
    meeting_id TEXT PRIMARY KEY,
    meeting_number INTEGER NOT NULL UNIQUE,
    title TEXT NOT NULL,
    source_file TEXT NOT NULL,
    held_at TEXT,
    participants_json TEXT NOT NULL,
    raw_summary TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS requirements (
    req_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    evidence TEXT NOT NULL,
    req_type TEXT NOT NULL,
    category TEXT NOT NULL,
    phase TEXT NOT NULL,
    status TEXT NOT NULL,
    priority TEXT NOT NULL,
    meeting_refs_json TEXT NOT NULL,
    estimated_hours_min REAL,
    estimated_hours_max REAL,
    confidence REAL NOT NULL,
    uncertainty_note TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_requirements_phase_status ON requirements(phase, status);

CREATE TABLE IF NOT EXISTS open_decisions (
    open_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    question TEXT NOT NULL,
    current_status_note TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status = 'OPEN'),
    phase TEXT NOT NULL,
    blocking_modules_json TEXT NOT NULL,
    meeting_refs_json TEXT NOT NULL,
    uncertainty_note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scope_changes (
    change_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    change_type TEXT NOT NULL,
    from_meeting INTEGER NOT NULL,
    to_meeting INTEGER NOT NULL,
    original_summary TEXT NOT NULL,
    updated_summary TEXT NOT NULL,
    agreed_direction TEXT NOT NULL,
    phase TEXT NOT NULL,
    status TEXT NOT NULL,
    affected_modules_json TEXT NOT NULL,
    open_questions_json TEXT NOT NULL,
    estimated_hours_min REAL,
    estimated_hours_max REAL,
    meeting_refs_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_checks (
    check_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    linked_req_ids_json TEXT NOT NULL,
    status TEXT NOT NULL,
    answer TEXT,
    abstained INTEGER NOT NULL,
    abstention_reason TEXT,
    answer_confidence TEXT,
    citations_json TEXT NOT NULL,
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS developer_tasks (
    task_id TEXT PRIMARY KEY,
    module TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    phase TEXT NOT NULL,
    implementation_mode TEXT NOT NULL,
    linked_req_ids_json TEXT NOT NULL,
    linked_open_ids_json TEXT NOT NULL,
    kb_check_ids_json TEXT NOT NULL,
    dependencies_json TEXT NOT NULL,
    estimated_hours_min REAL NOT NULL,
    estimated_hours_max REAL NOT NULL,
    estimate_is_preliminary INTEGER NOT NULL,
    confidence REAL NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_developer_tasks_phase ON developer_tasks(phase);

CREATE TABLE IF NOT EXISTS approval_records (
    approval_id TEXT PRIMARY KEY,
    artifact_type TEXT NOT NULL,
    artifact_version TEXT NOT NULL,
    decision TEXT NOT NULL,
    reviewer_name TEXT NOT NULL,
    reviewer_role TEXT NOT NULL,
    notes TEXT,
    open_items_acknowledged_json TEXT NOT NULL,
    decided_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approval_records_artifact ON approval_records(artifact_type, decided_at DESC);
"""


class Task3Storage:
    """Isolated SQLite storage manager and typed repository methods for Task 3."""

    def __init__(self, db_path: Path | str) -> None:
        if isinstance(db_path, str):
            raw = db_path.strip()
            self._is_memory = raw == ":memory:"
            self.db_path: Path | str = raw if self._is_memory else Path(raw).resolve()
        else:
            self._is_memory = False
            self.db_path = db_path.resolve()

        if not self._is_memory and isinstance(self.db_path, Path):
            if self.db_path.name.lower() == "knowledge_brain.db":
                raise DatabaseError("Refusing to access Task 1 knowledge_brain.db")
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._conn = self._connect()
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        try:
            target = ":memory:" if self._is_memory else str(self.db_path)
            conn = sqlite3.connect(target, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            if not self._is_memory:
                conn.execute("PRAGMA journal_mode = WAL;")
            return conn
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to connect to SQLite database: {exc}") from exc

    def init_schema(self) -> None:
        try:
            self._conn.executescript(_SCHEMA_SQL)
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to initialize Task 3 schema: {exc}") from exc

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Execute statements atomically; roll back automatically on error."""
        try:
            self._conn.execute("BEGIN;")
            yield self._conn
            if self._conn.in_transaction:
                self._conn.execute("COMMIT;")
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK;")
            raise

    def list_tables(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        return [str(r["name"]) for r in rows]

    def close(self) -> None:
        self._conn.close()

    # ---- Meetings ----
    def insert_meeting(self, meeting: Meeting) -> Meeting:
        try:
            with self.transaction():
                self._conn.execute(
                    """
                    INSERT INTO meetings (
                        meeting_id, meeting_number, title, source_file,
                        held_at, participants_json, raw_summary, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        meeting.meeting_id,
                        meeting.meeting_number,
                        meeting.title,
                        meeting.source_file,
                        meeting.held_at.isoformat() if meeting.held_at else None,
                        json.dumps(meeting.participants),
                        meeting.raw_summary,
                        meeting.created_at.isoformat(),
                    ),
                )
            return meeting
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"Duplicate meeting record: {exc}") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database error inserting meeting: {exc}") from exc

    def get_meeting(self, meeting_id: str) -> Meeting | None:
        row = self._conn.execute(
            "SELECT * FROM meetings WHERE meeting_id = ?", (meeting_id,)
        ).fetchone()
        if row is None:
            return None
        return Meeting(
            meeting_id=row["meeting_id"],
            meeting_number=row["meeting_number"],
            title=row["title"],
            source_file=row["source_file"],
            held_at=row["held_at"],
            participants=json.loads(row["participants_json"]),
            raw_summary=row["raw_summary"],
            created_at=row["created_at"],
        )

    def list_meetings(self) -> list[Meeting]:
        rows = self._conn.execute(
            "SELECT * FROM meetings ORDER BY meeting_number ASC"
        ).fetchall()
        return [
            Meeting(
                meeting_id=r["meeting_id"],
                meeting_number=r["meeting_number"],
                title=r["title"],
                source_file=r["source_file"],
                held_at=r["held_at"],
                participants=json.loads(r["participants_json"]),
                raw_summary=r["raw_summary"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # ---- Requirements ----
    def insert_requirement(self, item: RequirementItem) -> RequirementItem:
        try:
            with self.transaction():
                self._conn.execute(
                    """
                    INSERT INTO requirements (
                        req_id, title, description, evidence, req_type, category,
                        phase, status, priority, meeting_refs_json,
                        estimated_hours_min, estimated_hours_max, confidence,
                        uncertainty_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.req_id,
                        item.title,
                        item.description,
                        item.evidence,
                        item.req_type.value,
                        item.category,
                        item.phase.value,
                        item.status.value,
                        item.priority.value,
                        json.dumps(item.meeting_refs),
                        item.estimated_hours_min,
                        item.estimated_hours_max,
                        item.confidence,
                        item.uncertainty_note,
                        item.created_at.isoformat(),
                    ),
                )
            return item
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"Duplicate requirement ID '{item.req_id}': {exc}") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database error inserting requirement: {exc}") from exc

    def get_requirement(self, req_id: str) -> RequirementItem | None:
        row = self._conn.execute(
            "SELECT * FROM requirements WHERE req_id = ?", (req_id,)
        ).fetchone()
        return self._row_to_requirement(row) if row is not None else None

    def list_requirements(
        self,
        *,
        phase: Phase | None = None,
        status: RequirementStatus | None = None,
    ) -> list[RequirementItem]:
        clauses: list[str] = []
        params: list[str] = []
        if phase is not None:
            clauses.append("phase = ?")
            params.append(phase.value)
        if status is not None:
            clauses.append("status = ?")
            params.append(status.value)

        sql = "SELECT * FROM requirements"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY req_id ASC"
        rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_requirement(r) for r in rows]

    @staticmethod
    def _row_to_requirement(row: sqlite3.Row) -> RequirementItem:
        return RequirementItem(
            req_id=row["req_id"],
            title=row["title"],
            description=row["description"],
            evidence=row["evidence"],
            req_type=row["req_type"],
            category=row["category"],
            phase=row["phase"],
            status=row["status"],
            priority=row["priority"],
            meeting_refs=json.loads(row["meeting_refs_json"]),
            estimated_hours_min=row["estimated_hours_min"],
            estimated_hours_max=row["estimated_hours_max"],
            confidence=row["confidence"],
            uncertainty_note=row["uncertainty_note"],
            created_at=row["created_at"],
        )

    # ---- Open Decisions ----
    def insert_open_decision(self, item: OpenDecision) -> OpenDecision:
        try:
            with self.transaction():
                self._conn.execute(
                    """
                    INSERT INTO open_decisions (
                        open_id, topic, question, current_status_note, status,
                        phase, blocking_modules_json, meeting_refs_json,
                        uncertainty_note, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.open_id,
                        item.topic,
                        item.question,
                        item.current_status_note,
                        item.status.value,
                        item.phase.value,
                        json.dumps(item.blocking_modules),
                        json.dumps(item.meeting_refs),
                        item.uncertainty_note,
                        item.created_at.isoformat(),
                    ),
                )
            return item
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"Duplicate open decision '{item.open_id}': {exc}") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database error inserting open decision: {exc}") from exc

    def list_open_decisions(self) -> list[OpenDecision]:
        rows = self._conn.execute(
            "SELECT * FROM open_decisions ORDER BY open_id ASC"
        ).fetchall()
        return [
            OpenDecision(
                open_id=r["open_id"],
                topic=r["topic"],
                question=r["question"],
                current_status_note=r["current_status_note"],
                status=r["status"],
                phase=r["phase"],
                blocking_modules=json.loads(r["blocking_modules_json"]),
                meeting_refs=json.loads(r["meeting_refs_json"]),
                uncertainty_note=r["uncertainty_note"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # ---- Scope Changes ----
    def insert_scope_change(self, change: ScopeChange) -> ScopeChange:
        try:
            with self.transaction():
                self._conn.execute(
                    """
                    INSERT INTO scope_changes (
                        change_id, topic, change_type, from_meeting, to_meeting,
                        original_summary, updated_summary, agreed_direction,
                        phase, status, affected_modules_json, open_questions_json,
                        estimated_hours_min, estimated_hours_max, meeting_refs_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        change.change_id,
                        change.topic,
                        change.change_type.value,
                        change.from_meeting,
                        change.to_meeting,
                        change.original_summary,
                        change.updated_summary,
                        change.agreed_direction,
                        change.phase.value,
                        change.status.value,
                        json.dumps(change.affected_modules),
                        json.dumps(change.open_questions),
                        change.estimated_hours_min,
                        change.estimated_hours_max,
                        json.dumps(change.meeting_refs),
                        change.created_at.isoformat(),
                    ),
                )
            return change
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"Duplicate scope change '{change.change_id}': {exc}") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database error inserting scope change: {exc}") from exc

    def list_scope_changes(self) -> list[ScopeChange]:
        rows = self._conn.execute(
            "SELECT * FROM scope_changes ORDER BY change_id ASC"
        ).fetchall()
        return [
            ScopeChange(
                change_id=r["change_id"],
                topic=r["topic"],
                change_type=r["change_type"],
                from_meeting=r["from_meeting"],
                to_meeting=r["to_meeting"],
                original_summary=r["original_summary"],
                updated_summary=r["updated_summary"],
                agreed_direction=r["agreed_direction"],
                phase=r["phase"],
                status=r["status"],
                affected_modules=json.loads(r["affected_modules_json"]),
                open_questions=json.loads(r["open_questions_json"]),
                estimated_hours_min=r["estimated_hours_min"],
                estimated_hours_max=r["estimated_hours_max"],
                meeting_refs=json.loads(r["meeting_refs_json"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # ---- Knowledge Checks ----
    def insert_knowledge_check(self, check: KnowledgeCheck) -> KnowledgeCheck:
        try:
            with self.transaction():
                self._conn.execute(
                    """
                    INSERT INTO knowledge_checks (
                        check_id, question, linked_req_ids_json, status, answer,
                        abstained, abstention_reason, answer_confidence,
                        citations_json, checked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        check.check_id,
                        check.question,
                        json.dumps(check.linked_req_ids),
                        check.status.value,
                        check.answer,
                        1 if check.abstained else 0,
                        check.abstention_reason,
                        check.answer_confidence,
                        json.dumps([c.model_dump() for c in check.citations]),
                        check.checked_at.isoformat(),
                    ),
                )
            return check
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"Duplicate knowledge check '{check.check_id}': {exc}") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database error inserting knowledge check: {exc}") from exc

    def list_knowledge_checks(self) -> list[KnowledgeCheck]:
        rows = self._conn.execute(
            "SELECT * FROM knowledge_checks ORDER BY check_id ASC"
        ).fetchall()
        return [
            KnowledgeCheck(
                check_id=r["check_id"],
                question=r["question"],
                linked_req_ids=json.loads(r["linked_req_ids_json"]),
                status=r["status"],
                answer=r["answer"],
                abstained=bool(r["abstained"]),
                abstention_reason=r["abstention_reason"],
                answer_confidence=r["answer_confidence"],
                citations=[
                    KnowledgeCitation.model_validate(c)
                    for c in json.loads(r["citations_json"])
                ],
                checked_at=r["checked_at"],
            )
            for r in rows
        ]

    # ---- Developer Tasks ----
    def insert_developer_task(self, task: DeveloperTask) -> DeveloperTask:
        try:
            with self.transaction():
                self._conn.execute(
                    """
                    INSERT INTO developer_tasks (
                        task_id, module, title, description, phase, implementation_mode,
                        linked_req_ids_json, linked_open_ids_json, kb_check_ids_json,
                        dependencies_json, estimated_hours_min, estimated_hours_max,
                        estimate_is_preliminary, confidence, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        task.task_id,
                        task.module,
                        task.title,
                        task.description,
                        task.phase.value,
                        task.implementation_mode.value,
                        json.dumps(task.linked_req_ids),
                        json.dumps(task.linked_open_ids),
                        json.dumps(task.kb_check_ids),
                        json.dumps(task.dependencies),
                        task.estimated_hours_min,
                        task.estimated_hours_max,
                        1 if task.estimate_is_preliminary else 0,
                        task.confidence,
                        task.created_at.isoformat(),
                    ),
                )
            return task
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"Duplicate developer task '{task.task_id}': {exc}") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database error inserting developer task: {exc}") from exc

    def list_developer_tasks(self, *, phase: Phase | None = None) -> list[DeveloperTask]:
        sql = "SELECT * FROM developer_tasks"
        params: list[str] = []
        if phase is not None:
            sql += " WHERE phase = ?"
            params.append(phase.value)
        sql += " ORDER BY task_id ASC"
        rows = self._conn.execute(sql, params).fetchall()
        return [
            DeveloperTask(
                task_id=r["task_id"],
                module=r["module"],
                title=r["title"],
                description=r["description"],
                phase=r["phase"],
                implementation_mode=r["implementation_mode"],
                linked_req_ids=json.loads(r["linked_req_ids_json"]),
                linked_open_ids=json.loads(r["linked_open_ids_json"]),
                kb_check_ids=json.loads(r["kb_check_ids_json"]),
                dependencies=json.loads(r["dependencies_json"]),
                estimated_hours_min=r["estimated_hours_min"],
                estimated_hours_max=r["estimated_hours_max"],
                estimate_is_preliminary=bool(r["estimate_is_preliminary"]),
                confidence=r["confidence"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # ---- Approval Records ----
    def insert_approval_record(self, approval: ApprovalRecord) -> ApprovalRecord:
        try:
            with self.transaction():
                self._conn.execute(
                    """
                    INSERT INTO approval_records (
                        approval_id, artifact_type, artifact_version, decision,
                        reviewer_name, reviewer_role, notes,
                        open_items_acknowledged_json, decided_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        approval.approval_id,
                        approval.artifact_type.value,
                        approval.artifact_version,
                        approval.decision.value,
                        approval.reviewer_name,
                        approval.reviewer_role,
                        approval.notes,
                        json.dumps(approval.open_items_acknowledged),
                        approval.decided_at.isoformat(),
                    ),
                )
            return approval
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"Duplicate approval record '{approval.approval_id}': {exc}") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(f"Database error inserting approval record: {exc}") from exc

    def list_approval_records(self) -> list[ApprovalRecord]:
        rows = self._conn.execute(
            "SELECT * FROM approval_records ORDER BY decided_at DESC, rowid DESC"
        ).fetchall()
        return [
            ApprovalRecord(
                approval_id=r["approval_id"],
                artifact_type=r["artifact_type"],
                artifact_version=r["artifact_version"],
                decision=r["decision"],
                reviewer_name=r["reviewer_name"],
                reviewer_role=r["reviewer_role"],
                notes=r["notes"],
                open_items_acknowledged=json.loads(r["open_items_acknowledged_json"]),
                decided_at=r["decided_at"],
            )
            for r in rows
        ]
