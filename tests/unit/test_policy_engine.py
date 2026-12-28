"""Unit tests for PolicyEngine mode transitions, hysteresis, and monotonic lock."""

from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ExecutionMode, ResourceConfidence
from task_guardian.core.models import ResourceSnapshot
from task_guardian.engine.policy import PolicyEngine


def test_policy_transitions_across_modes_by_runway() -> None:
    config = GuardianConfig(session_budget_tokens=20_000, base_shutdown_reserve_tokens=4_000)
    policy = PolicyEngine(config)

    # effective = 16000, step = 4000 -> runway 4.0 -> NORMAL
    snap_normal = ResourceSnapshot(
        session_budget_tokens=20_000,
        shutdown_reserve_tokens=4_000,
        confidence=ResourceConfidence.EXACT,
    )
    assert policy.evaluate(
        current_mode=ExecutionMode.NORMAL, snapshot=snap_normal, next_step_estimated_cost=4_000
    ).mode == ExecutionMode.NORMAL

    # effective = 8000, step = 4000 -> runway 2.0 -> RESOURCE_OPTIMIZATION
    snap_opt = ResourceSnapshot(
        input_tokens=8_000,
        session_budget_tokens=20_000,
        shutdown_reserve_tokens=4_000,
        confidence=ResourceConfidence.EXACT,
    )
    assert policy.evaluate(
        current_mode=ExecutionMode.NORMAL, snapshot=snap_opt, next_step_estimated_cost=4_000
    ).mode == ExecutionMode.RESOURCE_OPTIMIZATION

    # effective = 5000, step = 4000 -> runway 1.25 -> COMPLETION_PRIORITY
    snap_comp = ResourceSnapshot(
        input_tokens=11_000,
        session_budget_tokens=20_000,
        shutdown_reserve_tokens=4_000,
        confidence=ResourceConfidence.EXACT,
    )
    dec_comp = policy.evaluate(
        current_mode=ExecutionMode.RESOURCE_OPTIMIZATION,
        snapshot=snap_comp,
        next_step_estimated_cost=4_000,
    )
    assert dec_comp.mode == ExecutionMode.COMPLETION_PRIORITY
    assert dec_comp.allow_new_tasks is False

    # effective = 2000, step = 4000 -> runway 0.5 -> SAFE_SHUTDOWN
    snap_shut = ResourceSnapshot(
        input_tokens=14_000,
        session_budget_tokens=20_000,
        shutdown_reserve_tokens=4_000,
        confidence=ResourceConfidence.EXACT,
    )
    dec_shut = policy.evaluate(
        current_mode=ExecutionMode.COMPLETION_PRIORITY,
        snapshot=snap_shut,
        next_step_estimated_cost=4_000,
    )
    assert dec_shut.mode == ExecutionMode.SAFE_SHUTDOWN
    assert dec_shut.allow_execution is False


def test_policy_monotonic_lock_prevents_relaxing_from_completion_priority() -> None:
    config = GuardianConfig(session_budget_tokens=50_000, allow_monotonic_lock=True)
    policy = PolicyEngine(config)
    plenty = ResourceSnapshot(session_budget_tokens=50_000, shutdown_reserve_tokens=4_000)

    decision = policy.evaluate(
        current_mode=ExecutionMode.COMPLETION_PRIORITY,
        snapshot=plenty,
        next_step_estimated_cost=1_000,
    )
    assert decision.mode == ExecutionMode.COMPLETION_PRIORITY
