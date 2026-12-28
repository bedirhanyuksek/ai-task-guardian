"""Multi-signal adaptive policy engine with hysteresis and monotonic narrowing."""

from dataclasses import dataclass

from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ExecutionMode
from task_guardian.core.models import ResourceSnapshot


@dataclass(frozen=True)
class PolicyDecision:
    """Result of evaluating current resource telemetry against policy thresholds."""

    mode: ExecutionMode
    reasons: list[str]
    allow_new_tasks: bool
    allow_execution: bool


class PolicyEngine:
    """Determines ExecutionMode from budget runway, context pressure, rate limits, and failures."""

    def __init__(self, config: GuardianConfig) -> None:
        self.config = config

    def evaluate(
        self,
        *,
        current_mode: ExecutionMode,
        snapshot: ResourceSnapshot,
        next_step_estimated_cost: int,
        consecutive_failures: int = 0,
    ) -> PolicyDecision:
        """Compute the strictest required ExecutionMode with hysteresis and monotonic lock."""
        t = self.config.thresholds
        candidate = ExecutionMode.NORMAL
        reasons: list[str] = []

        # 1. Consecutive failure anomaly check
        if consecutive_failures >= t.max_consecutive_failures:
            candidate = self._max_mode(candidate, ExecutionMode.SAFE_SHUTDOWN)
            reasons.append(
                f"Consecutive failures ({consecutive_failures}) reached limit ({t.max_consecutive_failures})."
            )

        # 2. Context window pressure check
        pressure = snapshot.context_pressure
        if pressure >= t.shutdown_context_pressure:
            candidate = self._max_mode(candidate, ExecutionMode.SAFE_SHUTDOWN)
            reasons.append(f"Context pressure {pressure:.2%} >= {t.shutdown_context_pressure:.0%}.")
        elif pressure >= t.completion_context_pressure:
            candidate = self._max_mode(candidate, ExecutionMode.COMPLETION_PRIORITY)
            reasons.append(f"Context pressure {pressure:.2%} >= {t.completion_context_pressure:.0%}.")
        elif pressure >= t.optimization_context_pressure:
            candidate = self._max_mode(candidate, ExecutionMode.RESOURCE_OPTIMIZATION)
            reasons.append(f"Context pressure {pressure:.2%} >= {t.optimization_context_pressure:.0%}.")

        # 3. Rate-limit headroom check
        headroom = snapshot.rate_limit_headroom
        if headroom is not None:
            if headroom <= t.shutdown_rate_limit_headroom:
                candidate = self._max_mode(candidate, ExecutionMode.SAFE_SHUTDOWN)
                reasons.append(f"Rate-limit headroom {headroom:.2%} <= {t.shutdown_rate_limit_headroom:.0%}.")
            elif headroom <= t.completion_rate_limit_headroom:
                candidate = self._max_mode(candidate, ExecutionMode.COMPLETION_PRIORITY)
                reasons.append(
                    f"Rate-limit headroom {headroom:.2%} <= {t.completion_rate_limit_headroom:.0%}."
                )

        # 4. Budget runway check (effective_remaining / estimated_cost)
        effective_remaining = snapshot.effective_remaining_tokens
        if effective_remaining is not None:
            runway = effective_remaining / max(1, next_step_estimated_cost)
            if runway < t.shutdown_runway_ratio:
                candidate = self._max_mode(candidate, ExecutionMode.SAFE_SHUTDOWN)
                reasons.append(
                    f"Budget runway {runway:.2f}x < {t.shutdown_runway_ratio:.2f}x "
                    f"(effective={effective_remaining}, step_cost={next_step_estimated_cost})."
                )
            elif runway < t.completion_runway_ratio:
                candidate = self._max_mode(candidate, ExecutionMode.COMPLETION_PRIORITY)
                reasons.append(f"Budget runway {runway:.2f}x < {t.completion_runway_ratio:.2f}x.")
            elif runway < t.optimization_runway_ratio:
                candidate = self._max_mode(candidate, ExecutionMode.RESOURCE_OPTIMIZATION)
                reasons.append(f"Budget runway {runway:.2f}x < {t.optimization_runway_ratio:.2f}x.")

        # 5. Hysteresis between NORMAL and RESOURCE_OPTIMIZATION
        if (
            current_mode == ExecutionMode.RESOURCE_OPTIMIZATION
            and candidate == ExecutionMode.NORMAL
        ):
            still_tight_pressure = pressure >= (t.optimization_context_pressure - 0.05)
            still_tight_runway = (
                effective_remaining is not None
                and (effective_remaining / max(1, next_step_estimated_cost))
                < (t.optimization_runway_ratio + t.hysteresis_margin)
            )
            if still_tight_pressure or still_tight_runway:
                candidate = ExecutionMode.RESOURCE_OPTIMIZATION
                reasons.append("Holding RESOURCE_OPTIMIZATION due to hysteresis buffer.")

        # 6. Monotonic narrowing lock for COMPLETION_PRIORITY / SAFE_SHUTDOWN
        if self.config.allow_monotonic_lock and current_mode.severity >= ExecutionMode.COMPLETION_PRIORITY.severity:
            if candidate.severity < current_mode.severity:
                candidate = current_mode
                reasons.append(f"Monotonic lock preserves {current_mode.value}.")

        if not reasons:
            reasons.append("All resource signals within normal operating thresholds.")

        return PolicyDecision(
            mode=candidate,
            reasons=reasons,
            allow_new_tasks=candidate in (ExecutionMode.NORMAL, ExecutionMode.RESOURCE_OPTIMIZATION),
            allow_execution=candidate != ExecutionMode.SAFE_SHUTDOWN,
        )

    @staticmethod
    def _max_mode(a: ExecutionMode, b: ExecutionMode) -> ExecutionMode:
        return a if a.severity >= b.severity else b
