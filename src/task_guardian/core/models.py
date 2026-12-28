"""Pydantic v2 data models for resources, tasks, checkpoints, and shutdown reports."""

from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from task_guardian.core.enums import (
    CompletionOutcome,
    ExecutionMode,
    ResourceConfidence,
    TaskStatus,
)


def utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


class ResourceSnapshot(BaseModel):
    """Point-in-time snapshot of token usage, limits, and telemetry confidence."""

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    session_budget_tokens: int | None = Field(default=None, gt=0)
    provider_remaining_tokens: int | None = Field(default=None, ge=0)
    shutdown_reserve_tokens: int = Field(default=4_000, ge=0)
    context_used_tokens: int = Field(default=0, ge=0)
    context_max_tokens: int = Field(default=200_000, gt=0)
    rate_limit_remaining: int | None = Field(default=None, ge=0)
    rate_limit_limit: int | None = Field(default=None, gt=0)
    rate_limit_reset_at: datetime | None = None
    confidence: ResourceConfidence = Field(default=ResourceConfidence.UNKNOWN)
    provider_name: str = Field(default="unknown")
    captured_at: datetime = Field(default_factory=utc_now)

    @property
    def total_tokens_used(self) -> int:
        """Total billed/consumed tokens in this session."""
        return self.input_tokens + self.output_tokens

    @property
    def remaining_tokens(self) -> int | None:
        """Most conservative known remaining token budget, or None if unknown."""
        candidates: list[int] = []
        if self.session_budget_tokens is not None:
            candidates.append(max(0, self.session_budget_tokens - self.total_tokens_used))
        if self.provider_remaining_tokens is not None:
            candidates.append(self.provider_remaining_tokens)
        return min(candidates) if candidates else None

    @property
    def effective_remaining_tokens(self) -> int | None:
        """Remaining tokens after subtracting the untouched shutdown reserve."""
        rem = self.remaining_tokens
        if rem is None:
            return None
        return max(0, rem - self.shutdown_reserve_tokens)

    @property
    def context_pressure(self) -> float:
        """Ratio of used context window to maximum context window."""
        return min(1.0, self.context_used_tokens / self.context_max_tokens)

    @property
    def rate_limit_headroom(self) -> float | None:
        """Remaining rate-limit ratio if both remaining and limit are known."""
        if self.rate_limit_remaining is None or self.rate_limit_limit is None:
            return None
        return min(1.0, self.rate_limit_remaining / self.rate_limit_limit)


class TaskStep(BaseModel):
    """Single verifiable step within a larger task plan."""

    step_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = Field(default="")
    dependencies: list[str] = Field(default_factory=list)
    status: TaskStatus = Field(default=TaskStatus.PENDING)
    estimated_tokens: int = Field(default=2_000, gt=0)
    actual_tokens: int = Field(default=0, ge=0)
    attempts: int = Field(default=0, ge=0)
    max_attempts: int = Field(default=3, ge=1)
    optional: bool = Field(default=False, strict=True)
    deliverable: bool = Field(default=False, strict=True)
    cost_group: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    quota_cost: dict[str, Annotated[float, Field(strict=True, gt=0, le=100)]] | None = None
    verification_required: bool = Field(default=True)
    files_touched: list[str] = Field(default_factory=list)
    notes: str = Field(default="")


class GitSnapshot(BaseModel):
    """Captured Git repository state at checkpoint time."""

    repo_root: str
    branch: str = Field(default="HEAD")
    head_commit: str | None = None
    is_dirty: bool = Field(default=False)
    staged_files: list[str] = Field(default_factory=list)
    modified_files: list[str] = Field(default_factory=list)
    untracked_files: list[str] = Field(default_factory=list)
    diff_stat: str = Field(default="")
    diff_file_path: str | None = None
    diff_sha256: str | None = None


class VerificationResult(BaseModel):
    """Result of running project verification (tests, build, lint)."""

    tests_passed: int = Field(default=0, ge=0)
    tests_failed: int = Field(default=0, ge=0)
    tests_skipped: int = Field(default=0, ge=0)
    build_status: Literal["passed", "failed", "not_run"] = Field(default="not_run")
    lint_status: Literal["passed", "failed", "not_run"] = Field(default="not_run")
    summary: str = Field(default="")
    command_outputs: list[str] = Field(default_factory=list)
    verified_at: datetime = Field(default_factory=utc_now)

    @property
    def is_success(self) -> bool:
        """Require positive evidence of a check and no failures."""
        return (
            (self.tests_passed > 0 or "passed" in (self.build_status, self.lint_status))
            and self.tests_failed == 0
            and self.build_status != "failed"
            and self.lint_status != "failed"
        )


class Checkpoint(BaseModel):
    """Full verifiable project & execution state snapshot."""

    schema_version: str = Field(default="1.0.0")
    checkpoint_id: str = Field(..., min_length=1)
    session_id: str = Field(..., min_length=1)
    task_id: str = Field(..., min_length=1)
    task_description: str = Field(..., min_length=1)
    execution_mode: ExecutionMode = Field(default=ExecutionMode.NORMAL)
    execution_state: str = Field(default="running")
    completed_steps: list[TaskStep] = Field(default_factory=list)
    pending_steps: list[TaskStep] = Field(default_factory=list)
    current_step: TaskStep | None = None
    modified_files: list[str] = Field(default_factory=list)
    git_snapshot: GitSnapshot | None = None
    verification: VerificationResult | None = None
    technical_decisions: list[str] = Field(default_factory=list)
    known_issues: list[str] = Field(default_factory=list)
    mode_transitions: list[str] = Field(default_factory=list)
    remaining_work: list[str] = Field(default_factory=list)
    estimated_resources_required: int = Field(default=0, ge=0)
    next_recommended_action: str = Field(default="")
    resume_instructions: str = Field(default="")
    resource_snapshot: ResourceSnapshot
    created_at: datetime = Field(default_factory=utc_now)
    checksum_sha256: str = Field(default="")

    @model_validator(mode="after")
    def _ensure_no_incomplete_in_completed(self) -> "Checkpoint":
        for step in self.completed_steps:
            if step.status != TaskStatus.COMPLETED:
                raise ValueError(
                    f"Step {step.step_id} in completed_steps has status {step.status.value}"
                )
        return self


class ShutdownReport(BaseModel):
    """Honest final report presented to the user upon session completion or safe shutdown."""

    session_id: str
    checkpoint_id: str
    outcome: CompletionOutcome
    completed_tasks: int = Field(ge=0)
    pending_tasks: int = Field(ge=0)
    tests_passed: int = Field(default=0, ge=0)
    tests_failed: int = Field(default=0, ge=0)
    files_saved: int = Field(default=0, ge=0)
    mandatory_pending_actions: int = Field(default=0, ge=0)
    headline: str
    details: str
    honest_status_note: str
    resume_command: str = Field(default="")
    created_at: datetime = Field(default_factory=utc_now)
