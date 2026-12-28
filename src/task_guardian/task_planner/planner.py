"""Task graph management, dependency resolution, and completion-priority selection."""

from task_guardian.quota_plan import select
from task_guardian.core.enums import ExecutionMode, TaskStatus
from task_guardian.core.exceptions import VerificationFailedError
from task_guardian.core.models import TaskStep, VerificationResult


class TaskPlanner:
    """Manages ordered task steps, dependencies, and strict completion rules."""

    def __init__(self, steps: list[TaskStep] | None = None) -> None:
        self._steps: dict[str, TaskStep] = {}
        self._order: list[str] = []
        if steps:
            for step in steps:
                self.add_step(step)

    def add_step(self, step: TaskStep) -> None:
        """Register a step in execution order."""
        if step.step_id in self._steps:
            raise ValueError(f"Duplicate step_id: {step.step_id}")
        self._steps[step.step_id] = step
        self._order.append(step.step_id)

    def get_step(self, step_id: str) -> TaskStep:
        """Retrieve a step by ID."""
        if step_id not in self._steps:
            raise KeyError(f"Unknown step_id: {step_id}")
        return self._steps[step_id]

    @property
    def all_steps(self) -> list[TaskStep]:
        """Return all steps in insertion order."""
        return [self._steps[sid] for sid in self._order]

    @property
    def completed_steps(self) -> list[TaskStep]:
        """Return steps that passed verification and are completed."""
        return [s for s in self.all_steps if s.status == TaskStatus.COMPLETED]

    @property
    def pending_steps(self) -> list[TaskStep]:
        """Return steps not yet completed."""
        return [s for s in self.all_steps if s.status != TaskStatus.COMPLETED]

    @property
    def in_progress_steps(self) -> list[TaskStep]:
        """Return steps currently in progress."""
        return [s for s in self.all_steps if s.status == TaskStatus.IN_PROGRESS]

    def _dependencies_met(self, step: TaskStep) -> bool:
        return all(
            dep_id in self._steps and self._steps[dep_id].status == TaskStatus.COMPLETED
            for dep_id in step.dependencies
        )

    @property
    def uses_subscription(self) -> bool:
        return any(s.quota_cost is not None or s.cost_group for s in self.all_steps)

    def subscription_plan(self, current, previous, history=None):
        return select([s.model_dump(mode="json") for s in self.all_steps], current, previous, history=history)

    def select_next_step(self, mode: ExecutionMode) -> TaskStep | None:
        """Select the next step allowed under the current ExecutionMode.

        - SAFE_SHUTDOWN: never selects a step.
        - COMPLETION_PRIORITY: only returns an existing IN_PROGRESS step (blocks new work).
        - RESOURCE_OPTIMIZATION: prefers IN_PROGRESS, otherwise smallest ready PENDING step.
        - NORMAL: prefers IN_PROGRESS, otherwise first ready PENDING step in order.
        """
        if mode == ExecutionMode.SAFE_SHUTDOWN:
            return None

        if self.in_progress_steps:
            return self.in_progress_steps[0]

        if mode == ExecutionMode.COMPLETION_PRIORITY:
            return None

        ready = [
            s
            for s in self.all_steps
            if s.status == TaskStatus.PENDING and self._dependencies_met(s)
        ]
        if not ready:
            return None

        if mode == ExecutionMode.RESOURCE_OPTIMIZATION:
            return min(ready, key=lambda s: s.estimated_tokens)
        return ready[0]

    def mark_in_progress(self, step_id: str) -> TaskStep:
        """Transition a step to IN_PROGRESS and increment attempt counter."""
        step = self.get_step(step_id)
        step.status = TaskStatus.IN_PROGRESS
        step.attempts += 1
        return step

    def mark_completed(
        self,
        step_id: str,
        *,
        verification: VerificationResult | None = None,
    ) -> TaskStep:
        """Mark a step COMPLETED only if required verification passed."""
        step = self.get_step(step_id)
        if step.verification_required:
            if verification is None or not verification.is_success:
                raise VerificationFailedError(
                    f"Cannot mark step '{step_id}' completed without passing verification."
                )
        step.status = TaskStatus.COMPLETED
        return step

    def pause_open_steps(self) -> list[TaskStep]:
        """Safely pause any IN_PROGRESS steps during Safe Shutdown."""
        paused: list[TaskStep] = []
        for step in self.in_progress_steps:
            step.status = TaskStatus.PAUSED_SAFE
            paused.append(step)
        return paused

    def restore_paused_steps(self) -> list[TaskStep]:
        """Transition any PAUSED_SAFE or IN_PROGRESS steps back to PENDING for resume."""
        restored: list[TaskStep] = []
        for step in self.all_steps:
            if step.status in (TaskStatus.PAUSED_SAFE, TaskStatus.IN_PROGRESS):
                step.status = TaskStatus.PENDING
                restored.append(step)
        return restored

    def estimate_remaining_tokens(self, burn_rate_multiplier: float = 1.0) -> int:
        """Estimate total tokens required for all non-completed steps."""
        total = 0
        for step in self.pending_steps:
            remaining = max(0, step.estimated_tokens - step.actual_tokens)
            total += int(round(remaining * burn_rate_multiplier))
        return total
