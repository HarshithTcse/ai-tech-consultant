"""Deterministic and Claude-assisted chronological scope comparison for Task 3."""

from __future__ import annotations

import re
from typing import Sequence

from pydantic import BaseModel, Field

from meeting_to_scope.extractor import ConflictRecord
from meeting_to_scope.llm_client import ClaudeClient
from meeting_to_scope.models import (
    Meeting,
    OpenDecision,
    Phase,
    RequirementItem,
    RequirementStatus,
    ScopeChange,
    ScopeChangeType,
    promote_open_requirement,
)
from meeting_to_scope.storage import Task3Storage


_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "should",
        "the",
        "to",
        "with",
        "must",
        "can",
        "will",
    }
)

_OPEN_SIGNAL_RE = re.compile(
    r"(\[\s*open\b|\bto confirm\b|\bundecided\b|\bpending confirmation\b|"
    r"\bnot signed off\b|\bnot decided\b|\bto be decided\b|\bawaiting approval\b)",
    re.IGNORECASE,
)


class MeetingSnapshot(BaseModel):
    """Comparable snapshot of a single meeting's extracted items and open decisions."""

    meeting: Meeting
    requirements: list[RequirementItem] = Field(default_factory=list)
    open_decisions: list[OpenDecision] = Field(default_factory=list)
    conflicts: list[ConflictRecord] = Field(default_factory=list)
    # Optional explicit mapping req_id -> canonical topic key (e.g., "CHG-01", "PLAN_GRACE_PERIOD")
    topic_keys: dict[str, str] = Field(default_factory=dict)


class SemanticMatchPair(BaseModel):
    """Single semantic match proposed by Claude for unmatched requirements."""

    earlier_req_id: str
    later_req_id: str
    relationship: str = Field(description="SAME_TOPIC | CONFLICTING | SUPERSEDED")
    rationale: str


class SemanticMatchResponse(BaseModel):
    """Validated structured response from Claude semantic requirement matcher."""

    matches: list[SemanticMatchPair] = Field(default_factory=list)


class MeetingPairComparison(BaseModel):
    """Comparison output between two consecutive meetings."""

    from_meeting: int = Field(ge=1)
    to_meeting: int = Field(ge=1)
    scope_changes: list[ScopeChange] = Field(default_factory=list)
    conflicts_detected: list[ConflictRecord] = Field(default_factory=list)
    open_decisions: list[OpenDecision] = Field(default_factory=list)


class ChronologicalComparisonResult(BaseModel):
    """Complete chronological scope evolution across 2+ meetings."""

    meeting_numbers: list[int]
    transitions: list[MeetingPairComparison] = Field(default_factory=list)
    all_scope_changes: list[ScopeChange] = Field(default_factory=list)
    latest_requirements: list[RequirementItem] = Field(default_factory=list)
    latest_open_decisions: list[OpenDecision] = Field(default_factory=list)
    conflicts_detected: list[ConflictRecord] = Field(default_factory=list)


class ScopeChangePersistenceSummary(BaseModel):
    """Counts of newly saved vs skipped duplicate ScopeChange rows."""

    saved: int = Field(ge=0)
    skipped: int = Field(ge=0)


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if len(w) > 1 and w not in _STOPWORDS}


def _dedupe_strs(items: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(s.strip() for s in items if s.strip()))


def _canonical_key(req: RequirementItem, snapshot: MeetingSnapshot) -> str | None:
    if req.req_id in snapshot.topic_keys:
        return _norm_text(snapshot.topic_keys[req.req_id])
    return None


def _similarity_score(a: RequirementItem, b: RequirementItem) -> float:
    tokens_a = _tokenize(f"{a.title} {a.description}")
    tokens_b = _tokenize(f"{b.title} {b.description}")
    if not tokens_a or not tokens_b:
        return 0.0
    title_a = _tokenize(a.title)
    title_b = _tokenize(b.title)
    title_jaccard = (
        len(title_a & title_b) / len(title_a | title_b)
        if (title_a | title_b)
        else 0.0
    )
    full_jaccard = len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
    cat_bonus = 0.15 if _norm_text(a.category) == _norm_text(b.category) else 0.0
    return min(1.0, 0.55 * title_jaccard + 0.30 * full_jaccard + cat_bonus)


