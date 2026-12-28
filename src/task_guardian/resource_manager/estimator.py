"""Cost estimation, shutdown reserve calculation, and task-fit evaluation."""

from dataclasses import dataclass

from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ResourceConfidence
from task_guardian.core.models import ResourceSnapshot, TaskStep


@dataclass(frozen=True)
class StepFitEvaluation:
    """Result of evaluating whether remaining resources can safely cover a step."""

    allowed: bool
    estimated_cost: int
    effective_remaining: int | None
    runway_ratio: float | None
    reason: str


class ResourceEstimator:
    """Estimates step token costs, shutdown reserves, and safe-start feasibility."""

    def __init__(self, config: GuardianConfig) -> None:
        self.config = config

    def calculate_shutdown_reserve(
        self,
        *,
        modified_files_count: int = 0,
        verification_pending: bool = True,
    ) -> int:
        """Compute untouched token reserve needed for verification, git snapshot, and report."""
        reserve = self.config.base_shutdown_reserve_tokens
        reserve += max(0, modified_files_count) * self.config.per_file_verify_reserve_tokens
        if verification_pending:
            reserve += 1_000
        return reserve

    def estimate_step_cost(
        self,
        step: TaskStep,
        *,
        burn_rate_multiplier: float = 1.0,
    ) -> int:
        """Estimate tokens needed to complete the given step."""
        base = max(1, step.estimated_tokens - step.actual_tokens)
        return max(100, int(round(base * burn_rate_multiplier)))

    def evaluate_step_fit(
        self,
        snapshot: ResourceSnapshot,
        step: TaskStep,
        *,
        burn_rate_multiplier: float = 1.0,
    ) -> StepFitEvaluation:
        """Check whether starting/continuing a step preserves the shutdown reserve."""
        estimated_cost = self.estimate_step_cost(step, burn_rate_multiplier=burn_rate_multiplier)
        effective_remaining = snapshot.effective_remaining_tokens

        if effective_remaining is None:
            # Unknown quota: apply safety factor and allow only if context has headroom.
            if snapshot.context_pressure >= self.config.thresholds.shutdown_context_pressure:
                return StepFitEvaluation(
                    allowed=False,
                    estimated_cost=estimated_cost,
                    effective_remaining=None,
                    runway_ratio=None,
                    reason="Context pressure reached safe shutdown threshold with unknown quota.",
                )
            return StepFitEvaluation(
                allowed=True,
                estimated_cost=estimated_cost,
                effective_remaining=None,
                runway_ratio=None,
                reason=(
                    "Quota is unknown; proceeding cautiously under estimated mode "
                    f"(confidence={ResourceConfidence.UNKNOWN.value})."
                ),
            )

        if snapshot.confidence == ResourceConfidence.UNKNOWN:
            effective_remaining = int(effective_remaining * self.config.unknown_quota_safety_factor)

        runway_ratio = effective_remaining / max(1, estimated_cost)
        if effective_remaining < estimated_cost:
            return StepFitEvaluation(
                allowed=False,
                estimated_cost=estimated_cost,
                effective_remaining=effective_remaining,
                runway_ratio=runway_ratio,
                reason=(
                    f"Insufficient effective budget ({effective_remaining} tokens) "
                    f"for estimated step cost ({estimated_cost} tokens) while preserving "
                    f"{snapshot.shutdown_reserve_tokens} shutdown reserve."
                ),
            )

        return StepFitEvaluation(
            allowed=True,
            estimated_cost=estimated_cost,
            effective_remaining=effective_remaining,
            runway_ratio=runway_ratio,
            reason="Sufficient effective budget and shutdown reserve preserved.",
        )
