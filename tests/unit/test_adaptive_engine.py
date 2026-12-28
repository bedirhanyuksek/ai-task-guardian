"""Unit tests for AdaptiveExecutionEngine end-to-end step orchestration."""

from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import CompletionOutcome, ExecutionMode, ResourceConfidence, TaskStatus
from task_guardian.core.models import TaskStep, VerificationResult
from task_guardian.engine.adaptive_engine import AdaptiveExecutionEngine, StepExecutionOutcome
from task_guardian.resource_manager.tracker import ResourceTracker
from task_guardian.task_planner.planner import TaskPlanner


def test_engine_completes_all_steps_within_budget() -> None:
    config = GuardianConfig(session_budget_tokens=50_000)
    steps = [
        TaskStep(step_id="s1", title="Step 1", estimated_tokens=3_000),
        TaskStep(step_id="s2", title="Step 2", dependencies=["s1"], estimated_tokens=3_000),
    ]
    engine = AdaptiveExecutionEngine(
        config=config,
        session_id="sess_ok",
        task_id="task_ok",
        task_description="Complete two steps",
        planner=TaskPlanner(steps),
        tracker=ResourceTracker(config, provider_name="mock"),
    )

    def executor(step: TaskStep, mode: ExecutionMode) -> StepExecutionOutcome:
        return StepExecutionOutcome(
            success=True,
            input_tokens=1_500,
            output_tokens=1_000,
            files_touched=[f"{step.step_id}.py"],
            verification=VerificationResult(tests_passed=4, tests_failed=0, build_status="passed"),
            confidence=ResourceConfidence.EXACT,
        )

    ckpt, report = engine.run(executor)
    assert report.outcome == CompletionOutcome.COMPLETED
    assert report.completed_tasks == 2
    assert report.pending_tasks == 0
    assert ckpt.execution_state == "completed"


def test_engine_triggers_safe_shutdown_before_budget_exhausted() -> None:
    config = GuardianConfig(session_budget_tokens=12_000, base_shutdown_reserve_tokens=4_000)
    steps = [
        TaskStep(step_id="s1", title="Step 1", estimated_tokens=3_000),
        TaskStep(step_id="s2", title="Step 2", dependencies=["s1"], estimated_tokens=4_000),
        TaskStep(step_id="s3", title="Step 3", dependencies=["s2"], estimated_tokens=4_000),
    ]
    engine = AdaptiveExecutionEngine(
        config=config,
        session_id="sess_limit",
        task_id="task_limit",
        task_description="Stop safely when budget drops",
        planner=TaskPlanner(steps),
        tracker=ResourceTracker(config, provider_name="mock"),
    )

    def executor(step: TaskStep, mode: ExecutionMode) -> StepExecutionOutcome:
        return StepExecutionOutcome(
            success=True,
            input_tokens=2_500,
            output_tokens=1_500,
            files_touched=[f"{step.step_id}.py"],
            verification=VerificationResult(tests_passed=2, tests_failed=0, build_status="passed"),
            confidence=ResourceConfidence.EXACT,
        )

    ckpt, report = engine.run(executor)
    assert report.outcome == CompletionOutcome.PARTIAL_SAFE_SHUTDOWN
    assert report.completed_tasks == 1
    assert report.pending_tasks == 2
    assert ckpt.execution_mode == ExecutionMode.SAFE_SHUTDOWN
    assert ckpt.resource_snapshot.remaining_tokens >= 4_000
    assert "Tamamlanan adımlar:" in report.details
    assert "s1: Step 1" in report.details
    assert "Kalan / öncelikli adımlar:" in report.details
    assert "s2: Step 2" in report.details
    assert "Mod geçişleri:" in report.details
    assert "safe_shutdown:" in report.details


def test_engine_from_checkpoint_restores_paused_step_and_metadata() -> None:
    cfg1 = GuardianConfig(session_budget_tokens=10_000, base_shutdown_reserve_tokens=4_000)
    steps = [
        TaskStep(step_id="s1", title="Step 1", estimated_tokens=3_000, status=TaskStatus.COMPLETED),
        TaskStep(step_id="s2", title="Step 2", dependencies=["s1"], estimated_tokens=3_000, status=TaskStatus.PAUSED_SAFE),
        TaskStep(step_id="s3", title="Step 3", dependencies=["s2"], estimated_tokens=3_000),
    ]
    engine1 = AdaptiveExecutionEngine(
        config=cfg1,
        session_id="sess_resume",
        task_id="task_resume",
        task_description="Resume paused step",
        planner=TaskPlanner(steps),
        tracker=ResourceTracker(cfg1, provider_name="mock"),
    )
    engine1.technical_decisions.append("Use SQLite WAL")
    engine1.known_issues.append("Low budget")
    engine1.modified_files.add("app.py")
    engine1.last_verification = VerificationResult(tests_passed=1, tests_failed=0, build_status="passed")
    engine1.tracker.record_usage(input_tokens=2_000, output_tokens=1_000, confidence=ResourceConfidence.EXACT)
    engine1.mode = ExecutionMode.SAFE_SHUTDOWN
    ckpt = engine1.build_checkpoint(execution_state="safe_shutdown", next_action="Resume s2")
    assert ckpt.checkpoint_id == "ckpt_0001"

    # Resume with fresh budget (carry_over_usage=False)
    cfg2 = GuardianConfig(session_budget_tokens=30_000)
    resumed = AdaptiveExecutionEngine.from_checkpoint(ckpt, config=cfg2)
    assert resumed.mode == ExecutionMode.NORMAL
    assert resumed.technical_decisions == ["Use SQLite WAL"]
    assert resumed.known_issues == ["Low budget"]
    assert resumed.modified_files == {"app.py"}
    assert resumed.last_verification is not None
    assert resumed.tracker.input_tokens == 0
    assert resumed.planner.get_step("s2").status == TaskStatus.PENDING

    def executor(step: TaskStep, mode: ExecutionMode) -> StepExecutionOutcome:
        return StepExecutionOutcome(
            success=True,
            input_tokens=1_000,
            output_tokens=500,
            verification=VerificationResult(tests_passed=2, tests_failed=0, build_status="passed"),
            confidence=ResourceConfidence.EXACT,
        )

    final_ckpt, report = resumed.run(executor)
    assert report.outcome == CompletionOutcome.COMPLETED
    assert report.completed_tasks == 3
    # Sequence continues from ckpt_0001 -> s2 (ckpt_0002), s3 (ckpt_0003), completed (ckpt_0004)
    assert final_ckpt.checkpoint_id == "ckpt_0004"

    # Verify carry_over_usage=True preserves token counters
    resumed_carry = AdaptiveExecutionEngine.from_checkpoint(
        ckpt, config=cfg2, carry_over_usage=True
    )
    assert resumed_carry.tracker.input_tokens == 2_000
    assert resumed_carry.tracker.output_tokens == 1_000