_SEMANTIC_MATCH_SYSTEM_PROMPT = """You are comparing software requirements from two chronological client meetings.
Identify which unmatched requirement in Meeting B refers to the same functional topic or decision as an unmatched requirement in Meeting A.

Rules:
- Only match items that genuinely address the same topic/feature.
- Mark relationship="CONFLICTING" if Meeting B contradicts Meeting A without resolving an earlier question.
- Mark relationship="SAME_TOPIC" if Meeting B keeps, clarifies, expands, moves phase, or resolves Meeting A.
- Mark relationship="SUPERSEDED" if Meeting B replaces Meeting A's approach.
- Return valid JSON only matching {"matches": [{"earlier_req_id": "...", "later_req_id": "...", "relationship": "SAME_TOPIC", "rationale": "..."}]}."""


def _match_with_claude(
    unmatched_earlier: list[RequirementItem],
    unmatched_later: list[RequirementItem],
    llm_client: ClaudeClient,
) -> dict[str, tuple[str, str]]:
    """Use Claude only for ambiguous unmatched requirements; returns earlier_id -> (later_id, rel)."""
    if not unmatched_earlier or not unmatched_later:
        return {}

    earlier_block = "\n".join(
        f"- {r.req_id} [{r.category} | {r.status.value}]: {r.title} — {r.description}"
        for r in unmatched_earlier
    )
    later_block = "\n".join(
        f"- {r.req_id} [{r.category} | {r.status.value}]: {r.title} — {r.description}"
        for r in unmatched_later
    )
    user_prompt = (
        "Earlier Meeting Unmatched Requirements:\n"
        f"{earlier_block}\n\n"
        "Later Meeting Unmatched Requirements:\n"
        f"{later_block}\n\n"
        "Return JSON matching pairs."
    )
    response = llm_client.create_structured_message(
        system_prompt=_SEMANTIC_MATCH_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=SemanticMatchResponse,
    )

    valid_earlier = {r.req_id for r in unmatched_earlier}
    valid_later = {r.req_id for r in unmatched_later}
    used_later: set[str] = set()
    mapping: dict[str, tuple[str, str]] = {}
    for pair in response.matches:
        if (
            pair.earlier_req_id in valid_earlier
            and pair.later_req_id in valid_later
            and pair.earlier_req_id not in mapping
            and pair.later_req_id not in used_later
        ):
            used_later.add(pair.later_req_id)
            mapping[pair.earlier_req_id] = (pair.later_req_id, pair.relationship.upper())
    return mapping


