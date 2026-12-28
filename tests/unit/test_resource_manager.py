"""Unit tests for ResourceTracker, ResourceEstimator, and TaskPlanner."""

import pytest

from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ExecutionMode, ResourceConfidence, TaskStatus
from task_guardian.core.exceptions import VerificationFailedError
from task_guardian.core.models import TaskStep, VerificationResult
from task_guardian.resource_manager.estimator import ResourceEstimator
from task_guardian.resource_manager.tracker import ResourceTracker
from task_guardian.task_planner.planner import TaskPlanner


def test_estimator_blocks_step_when_reserve_would_be_violated() -> None:
    config = GuardianConfig(session_budget_tokens=10_000, base_shutdown_reserve_tokens=4_000)
    tracker = ResourceTracker(config)
    tracker.record_usage(input_tokens=4_000, output_tokens=1_000, confidence=ResourceConfidence.EXACT)
    estimator = ResourceEstimator(config)
    reserve = estimator.calculate_shutdown_reserve(modified_files_count=0, verification_pending=True)
    snap = tracker.snapshot(shutdown_reserve_tokens=reserve)

    # remaining = 5000, reserve = 5000 -> effective_remaining = 0
    step = TaskStep(step_id="s1", title="Big step", estimated_tokens=2_000)
    fit = estimator.evaluate_step_fit(snap, step)
    assert fit.allowed is False
    assert fit.effective_remaining == 0


def test_planner_blocks_new_tasks_in_completion_priority() -> None:
    s1 = TaskStep(step_id="s1", title="In progress", status=TaskStatus.IN_PROGRESS)
    s2 = TaskStep(step_id="s2", title="New pending", status=TaskStatus.PENDING)
    planner = TaskPlanner([s1, s2])

    assert planner.select_next_step(ExecutionMode.COMPLETION_PRIORITY) == s1

    s1.status = TaskStatus.COMPLETED
    assert planner.select_next_step(ExecutionMode.COMPLETION_PRIORITY) is None


def test_planner_refuses_completed_mark_without_passing_verification() -> None:
    s1 = TaskStep(step_id="s1", title="Needs tests", verification_required=True)
    planner = TaskPlanner([s1])

    with pytest.raises(VerificationFailedError):
        planner.mark_completed("s1", verification=None)

    failed = VerificationResult(tests_passed=1, tests_failed=1)
    with pytest.raises(VerificationFailedError):
        planner.mark_completed("s1", verification=failed)

    passed = VerificationResult(tests_passed=2, tests_failed=0)
    done = planner.mark_completed("s1", verification=passed)
    assert done.status == TaskStatus.COMPLETED
