"""Integration test for Safe Shutdown and multi-session Resume in a Git repository."""

import subprocess
from pathlib import Path

from task_guardian.checkpoint.manager import CheckpointManager
from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import CompletionOutcome, ExecutionMode
from task_guardian.core.models import TaskStep, VerificationResult
from task_guardian.engine.adaptive_engine import AdaptiveExecutionEngine, StepExecutionOutcome
from task_guardian.providers.mock_provider import MockProvider
from task_guardian.recovery.loader import RecoveryLoader
from task_guardian.resource_manager.tracker import ResourceTracker
from task_guardian.task_planner.planner import TaskPlanner


def _init_git_repo(repo: Path) -> None:
    subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.name", "Test User"],
        check=True,
        capture_output=True,
    )
    (repo / "app.py").write_text("print('v1')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)


def test_safe_shutdown_and_resume_in_git_repo(tmp_path: Path) -> None:
    _init_git_repo(tmp_path)

    # Session 1: budget only allows 1 step before hitting shutdown reserve
    cfg1 = GuardianConfig(project_root=tmp_path, session_budget_tokens=9_500, base_shutdown_reserve_tokens=4_000)
    mgr1 = CheckpointManager(cfg1)
    provider = MockProvider(tokens_per_step=3_000)
    steps = [
        TaskStep(step_id="s1", title="Modify app.py", estimated_tokens=3_000),
        TaskStep(step_id="s2", title="Add tests", dependencies=["s1"], estimated_tokens=3_000),
    ]

    engine1 = AdaptiveExecutionEngine(
        config=cfg1,
        session_id="sess_git",
        task_id="task_git",
        task_description="Update app and add tests",
        planner=TaskPlanner(steps),
        tracker=ResourceTracker(cfg1, provider_name=provider.name),
        checkpoint_callback=lambda c: mgr1.save(c, capture_git=True),
    )

    def exec_fn(step: TaskStep, mode: ExecutionMode) -> StepExecutionOutcome:
        resp = provider.execute_step(step, mode)
        if step.step_id == "s1":
            (tmp_path / "app.py").write_text("print('v2')\n", encoding="utf-8")
        return StepExecutionOutcome(
            success=True,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            files_touched=["app.py"],
            verification=VerificationResult(tests_passed=1, tests_failed=0, build_status="passed"),
            confidence=resp.confidence,
        )

    ckpt1, rep1 = engine1.run(exec_fn)
    assert rep1.outcome == CompletionOutcome.PARTIAL_SAFE_SHUTDOWN
    assert ckpt1.git_snapshot is not None
    assert ckpt1.git_snapshot.is_dirty is True
    assert "app.py" in ckpt1.git_snapshot.modified_files

    # Session 2: recover from checkpoint using from_checkpoint and finish remaining pending steps
    recovered = RecoveryLoader(cfg1).load_latest(session_id="sess_git").checkpoint
    cfg2 = GuardianConfig(project_root=tmp_path, session_budget_tokens=30_000)
    mgr2 = CheckpointManager(cfg2)

    engine2 = AdaptiveExecutionEngine.from_checkpoint(
        recovered,
        config=cfg2,
        checkpoint_callback=lambda c: mgr2.save(c, capture_git=True),
    )

    final_ckpt2, rep2 = engine2.run(exec_fn)
    assert rep2.outcome == CompletionOutcome.COMPLETED
    assert rep2.completed_tasks == 2
    assert rep2.pending_tasks == 0
    assert final_ckpt2.session_id == "sess_git"
    assert final_ckpt2.checkpoint_id != ckpt1.checkpoint_id
    assert "app.py" in final_ckpt2.modified_files