def _pair_requirements(
    earlier: MeetingSnapshot,
    later: MeetingSnapshot,
    llm_client: ClaudeClient | None,
) -> tuple[
    list[tuple[RequirementItem, RequirementItem, str]],
    list[RequirementItem],
    list[RequirementItem],
]:
    """Deterministically match requirements first, then optionally use Claude on leftovers."""
    earlier_list = list(earlier.requirements)
    later_list = list(later.requirements)
    later_by_id = {r.req_id: r for r in later_list}
    matched_earlier_ids: set[str] = set()
    matched_later_ids: set[str] = set()
    pairs: list[tuple[RequirementItem, RequirementItem, str]] = []

    # 1. Exact req_id match
    for e in earlier_list:
        if e.req_id in later_by_id:
            l = later_by_id[e.req_id]
            matched_earlier_ids.add(e.req_id)
            matched_later_ids.add(l.req_id)
            pairs.append((e, l, "EXACT_ID"))

    # 2. Canonical topic key match (e.g., mapped CHG-01..CHG-05 or domain topic ID)
    earlier_by_canon = {
        key: e
        for e in earlier_list
        if e.req_id not in matched_earlier_ids
        if (key := _canonical_key(e, earlier)) is not None
    }
    for l in later_list:
        if l.req_id in matched_later_ids:
            continue
        key = _canonical_key(l, later)
        if key and key in earlier_by_canon:
            e = earlier_by_canon[key]
            if e.req_id not in matched_earlier_ids:
                matched_earlier_ids.add(e.req_id)
                matched_later_ids.add(l.req_id)
                pairs.append((e, l, "TOPIC_KEY"))

    # 3. Exact normalized (category, title) or exact normalized title
    for e in earlier_list:
        if e.req_id in matched_earlier_ids:
            continue
        for l in later_list:
            if l.req_id in matched_later_ids:
                continue
            if _norm_text(e.title) == _norm_text(l.title):
                matched_earlier_ids.add(e.req_id)
                matched_later_ids.add(l.req_id)
                pairs.append((e, l, "EXACT_TITLE"))
                break

    # 4. Deterministic semantic token similarity
    scored_candidates: list[tuple[float, RequirementItem, RequirementItem]] = []
    for e in earlier_list:
        if e.req_id in matched_earlier_ids:
            continue
        for l in later_list:
            if l.req_id in matched_later_ids:
                continue
            score = _similarity_score(e, l)
            if score >= 0.55:
                scored_candidates.append((score, e, l))

    scored_candidates.sort(key=lambda item: item[0], reverse=True)
    for score, e, l in scored_candidates:
        if e.req_id not in matched_earlier_ids and l.req_id not in matched_later_ids:
            matched_earlier_ids.add(e.req_id)
            matched_later_ids.add(l.req_id)
            pairs.append((e, l, f"TOKEN_SIM:{score:.2f}"))

    # 5. Optional Claude semantic matching on remaining ambiguous pairs
    remaining_e = [e for e in earlier_list if e.req_id not in matched_earlier_ids]
    remaining_l = [l for l in later_list if l.req_id not in matched_later_ids]
    if llm_client is not None and remaining_e and remaining_l:
        claude_matches = _match_with_claude(remaining_e, remaining_l, llm_client)
        rem_l_by_id = {l.req_id: l for l in remaining_l}
        for e in remaining_e:
            if e.req_id in claude_matches:
                l_id, rel = claude_matches[e.req_id]
                l = rem_l_by_id[l_id]
                matched_earlier_ids.add(e.req_id)
                matched_later_ids.add(l.req_id)
                pairs.append((e, l, f"CLAUDE:{rel}"))

    unmatched_earlier = [e for e in earlier_list if e.req_id not in matched_earlier_ids]
    unmatched_later = [l for l in later_list if l.req_id not in matched_later_ids]
    return pairs, unmatched_earlier, unmatched_later


def _has_conflict_markers(item: RequirementItem, conflicts: Sequence[ConflictRecord]) -> bool:
    if "conflicting statement" in item.evidence.lower():
        return True
    if item.uncertainty_note and "conflict" in item.uncertainty_note.lower():
        return True
    title_norm = _norm_text(item.title)
    return any(
        _norm_text(c.topic) in title_norm or title_norm in _norm_text(c.topic)
        for c in conflicts
    )


def _cannot_silently_confirm(item: RequirementItem) -> bool:
    if item.status == RequirementStatus.OPEN:
        return True
    if _OPEN_SIGNAL_RE.search(item.evidence):
        return True
    if item.uncertainty_note and _OPEN_SIGNAL_RE.search(item.uncertainty_note):
        return True
    return False


def _choose_change_id(
    e: RequirementItem | None,
    l: RequirementItem | None,
    earlier: MeetingSnapshot,
    later: MeetingSnapshot,
    seq: int,
) -> str:
    m_from = earlier.meeting.meeting_number
    m_to = later.meeting.meeting_number
    for item, snap in ((l, later), (e, earlier)):
        if item is not None and item.req_id in snap.topic_keys:
            canon = snap.topic_keys[item.req_id].strip()
            if canon.upper().startswith("CHG-"):
                return f"{canon.upper()}-M{m_from}M{m_to}"
    return f"CHG-M{m_from}M{m_to}-{seq:03d}"


