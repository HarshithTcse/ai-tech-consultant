"""Automated verification of the Stage 6 4-mode evaluation harness."""

from __future__ import annotations

from pathlib import Path
import sys

_TASK3_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = str(_TASK3_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)
_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)

from loopback_helper import run_isolated_task1_loopback
from meeting_to_scope.evaluation import run_task3_evaluation


def test_task3_multi_mode_evaluation_passes_and_keeps_live_api_separated(
    tmp_path: Path,
) -> None:
    with run_isolated_task1_loopback(tmp_path) as loopback_url:
        report = run_task3_evaluation(loopback_kb_url=loopback_url)

    assert report.all_executed_passed is True
    assert len(report.cases) == 26  # 15 deterministic + 6 mocked + 3 HTTP loopback + 2 LIVE_API

    by_mode = {b.mode: b for b in report.mode_breakdowns}

    # Mode 1: OFFLINE_DETERMINISTIC
    assert by_mode["OFFLINE_DETERMINISTIC"].total == 15
    assert by_mode["OFFLINE_DETERMINISTIC"].passed == 15
    assert by_mode["OFFLINE_DETERMINISTIC"].failed == 0
    assert by_mode["OFFLINE_DETERMINISTIC"].skipped == 0

    # Mode 2: OFFLINE_MOCKED
    assert by_mode["OFFLINE_MOCKED"].total == 6
    assert by_mode["OFFLINE_MOCKED"].passed == 6
    assert by_mode["OFFLINE_MOCKED"].failed == 0
    assert by_mode["OFFLINE_MOCKED"].skipped == 0

    # Mode 3: LOCAL_HTTP_LOOPBACK (live TCP socket to isolated Task 1 FastAPI server)
    assert by_mode["LOCAL_HTTP_LOOPBACK"].total == 3
    assert by_mode["LOCAL_HTTP_LOOPBACK"].passed == 3
    assert by_mode["LOCAL_HTTP_LOOPBACK"].failed == 0
    assert by_mode["LOCAL_HTTP_LOOPBACK"].skipped == 0

    # Mode 4: LIVE_API (cleanly separated and SKIPPED without live keys / populated KB)
    assert by_mode["LIVE_API"].total == 2
    assert by_mode["LIVE_API"].passed == 0
    assert by_mode["LIVE_API"].failed == 0
    assert by_mode["LIVE_API"].skipped == 2
