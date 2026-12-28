"""Real-time token, context, and rate-limit tracker."""

from datetime import datetime
from statistics import mean

from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ResourceConfidence
from task_guardian.core.models import ResourceSnapshot


class ResourceTracker:
    """Tracks actual vs estimated resource consumption without fabricating unknown quotas."""

    def __init__(self, config: GuardianConfig, provider_name: str = "unknown") -> None:
        self.config = config
        self.provider_name = provider_name
        self.input_tokens: int = 0
        self.output_tokens: int = 0
        self.cached_tokens: int = 0
        self.context_used_tokens: int = 0
        self.provider_remaining_tokens: int | None = None
        self.rate_limit_remaining: int | None = None
        self.rate_limit_limit: int | None = None
        self.rate_limit_reset_at: datetime | None = None
        self.confidence: ResourceConfidence = (
            ResourceConfidence.ESTIMATED
            if config.session_budget_tokens is not None
            else ResourceConfidence.UNKNOWN
        )
        self._step_cost_ratios: list[float] = []
        self._consecutive_failures: int = 0

    def record_usage(
        self,
        *,
        input_tokens: int,
        output_tokens: int,
        cached_tokens: int = 0,
        context_used_tokens: int | None = None,
        estimated_tokens: int | None = None,
        confidence: ResourceConfidence | None = None,
    ) -> None:
        """Record token consumption from a provider call."""
        self.input_tokens += max(0, input_tokens)
        self.output_tokens += max(0, output_tokens)
        self.cached_tokens += max(0, cached_tokens)
        if context_used_tokens is not None:
            self.context_used_tokens = max(0, context_used_tokens)
        else:
            self.context_used_tokens = max(self.context_used_tokens, input_tokens + output_tokens)

        if estimated_tokens and estimated_tokens > 0:
            actual = max(0, input_tokens + output_tokens)
            self._step_cost_ratios.append(actual / estimated_tokens)

        if confidence is not None:
            self.confidence = confidence

    def update_rate_limits(
        self,
        *,
        provider_remaining_tokens: int | None = None,
        rate_limit_remaining: int | None = None,
        rate_limit_limit: int | None = None,
        rate_limit_reset_at: datetime | None = None,
        confidence: ResourceConfidence = ResourceConfidence.HEADER_DERIVED,
    ) -> None:
        """Update rate-limit telemetry from provider headers when available."""
        if provider_remaining_tokens is not None:
            self.provider_remaining_tokens = max(0, provider_remaining_tokens)
        if rate_limit_remaining is not None:
            self.rate_limit_remaining = max(0, rate_limit_remaining)
        if rate_limit_limit is not None and rate_limit_limit > 0:
            self.rate_limit_limit = rate_limit_limit
        if rate_limit_reset_at is not None:
            self.rate_limit_reset_at = rate_limit_reset_at
        self.confidence = confidence

    def record_step_outcome(self, *, success: bool) -> None:
        """Track consecutive failures for burn-rate anomaly detection."""
        if success:
            self._consecutive_failures = 0
        else:
            self._consecutive_failures += 1

    @property
    def consecutive_failures(self) -> int:
        """Number of consecutive failed step attempts."""
        return self._consecutive_failures

    @property
    def burn_rate_multiplier(self) -> float:
        """Rolling average ratio of actual-to-estimated cost, clamped safely."""
        if not self._step_cost_ratios:
            return 1.0
        recent = self._step_cost_ratios[-5:]
        return max(0.5, min(3.0, mean(recent)))

    def snapshot(self, shutdown_reserve_tokens: int) -> ResourceSnapshot:
        """Produce an immutable point-in-time ResourceSnapshot."""
        return ResourceSnapshot(
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cached_tokens=self.cached_tokens,
            session_budget_tokens=self.config.session_budget_tokens,
            provider_remaining_tokens=self.provider_remaining_tokens,
            shutdown_reserve_tokens=shutdown_reserve_tokens,
            context_used_tokens=self.context_used_tokens,
            context_max_tokens=self.config.context_max_tokens,
            rate_limit_remaining=self.rate_limit_remaining,
            rate_limit_limit=self.rate_limit_limit,
            rate_limit_reset_at=self.rate_limit_reset_at,
            confidence=self.confidence,
            provider_name=self.provider_name,
        )

    @classmethod
    def from_snapshot(
        cls,
        config: GuardianConfig,
        snapshot: ResourceSnapshot,
        *,
        carry_over_usage: bool = False,
    ) -> "ResourceTracker":
        """Restore a ResourceTracker from a saved ResourceSnapshot.

        When ``carry_over_usage`` is False (default for a fresh resumed session
        with a new budget), token usage counters start at 0 while preserving
        provider identity and rate-limit metadata if available.
        When ``carry_over_usage`` is True, accumulated token and context usage
        from the snapshot are preserved.
        """
        tracker = cls(config, provider_name=snapshot.provider_name)
        if carry_over_usage:
            tracker.input_tokens = snapshot.input_tokens
            tracker.output_tokens = snapshot.output_tokens
            tracker.cached_tokens = snapshot.cached_tokens
            tracker.context_used_tokens = snapshot.context_used_tokens
            tracker.provider_remaining_tokens = snapshot.provider_remaining_tokens
            tracker.confidence = snapshot.confidence
        tracker.rate_limit_remaining = snapshot.rate_limit_remaining
        tracker.rate_limit_limit = snapshot.rate_limit_limit
        tracker.rate_limit_reset_at = snapshot.rate_limit_reset_at
        return tracker
