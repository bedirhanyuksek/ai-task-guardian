"""Adaptive Execution Engine coordinating planning, resource checks, and safe shutdown."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ExecutionMode, ResourceConfidence
from task_guardian.core.models import (
    Checkpoint,
    ResourceSnapshot,
    ShutdownReport,
    TaskStep,
    VerificationResult,
)
from task_guardian.engine.policy import PolicyDecision, PolicyEngine
from task_guardian.engine.shutdown import build_shutdown_report
from task_guardian.resource_manager.estimator import ResourceEstimator
from task_guardian.resource_manager.tracker import ResourceTracker
from task_guardian.task_planner.planner import TaskPlanner


@dataclass
class StepExecutionOutcome:
    """Outcome returned by a step executor callback."""

    success: bool
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    context_used_tokens: int | None = None
    files_touched: list[str] = field(default_factory=list)
    decision_note: str = ""
    issue_note: str = ""
    verification: VerificationResult | None = None
    confidence: ResourceConfidence | None = None
    provider_remaining_tokens: int | None = None
    rate_limit_remaining: int | None = None
    rate_limit_limit: int | None = None
    rate_limit_reset_at: datetime | None = None


StepExecutor = Callable[[TaskStep, ExecutionMode], StepExecutionOutcome]
CheckpointCallback = Callable[[Checkpoint], Checkpoint]


class AdaptiveExecutionEngine:
    """Orchestrates task steps while adapting behavior to remaining resources."""

    def __init__(
        self,
        *,
        config: GuardianConfig,
        session_id: str,
        task_id: str,
        task_description: str,
        planner: TaskPlanner,
        tracker: ResourceTracker,
        checkpoint_callback: CheckpointCallback | None = None,
    ) -> None:
        self.config = config
        self.session_id = session_id
        self.task_id = task_id
        self.task_description = task_description
        self.planner = planner
        self.tracker = tracker
        self.estimator = ResourceEstimator(config)
        self.policy = PolicyEngine(config)
        self.checkpoint_callback = checkpoint_callback

        self.mode: ExecutionMode = ExecutionMode.NORMAL
        self.mode_history: list[tuple[ExecutionMode, list[str]]] = []
        self.technical_decisions: list[str] = []
        self.known_issues: list[str] = []
        self.modified_files: set[str] = set()
        self.last_verification: VerificationResult | None = None
        self._checkpoint_seq: int = 0

    def _current_snapshot(self) -> ResourceSnapshot:
        reserve = self.estimator.calculate_shutdown_reserve(
            modified_files_count=len(self.modified_files),
            verification_pending=bool(self.planner.pending_steps),
        )
        return self.tracker.snapshot(shutdown_reserve_tokens=reserve)

    def evaluate_policy(self, next_step: TaskStep | None) -> PolicyDecision:
        """Evaluate current resource state and update ExecutionMode."""
        snapshot = self._current_snapshot()
        next_cost = (
            self.estimator.estimate_step_cost(
                next_step, burn_rate_multiplier=self.tracker.burn_rate_multiplier
            )
            if next_step is not None
            else 0
        )
        decision = self.policy.evaluate(
            current_mode=self.mode,
            snapshot=snapshot,
            next_step_estimated_cost=next_cost,
            consecutive_failures=self.tracker.consecutive_failures,
        )
        if decision.mode != self.mode:
            self.mode = decision.mode
            self.mode_history.append((decision.mode, decision.reasons))
        return decision

    def build_checkpoint(self, *, execution_state: str, next_action: str) -> Checkpoint:
        """Create a Checkpoint representing the current engine and task state."""
        self._checkpoint_seq += 1
        ckpt_id = f"ckpt_{self._checkpoint_seq:04d}"
        snapshot = self._current_snapshot()
        in_progress = self.planner.in_progress_steps
        current_step = in_progress[0] if in_progress else None
        remaining_work = [f"{s.step_id}: {s.title}" for s in self.planner.pending_steps]
        est_remaining = self.planner.estimate_remaining_tokens(self.tracker.burn_rate_multiplier)

        resume_instructions = (
            f"Resume session '{self.session_id}' from {ckpt_id}. "
            f"Pending steps: {len(self.planner.pending_steps)}. "
            f"Next action: {next_action}"
        )

        ckpt = Checkpoint(
            checkpoint_id=ckpt_id,
            session_id=self.session_id,
            task_id=self.task_id,
            task_description=self.task_description,
            execution_mode=self.mode,
            execution_state=execution_state,
            completed_steps=self.planner.completed_steps,
            pending_steps=self.planner.pending_steps,
            current_step=current_step,
            modified_files=sorted(self.modified_files),
            verification=self.last_verification,
            technical_decisions=list(self.technical_decisions),
            known_issues=list(self.known_issues),
            mode_transitions=[
                f"{mode.value}: {'; '.join(reasons)}"
                for mode, reasons in self.mode_history
            ],
            remaining_work=remaining_work,
            estimated_resources_required=est_remaining,
            next_recommended_action=next_action,
            resume_instructions=resume_instructions,
            resource_snapshot=snapshot,
        )
        if self.checkpoint_callback is not None:
            return self.checkpoint_callback(ckpt)
        return ckpt

    def run(self, executor: StepExecutor) -> tuple[Checkpoint, ShutdownReport]:
        """Run planned steps adaptively until completion or Safe Shutdown."""
        while self.planner.pending_steps:
            candidate_step = self.planner.select_next_step(self.mode)
            decision = self.evaluate_policy(candidate_step)

            if not decision.allow_execution or candidate_step is None:
                self.planner.pause_open_steps()
                self.mode = ExecutionMode.SAFE_SHUTDOWN
                ckpt = self.build_checkpoint(
                    execution_state="safe_shutdown",
                    next_action=(
                        f"Continue step {candidate_step.step_id}"
                        if candidate_step
                        else "Review pending steps and resume with additional budget"
                    ),
                )
                return ckpt, build_shutdown_report(ckpt)

            snapshot = self._current_snapshot()
            fit = self.estimator.evaluate_step_fit(
                snapshot,
                candidate_step,
                burn_rate_multiplier=self.tracker.burn_rate_multiplier,
            )
            if not fit.allowed:
                self.known_issues.append(fit.reason)
                self.planner.pause_open_steps()
                self.mode = ExecutionMode.SAFE_SHUTDOWN
                ckpt = self.build_checkpoint(
                    execution_state="safe_shutdown",
                    next_action=f"Resume at step {candidate_step.step_id}: {candidate_step.title}",
                )
                return ckpt, build_shutdown_report(ckpt)

            self.planner.mark_in_progress(candidate_step.step_id)
            outcome = executor(candidate_step, self.mode)

            candidate_step.actual_tokens += outcome.input_tokens + outcome.output_tokens
            if outcome.files_touched:
                candidate_step.files_touched.extend(
                    f for f in outcome.files_touched if f not in candidate_step.files_touched
                )
                self.modified_files.update(outcome.files_touched)
            if outcome.decision_note:
                self.technical_decisions.append(outcome.decision_note)
            if outcome.issue_note:
                self.known_issues.append(outcome.issue_note)
            if outcome.verification is not None:
                self.last_verification = outcome.verification

            self.tracker.record_usage(
                input_tokens=outcome.input_tokens,
                output_tokens=outcome.output_tokens,
                cached_tokens=outcome.cached_tokens,
                context_used_tokens=outcome.context_used_tokens,
                estimated_tokens=candidate_step.estimated_tokens,
                confidence=outcome.confidence,
            )
            if (
                outcome.provider_remaining_tokens is not None
                or outcome.rate_limit_remaining is not None
                or outcome.rate_limit_limit is not None
            ):
                self.tracker.update_rate_limits(
                    provider_remaining_tokens=outcome.provider_remaining_tokens,
                    rate_limit_remaining=outcome.rate_limit_remaining,
                    rate_limit_limit=outcome.rate_limit_limit,
                    rate_limit_reset_at=outcome.rate_limit_reset_at,
                    confidence=outcome.confidence or ResourceConfidence.HEADER_DERIVED,
                )
            self.tracker.record_step_outcome(success=outcome.success)

            if outcome.success:
                self.planner.mark_completed(
                    candidate_step.step_id,
                    verification=outcome.verification,
                )
            elif candidate_step.attempts >= candidate_step.max_attempts:
                self.known_issues.append(
                    f"Step {candidate_step.step_id} exceeded max attempts ({candidate_step.max_attempts})."
                )
                self.planner.pause_open_steps()
                self.mode = ExecutionMode.SAFE_SHUTDOWN
                ckpt = self.build_checkpoint(
                    execution_state="safe_shutdown",
                    next_action=f"Investigate failures on step {candidate_step.step_id}",
                )
                return ckpt, build_shutdown_report(ckpt)

            # Persist checkpoint after each step execution
            self.build_checkpoint(
                execution_state="running",
                next_action="Proceed to next ready step",
            )

        final_ckpt = self.build_checkpoint(
            execution_state="completed",
            next_action="None - all steps completed and verified",
        )
        return final_ckpt, build_shutdown_report(final_ckpt)

    @classmethod
    def from_checkpoint(
        cls,
        checkpoint: Checkpoint,
        *,
        config: GuardianConfig,
        session_id: str | None = None,
        checkpoint_callback: CheckpointCallback | None = None,
        carry_over_usage: bool = False,
    ) -> "AdaptiveExecutionEngine":
        """Reconstruct an AdaptiveExecutionEngine from a saved Checkpoint.

        Restores completed and pending steps (converting any PAUSED_SAFE or
        IN_PROGRESS steps back to PENDING), technical decisions, known issues,
        modified files, last verification, and ResourceTracker state.
        """
        restored_steps = [
            s.model_copy(deep=True)
            for s in (*checkpoint.completed_steps, *checkpoint.pending_steps)
        ]
        planner = TaskPlanner(restored_steps)
        planner.restore_paused_steps()

        tracker = ResourceTracker.from_snapshot(
            config,
            checkpoint.resource_snapshot,
            carry_over_usage=carry_over_usage,
        )

        target_session_id = session_id or checkpoint.session_id
        engine = cls(
            config=config,
            session_id=target_session_id,
            task_id=checkpoint.task_id,
            task_description=checkpoint.task_description,
            planner=planner,
            tracker=tracker,
            checkpoint_callback=checkpoint_callback,
        )
        engine.technical_decisions = list(checkpoint.technical_decisions)
        engine.known_issues = list(checkpoint.known_issues)
        engine.modified_files = set(checkpoint.modified_files)
        engine.last_verification = (
            checkpoint.verification.model_copy(deep=True)
            if checkpoint.verification is not None
            else None
        )
        if carry_over_usage and checkpoint.execution_mode != ExecutionMode.SAFE_SHUTDOWN:
            engine.mode = checkpoint.execution_mode

        if target_session_id == checkpoint.session_id:
            match = re.search(r"(\d+)$", checkpoint.checkpoint_id)
            if match:
                engine._checkpoint_seq = int(match.group(1))

        return engine