def compare_meetings(
    earlier: MeetingSnapshot,
    later: MeetingSnapshot,
    *,
    llm_client: ClaudeClient | None = None,
    treat_missing_as_removed: bool = True,
) -> MeetingPairComparison:
    """Compare two meeting snapshots and produce evidenced ScopeChange records."""
    m_from = earlier.meeting.meeting_number
    m_to = later.meeting.meeting_number
    if m_to < m_from:
        raise ValueError(
            f"Meetings must be compared chronologically (got {m_from} -> {m_to})."
        )

    pairs, unmatched_earlier, unmatched_later = _pair_requirements(
        earlier, later, llm_client=llm_client
    )

    changes: list[ScopeChange] = []
    conflicts_out: list[ConflictRecord] = list(later.conflicts)
    seen_change_ids: set[str] = set()
    seq = 0

    def next_change_id(e: RequirementItem | None, l: RequirementItem | None) -> str:
        nonlocal seq
        seq += 1
        candidate = _choose_change_id(e, l, earlier, later, seq)
        if candidate in seen_change_ids:
            candidate = f"{candidate}-M{m_from}M{m_to}-{seq:03d}"
        seen_change_ids.add(candidate)
        return candidate

    for e, l, match_method in pairs:
        combined_refs = _dedupe_strs([*e.meeting_refs, *l.meeting_refs])
        is_conflict = (
            match_method == "CLAUDE:CONFLICTING"
            or _has_conflict_markers(e, earlier.conflicts)
            or _has_conflict_markers(l, later.conflicts)
            or (
                e.status == RequirementStatus.CONFIRMED
                and l.status == RequirementStatus.OPEN
            )
        )

        if l.status == RequirementStatus.EXCLUDED:
            changes.append(
                ScopeChange(
                    change_id=next_change_id(e, l),
                    topic=l.title,
                    change_type=ScopeChangeType.REMOVED,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary=f"[{e.status.value}] {e.description} (Evidence: {e.evidence})",
                    updated_summary=f"[EXCLUDED] {l.description} (Evidence: {l.evidence})",
                    agreed_direction=f"Removed/excluded in Meeting {m_to}.",
                    phase=l.phase,
                    status=RequirementStatus.EXCLUDED,
                    affected_modules=[l.category],
                    open_questions=[],
                    meeting_refs=combined_refs,
                )
            )
            continue

        if is_conflict:
            open_q = l.uncertainty_note or f"Resolve conflict between Meeting {m_from} and Meeting {m_to} for '{l.title}'."
            conflicts_out.append(
                ConflictRecord(
                    topic=l.title,
                    statement_a=e.evidence,
                    statement_b=l.evidence,
                    notes=f"Conflicting statements across Meeting {m_from} and Meeting {m_to}; held OPEN.",
                    meeting_refs=combined_refs,
                )
            )
            changes.append(
                ScopeChange(
                    change_id=next_change_id(e, l),
                    topic=l.title,
                    change_type=ScopeChangeType.OPEN,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary=f"[{e.status.value}] {e.description} (Evidence: {e.evidence})",
                    updated_summary=f"[OPEN - CONFLICT] {l.description} (Evidence: {l.evidence})",
                    agreed_direction=(
                        f"Held OPEN due to conflicting or unconfirmed statements between Meeting {m_from} and Meeting {m_to}."
                    ),
                    phase=l.phase,
                    status=RequirementStatus.OPEN,
                    affected_modules=_dedupe_strs([e.category, l.category]),
                    open_questions=[open_q],
                    meeting_refs=combined_refs,
                )
            )
            continue

        # Safety: never silently convert OPEN into CONFIRMED without clean explicit later evidence.
        if _cannot_silently_confirm(l):
            change_type = ScopeChangeType.OPEN
            if e.status == RequirementStatus.OPEN and e.phase == l.phase:
                agreed_dir = (
                    f"Remains OPEN as of Meeting {m_to}: {l.uncertainty_note or l.evidence}"
                )
            elif e.phase != l.phase:
                change_type = ScopeChangeType.MODIFIED
                agreed_dir = (
                    f"Phase shifted {e.phase.value} -> {l.phase.value} in Meeting {m_to} while remaining OPEN: "
                    f"{l.uncertainty_note or l.evidence}"
                )
            else:
                agreed_dir = (
                    f"Held OPEN as of Meeting {m_to}: {l.uncertainty_note or l.evidence}"
                )
            changes.append(
                ScopeChange(
                    change_id=next_change_id(e, l),
                    topic=l.title,
                    change_type=change_type,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary=f"[{e.status.value}] {e.description} (Evidence: {e.evidence})",
                    updated_summary=f"[OPEN] {l.description} (Evidence: {l.evidence})",
                    agreed_direction=agreed_dir,
                    phase=l.phase,
                    status=RequirementStatus.OPEN,
                    affected_modules=_dedupe_strs([e.category, l.category]),
                    open_questions=[l.uncertainty_note or f"Confirm decision for {l.title}."],
                    meeting_refs=combined_refs,
                )
            )
            continue

        # Here l.status == CONFIRMED with clean non-OPEN evidence.
        # Validate promotion via models.promote_open_requirement if e was OPEN.
        if e.status == RequirementStatus.OPEN:
            promoted = promote_open_requirement(
                e,
                confirmation_ref=l.meeting_refs[-1],
                confirmed_evidence=l.evidence,
                priority=l.priority,
                confidence=l.confidence,
            )
            changes.append(
                ScopeChange(
                    change_id=next_change_id(e, l),
                    topic=l.title,
                    change_type=ScopeChangeType.MODIFIED,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary=f"[OPEN] {e.description} (Evidence: {e.evidence})",
                    updated_summary=f"[CONFIRMED] {l.description} (Evidence: {promoted.evidence})",
                    agreed_direction=(
                        f"Resolved and confirmed in Meeting {m_to} (latest explicit client decision): {l.description}"
                    ),
                    phase=l.phase,
                    status=RequirementStatus.CONFIRMED,
                    affected_modules=_dedupe_strs([e.category, l.category]),
                    open_questions=[],
                    meeting_refs=combined_refs,
                )
            )
            continue

        # Both earlier and later are CONFIRMED
        changed_materially = (
            e.phase != l.phase
            or _norm_text(e.description) != _norm_text(l.description)
            or _norm_text(e.category) != _norm_text(l.category)
        )
        if changed_materially:
            phase_note = (
                f" Phase changed {e.phase.value} -> {l.phase.value}."
                if e.phase != l.phase
                else ""
            )
            changes.append(
                ScopeChange(
                    change_id=next_change_id(e, l),
                    topic=l.title,
                    change_type=ScopeChangeType.MODIFIED,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary=f"[{e.phase.value}] {e.description} (Evidence: {e.evidence})",
                    updated_summary=f"[{l.phase.value}] {l.description} (Evidence: {l.evidence})",
                    agreed_direction=(
                        f"Updated in Meeting {m_to} (latest explicit decision takes priority).{phase_note}"
                    ),
                    phase=l.phase,
                    status=RequirementStatus.CONFIRMED,
                    affected_modules=_dedupe_strs([e.category, l.category]),
                    open_questions=[],
                    meeting_refs=combined_refs,
                )
            )
        else:
            changes.append(
                ScopeChange(
                    change_id=next_change_id(e, l),
                    topic=l.title,
                    change_type=ScopeChangeType.UNCHANGED,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary=f"{e.description} (Evidence: {e.evidence})",
                    updated_summary=f"{l.description} (Evidence: {l.evidence})",
                    agreed_direction=f"Unchanged and reaffirmed in Meeting {m_to}.",
                    phase=l.phase,
                    status=RequirementStatus.CONFIRMED,
                    affected_modules=[l.category],
                    open_questions=[],
                    meeting_refs=combined_refs,
                )
            )

    # Unmatched later requirements -> NEW (or REMOVED if explicitly EXCLUDED)
    for l in unmatched_later:
        if l.status == RequirementStatus.EXCLUDED:
            changes.append(
                ScopeChange(
                    change_id=next_change_id(None, l),
                    topic=l.title,
                    change_type=ScopeChangeType.REMOVED,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary="Not included in prior baseline.",
                    updated_summary=f"[EXCLUDED] {l.description} (Evidence: {l.evidence})",
                    agreed_direction=f"Explicitly excluded in Meeting {m_to}.",
                    phase=l.phase,
                    status=RequirementStatus.EXCLUDED,
                    affected_modules=[l.category],
                    open_questions=[],
                    meeting_refs=list(l.meeting_refs),
                )
            )
            continue

        is_open = _cannot_silently_confirm(l)
        changes.append(
            ScopeChange(
                change_id=next_change_id(None, l),
                topic=l.title,
                change_type=ScopeChangeType.NEW,
                from_meeting=m_from,
                to_meeting=m_to,
                original_summary=f"Not present in Meeting {m_from}.",
                updated_summary=f"[{l.status.value}] {l.description} (Evidence: {l.evidence})",
                agreed_direction=(
                    f"New requirement introduced in Meeting {m_to}; status={RequirementStatus.OPEN.value if is_open else RequirementStatus.CONFIRMED.value}."
                ),
                phase=l.phase,
                status=RequirementStatus.OPEN if is_open else RequirementStatus.CONFIRMED,
                affected_modules=[l.category],
                open_questions=[l.uncertainty_note or f"Confirm {l.title}."] if is_open else [],
                meeting_refs=list(l.meeting_refs),
            )
        )

    # Unmatched earlier requirements -> REMOVED (unless snapshot omits carry-forward intentionally)
    if treat_missing_as_removed:
        for e in unmatched_earlier:
            changes.append(
                ScopeChange(
                    change_id=next_change_id(e, None),
                    topic=e.title,
                    change_type=ScopeChangeType.REMOVED,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary=f"[{e.status.value}] {e.description} (Evidence: {e.evidence})",
                    updated_summary=f"Absent / removed in Meeting {m_to}.",
                    agreed_direction=f"Removed or no longer present as of Meeting {m_to}.",
                    phase=e.phase,
                    status=RequirementStatus.EXCLUDED,
                    affected_modules=[e.category],
                    open_questions=[],
                    meeting_refs=list(e.meeting_refs),
                )
            )

    # Also track explicit OpenDecisions present in later meeting snapshot
    tracked_open_topics = {_norm_text(c.topic) for c in changes if c.status == RequirementStatus.OPEN}
    for dec in later.open_decisions:
        if _norm_text(dec.topic) not in tracked_open_topics:
            changes.append(
                ScopeChange(
                    change_id=f"OPEN-M{m_to}-{dec.open_id}",
                    topic=dec.topic,
                    change_type=ScopeChangeType.OPEN,
                    from_meeting=m_from,
                    to_meeting=m_to,
                    original_summary=dec.current_status_note,
                    updated_summary=f"[OPEN] {dec.question}",
                    agreed_direction=f"Remains OPEN as of Meeting {m_to}: {dec.current_status_note}",
                    phase=dec.phase,
                    status=RequirementStatus.OPEN,
                    affected_modules=list(dec.blocking_modules) or ["General"],
                    open_questions=[dec.question],
                    meeting_refs=list(dec.meeting_refs),
                )
            )

    return MeetingPairComparison(
        from_meeting=m_from,
        to_meeting=m_to,
        scope_changes=changes,
        conflicts_detected=conflicts_out,
        open_decisions=list(later.open_decisions),
    )


