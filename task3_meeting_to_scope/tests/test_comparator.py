"""Offline unit and real-meeting-fixture tests for Stage 3 scope comparator."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

_TASK3_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = str(_TASK3_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from meeting_to_scope.comparator import (
    MeetingSnapshot,
    compare_meetings,
    compare_meetings_chronologically,
    save_scope_changes,
)
from meeting_to_scope.config import Settings
from meeting_to_scope.llm_client import ClaudeClient
from meeting_to_scope.models import (
    Meeting,
    OpenDecision,
    Phase,
    RequirementItem,
    RequirementPriority,
    RequirementStatus,
    ScopeChangeType,
)
from meeting_to_scope.storage import Task3Storage


def _meeting(num: int, title: str | None = None) -> Meeting:
    return Meeting(
        meeting_id=f"MTG-{num:03d}",
        meeting_number=num,
        title=title or f"Meeting {num}",
        source_file=f"meeting_{num}.pdf",
    )


def _req(
    req_id: str,
    title: str,
    description: str,
    evidence: str,
    *,
    category: str = "Core",
    phase: Phase = Phase.PHASE_1,
    status: RequirementStatus = RequirementStatus.CONFIRMED,
    priority: RequirementPriority = RequirementPriority.P1,
    ref: str = "Meeting 1, p. 1",
    uncertainty_note: str | None = None,
) -> RequirementItem:
    return RequirementItem(
        req_id=req_id,
        title=title,
        description=description,
        evidence=evidence,
        category=category,
        phase=phase,
        status=status,
        priority=priority,
        meeting_refs=[ref],
        uncertainty_note=uncertainty_note,
    )


class _FakeClaudeSDK:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.calls: list[dict[str, Any]] = []
        self._payload = payload

    @property
    def messages(self) -> "_FakeClaudeSDK":
        return self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=json.dumps(self._payload))]
        )


def test_comparator_classifies_unchanged_new_modified_removed_and_open() -> None:
    snap_1 = MeetingSnapshot(
        meeting=_meeting(1),
        requirements=[
            _req(
                "R1",
                "Member login",
                "Members log in with email and password.",
                "Members should register and log in.",
                ref="Meeting 1, p. 2",
            ),
            _req(
                "R2",
                "Profile editing",
                "Members edit their own profile directly.",
                "Members update their own details.",
                ref="Meeting 1, p. 2",
            ),
            _req(
                "R3",
                "Public business comparison matrix",
                "Side-by-side comparison widget for visitors.",
                "Discussed comparison feature in Meeting 1.",
                ref="Meeting 1, p. 6",
            ),
            _req(
                "R4",
                "Plan pricing",
                "Set Basic and Premium prices.",
                "Prices remain [OPEN / To Confirm].",
                status=RequirementStatus.OPEN,
                priority=RequirementPriority.TBD,
                ref="Meeting 1, p. 14",
            ),
        ],
    )
    snap_2 = MeetingSnapshot(
        meeting=_meeting(2),
        requirements=[
            _req(
                "R1",
                "Member login",
                "Members log in with email and password.",
                "Login confirmed unchanged.",
                ref="Meeting 2, p. 1",
            ),
            _req(
                "R2",
                "Profile editing",
                "Minor updates self-service; business name/phone/address require admin review.",
                "Secretary requested admin approval on critical edits.",
                ref="Meeting 2, p. 2",
            ),
            _req(
                "R4",
                "Plan pricing",
                "Committee still debating Basic and Premium rates.",
                "Keep pricing open for now [OPEN / To Confirm].",
                status=RequirementStatus.OPEN,
                priority=RequirementPriority.TBD,
                ref="Meeting 2, p. 2",
            ),
            _req(
                "R5",
                "Premium homepage spotlight",
                "Show Premium businesses in homepage featured carousel.",
                "Added homepage featured spotlight for Premium members.",
                ref="Meeting 2, p. 2",
            ),
        ],
    )

    pair = compare_meetings(snap_1, snap_2)
    by_topic = {c.topic: c for c in pair.scope_changes}

    assert by_topic["Member login"].change_type == ScopeChangeType.UNCHANGED
    assert by_topic["Member login"].status == RequirementStatus.CONFIRMED

    assert by_topic["Profile editing"].change_type == ScopeChangeType.MODIFIED
    assert "Members edit their own profile directly" in by_topic["Profile editing"].original_summary
    assert "admin review" in by_topic["Profile editing"].updated_summary
    assert by_topic["Profile editing"].meeting_refs == ["Meeting 1, p. 2", "Meeting 2, p. 2"]

    assert by_topic["Public business comparison matrix"].change_type == ScopeChangeType.REMOVED
    assert by_topic["Public business comparison matrix"].status == RequirementStatus.EXCLUDED

    assert by_topic["Plan pricing"].change_type == ScopeChangeType.OPEN
    assert by_topic["Plan pricing"].status == RequirementStatus.OPEN

    assert by_topic["Premium homepage spotlight"].change_type == ScopeChangeType.NEW
    assert by_topic["Premium homepage spotlight"].status == RequirementStatus.CONFIRMED


def test_comparator_conflicts_and_meeting3_overriding_earlier_open_decision() -> None:
    snap_1 = MeetingSnapshot(
        meeting=_meeting(1),
        requirements=[
            _req(
                "R-GP",
                "Membership expiry grace period",
                "Grace period duration undecided (15 vs 30 days).",
                "Need confirmation on grace period [OPEN / To Confirm].",
                status=RequirementStatus.OPEN,
                priority=RequirementPriority.TBD,
                ref="Meeting 1, p. 8",
            ),
            _req(
                "R-CONF",
                "Auto-renewal billing",
                "Membership requires manual renewal payment.",
                "Auto-debit can upset local business owners.",
                status=RequirementStatus.CONFIRMED,
                ref="Meeting 1, p. 8",
            ),
        ],
    )
    snap_2 = MeetingSnapshot(
        meeting=_meeting(2),
        requirements=[
            _req(
                "R-GP",
                "Membership expiry grace period",
                "15 vs 30 days still under treasurer review.",
                "Grace period remains [OPEN / To Confirm].",
                status=RequirementStatus.OPEN,
                priority=RequirementPriority.TBD,
                ref="Meeting 2, p. 3",
            ),
            _req(
                "R-CONF",
                "Auto-renewal billing",
                "Conflicting discussion around recurring billing vs manual renewal.",
                "Re-opened billing mode [OPEN / To Confirm].",
                status=RequirementStatus.OPEN,
                priority=RequirementPriority.TBD,
                ref="Meeting 2, p. 4",
                uncertainty_note="Conflict raised by treasurer; kept open.",
            ),
        ],
    )
    snap_3 = MeetingSnapshot(
        meeting=_meeting(3),
        requirements=[
            _req(
                "R-GP",
                "Membership expiry grace period",
                "15-day grace period with full visibility; hide automatically on day 16.",
                "Agreed with treasurer that 15 days is the right balance and hide day 16.",
                status=RequirementStatus.CONFIRMED,
                priority=RequirementPriority.P0,
                ref="Meeting 3, p. 1",
            ),
            _req(
                "R-CONF",
                "Auto-renewal billing",
                "Conflicting discussion around recurring billing vs manual renewal.",
                "Still awaiting written billing mandate [OPEN / To Confirm].",
                status=RequirementStatus.OPEN,
                priority=RequirementPriority.TBD,
                ref="Meeting 3, p. 3",
                uncertainty_note="Conflicting statements remain unresolved.",
            ),
        ],
    )

    result = compare_meetings_chronologically([snap_3, snap_1, snap_2])
    assert result.meeting_numbers == [1, 2, 3]

    # Meeting 2 -> Meeting 3 transition resolves R-GP cleanly via latest explicit decision
    m2_m3 = result.transitions[1]
    gp_change = next(c for c in m2_m3.scope_changes if c.topic == "Membership expiry grace period")
    assert gp_change.change_type == ScopeChangeType.MODIFIED
    assert gp_change.status == RequirementStatus.CONFIRMED
    assert "15 days" in gp_change.updated_summary
    assert "Meeting 3, p. 1" in gp_change.meeting_refs

    # Conflicting R-CONF must stay OPEN (never silently confirmed) and record conflict
    conf_change = next(c for c in m2_m3.scope_changes if c.topic == "Auto-renewal billing")
    assert conf_change.change_type == ScopeChangeType.OPEN
    assert conf_change.status == RequirementStatus.OPEN
    assert any(c.topic == "Auto-renewal billing" for c in result.conflicts_detected)


def test_comparator_uses_claude_semantic_matching_for_reworded_items(tmp_path: Path) -> None:
    snap_1 = MeetingSnapshot(
        meeting=_meeting(1),
        requirements=[
            _req(
                "M1-TXT",
                "Mobile alert preferences",
                "Instant phone messaging alerts when dues expire.",
                "Discuss low-cost mobile reminders [OPEN / To Confirm].",
                category="Comms",
                phase=Phase.UNASSIGNED,
                status=RequirementStatus.OPEN,
                ref="Meeting 1, p. 11",
            )
        ],
    )
    snap_2 = MeetingSnapshot(
        meeting=_meeting(3),
        requirements=[
            _req(
                "M3-WA",
                "Phase 2 WhatsApp channel deferral",
                "Defer green-app chat notifications until after launch milestone.",
                "Agreed to move WhatsApp alerts to Phase 2.",
                category="Channels",
                phase=Phase.PHASE_2,
                status=RequirementStatus.CONFIRMED,
                ref="Meeting 3, p. 3",
            )
        ],
    )

    fake_sdk = _FakeClaudeSDK(
        {
            "matches": [
                {
                    "earlier_req_id": "M1-TXT",
                    "later_req_id": "M3-WA",
                    "relationship": "SAME_TOPIC",
                    "rationale": "Both refer to mobile chat/WhatsApp expiry notifications.",
                }
            ]
        }
    )
    settings = Settings(
        environment="test",
        anthropic_api_key=SecretStr("sk-ant-test-key"),
        db_path=tmp_path / "cmp.db",
        output_dir=tmp_path / "out",
    )
    llm_client = ClaudeClient(settings=settings, sdk_client=fake_sdk, retry_base_delay_seconds=0.0)

    pair = compare_meetings(snap_1, snap_2, llm_client=llm_client)
    assert len(fake_sdk.calls) == 1
    assert len(pair.scope_changes) == 1
    change = pair.scope_changes[0]
    assert change.change_type == ScopeChangeType.MODIFIED
    assert change.phase == Phase.PHASE_2
    assert change.status == RequirementStatus.CONFIRMED
    assert change.meeting_refs == ["Meeting 1, p. 11", "Meeting 3, p. 3"]


def test_actual_meetings_fixture_captures_all_changes_and_open_decisions(tmp_path: Path) -> None:
    fixture_path = _TASK3_ROOT / "fixtures" / "actual_meetings_comparison.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    snapshots = [MeetingSnapshot.model_validate(s) for s in data["snapshots"]]

    result = compare_meetings_chronologically(snapshots)
    assert result.meeting_numbers == [1, 2, 3]

    changes_by_id = {c.change_id: c for c in result.all_scope_changes}
    # CHG-01..CHG-05 appear across transitions and preserve exact Meeting 3 resolutions
    assert any(c.change_id.startswith("CHG-01") for c in result.all_scope_changes)
    assert any(c.change_id.startswith("CHG-02") for c in result.all_scope_changes)
    assert any(c.change_id.startswith("CHG-03") for c in result.all_scope_changes)
    assert any(c.change_id.startswith("CHG-04") for c in result.all_scope_changes)
    assert any(c.change_id.startswith("CHG-05") for c in result.all_scope_changes)

    m2_m3_by_topic = {c.topic: c for c in result.transitions[1].scope_changes}
    assert m2_m3_by_topic["CHG-03: 15-day fully visible membership expiry grace period"].status == RequirementStatus.CONFIRMED
    assert "15 days" in m2_m3_by_topic["CHG-03: 15-day fully visible membership expiry grace period"].updated_summary
    assert m2_m3_by_topic["CHG-04: Offline cash/cheque office payment entry with unified email receipt"].status == RequirementStatus.CONFIRMED
    assert m2_m3_by_topic["CHG-05: WhatsApp renewal alerts deferred to Phase 2"].phase == Phase.PHASE_2
    assert m2_m3_by_topic["Role-based admin permissions: staff vs Owner and Treasurer"].status == RequirementStatus.CONFIRMED
    assert m2_m3_by_topic["Area/neighbourhood search filtering and nearby-neighbourhood suggestions"].status == RequirementStatus.CONFIRMED

    # Verified badge exclusion tracked cleanly as REMOVED / EXCLUDED
    badge_change = next(c for c in result.transitions[1].scope_changes if "Verified Member badge" in c.topic)
    assert badge_change.change_type == ScopeChangeType.REMOVED
    assert badge_change.status == RequirementStatus.EXCLUDED

    # Remaining OPEN decisions (pricing, tier limits, gateway) MUST remain OPEN
    open_topics = {d.topic for d in result.latest_open_decisions}
    assert "Membership Plan Pricing" in open_topics
    assert "Photo and Category Tier Limits" in open_topics
    assert "Payment Gateway Provider" in open_topics

    latest_open_reqs = {r.req_id: r for r in result.latest_requirements}
    assert latest_open_reqs["M3-PRICING"].status == RequirementStatus.OPEN
    assert latest_open_reqs["M3-LIMITS"].status == RequirementStatus.OPEN
    assert latest_open_reqs["M3-GATEWAY"].status == RequirementStatus.OPEN

    # Persistence check: save idempotently twice to Task3Storage
    storage = Task3Storage(tmp_path / "task3_stage3.db")
    try:
        s1 = save_scope_changes(storage, result.all_scope_changes)
        s2 = save_scope_changes(storage, result.all_scope_changes)
        assert s1.saved == len(changes_by_id)
        assert s1.skipped == 0
        assert s2.saved == 0
        assert s2.skipped == s1.saved
        assert len(storage.list_scope_changes()) == s1.saved
    finally:
        storage.close()
