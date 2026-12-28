"""Example demonstrating adaptive execution, safe shutdown, and checkpoint recovery."""

from pathlib import Path

from task_guardian.checkpoint.manager import CheckpointManager
from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ExecutionMode
from task_guardian.core.models import TaskStep, VerificationResult
from task_guardian.engine.adaptive_engine import AdaptiveExecutionEngine, StepExecutionOutcome
from task_guardian.providers.mock_provider import MockProvider
from task_guardian.recovery.loader import RecoveryLoader
from task_guardian.resource_manager.tracker import ResourceTracker
from task_guardian.task_planner.planner import TaskPlanner


def main() -> None:
    project_root = Path.cwd()
    config = GuardianConfig(project_root=project_root, session_budget_tokens=11_500)
    manager = CheckpointManager(config)
    provider = MockProvider(tokens_per_step=3_000)

    steps = [
        TaskStep(step_id="s1", title="Design data models", estimated_tokens=3_000),
        TaskStep(step_id="s2", title="Implement persistence", dependencies=["s1"], estimated_tokens=3_000),
        TaskStep(step_id="s3", title="Write integration tests", dependencies=["s2"], estimated_tokens=3_000),
    ]

    engine = AdaptiveExecutionEngine(
        config=config,
        session_id="example_001",
        task_id="feature_xyz",
        task_description="Build feature XYZ safely within token budget",
        planner=TaskPlanner(steps),
        tracker=ResourceTracker(config, provider_name=provider.name),
        checkpoint_callback=lambda c: manager.save(c, capture_git=False),
    )

    def executor(step: TaskStep, mode: ExecutionMode) -> StepExecutionOutcome:
        resp = provider.execute_step(step, mode)
        return StepExecutionOutcome(
            success=True,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            files_touched=[f"src/{step.step_id}.py"],
            verification=VerificationResult(tests_passed=5, tests_failed=0, build_status="passed"),
            confidence=resp.confidence,
        )

    ckpt, report = engine.run(executor)
    print(report.headline)
    print(report.details)
    print("Honest note:", report.honest_status_note)

    # Verify recovery from disk
    recovered = RecoveryLoader(config).load_latest(session_id="example_001")
    print("Recovered checkpoint:", recovered.checkpoint.checkpoint_id)


if __name__ == "__main__":
    main()