def compare_meetings_chronologically(
    snapshots: Sequence[MeetingSnapshot],
    *,
    llm_client: ClaudeClient | None = None,
    treat_missing_as_removed: bool = True,
) -> ChronologicalComparisonResult:
    """Compare two or more meetings in chronological order and resolve cumulative baseline."""
    if len(snapshots) < 2:
        raise ValueError("At least two meeting snapshots are required for chronological comparison.")

    ordered = sorted(snapshots, key=lambda s: s.meeting.meeting_number)
    transitions: list[MeetingPairComparison] = []
    all_changes: list[ScopeChange] = []
    all_conflicts: list[ConflictRecord] = []

    for prev_snap, next_snap in zip(ordered, ordered[1:]):
        pair_result = compare_meetings(
            prev_snap,
            next_snap,
            llm_client=llm_client,
            treat_missing_as_removed=treat_missing_as_removed,
        )
        transitions.append(pair_result)
        all_changes.extend(pair_result.scope_changes)
        all_conflicts.extend(pair_result.conflicts_detected)

    # Latest snapshot determines surviving baseline (latest explicit decisions prioritized),
    # while checking no earlier OPEN decision was silently converted without confirmation.
    latest_snap = ordered[-1]
    latest_requirements: list[RequirementItem] = []
    for req in latest_snap.requirements:
        if req.status != RequirementStatus.EXCLUDED:
            latest_requirements.append(req)

    return ChronologicalComparisonResult(
        meeting_numbers=[s.meeting.meeting_number for s in ordered],
        transitions=transitions,
        all_scope_changes=all_changes,
        latest_requirements=latest_requirements,
        latest_open_decisions=list(latest_snap.open_decisions),
        conflicts_detected=all_conflicts,
    )


def save_scope_changes(
    storage: Task3Storage,
    changes: Sequence[ScopeChange],
) -> ScopeChangePersistenceSummary:
    """Persist ScopeChange items idempotently to Task3Storage."""
    existing_ids = {c.change_id for c in storage.list_scope_changes()}
    saved = 0
    skipped = 0
    for change in changes:
        if change.change_id in existing_ids:
            skipped += 1
            continue
        storage.insert_scope_change(change)
        existing_ids.add(change.change_id)
        saved += 1
    return ScopeChangePersistenceSummary(saved=saved, skipped=skipped)
