"""Unit tests for core Pydantic models and validation invariants."""

import pytest

from task_guardian.core.enums import ExecutionMode, ResourceConfidence, TaskStatus
from task_guardian.core.models import (
    Checkpoint,
    ResourceSnapshot,
    TaskStep,
    VerificationResult,
)


def test_resource_snapshot_effective_remaining_respects_reserve() -> None:
    snap = ResourceSnapshot(
        input_tokens=40_000,
        output_tokens=10_000,
        session_budget_tokens=60_000,
        shutdown_reserve_tokens=4_000,
        confidence=ResourceConfidence.EXACT,
    )
    assert snap.total_tokens_used == 50_000
    assert snap.remaining_tokens == 10_000
    assert snap.effective_remaining_tokens == 6_000


def test_resource_snapshot_unknown_quota_returns_none() -> None:
    snap = ResourceSnapshot(input_tokens=1_000, output_tokens=500)
    assert snap.remaining_tokens is None
    assert snap.effective_remaining_tokens is None


def test_checkpoint_rejects_incomplete_step_in_completed_steps() -> None:
    bad_step = TaskStep(step_id="s1", title="Unfinished", status=TaskStatus.IN_PROGRESS)
    snap = ResourceSnapshot()
    with pytest.raises(ValueError, match="has status in_progress"):
        Checkpoint(
            checkpoint_id="ckpt_0001",
            session_id="sess_1",
            task_id="task_1",
            task_description="Test",
            execution_mode=ExecutionMode.NORMAL,
            completed_steps=[bad_step],
            resource_snapshot=snap,
        )


def test_verification_result_is_success_flag() -> None:
    ok = VerificationResult(tests_passed=10, tests_failed=0, build_status="passed")
    bad_test = VerificationResult(tests_passed=9, tests_failed=1, build_status="passed")
    bad_build = VerificationResult(tests_passed=10, tests_failed=0, build_status="failed")

    assert ok.is_success is True
    assert bad_test.is_success is False
    assert bad_build.is_success is False


def test_unrun_checks_are_not_verification():
    assert not VerificationResult().is_success
    assert not VerificationResult(tests_skipped=4).is_success
    assert VerificationResult(lint_status="passed").is_success
