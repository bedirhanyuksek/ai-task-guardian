"""Deterministic MockProvider for testing, simulation, and offline demos."""

from task_guardian.core.enums import ExecutionMode, ResourceConfidence
from task_guardian.core.models import TaskStep
from task_guardian.providers.base import ProviderAdapter, ProviderCapabilities, ProviderResponse


class MockProvider(ProviderAdapter):
    """Simulates provider responses, token usage, and mode-aware prompt compression."""

    def __init__(
        self,
        *,
        tokens_per_step: int = 2_500,
        simulated_tpm_limit: int = 50_000,
    ) -> None:
        self._tokens_per_step = tokens_per_step
        self._simulated_tpm_limit = simulated_tpm_limit
        self._remaining_tpm = simulated_tpm_limit

    @property
    def name(self) -> str:
        return "mock"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_token_usage=True,
            supports_rate_limit_headers=True,
            supports_account_quota_query=False,
            supports_server_pause=False,
            supports_local_resume=True,
        )

    def execute_step(self, step: TaskStep, mode: ExecutionMode) -> ProviderResponse:
        # In RESOURCE_OPTIMIZATION or COMPLETION_PRIORITY, simulate shorter prompt/output.
        scale = 0.7 if mode in (ExecutionMode.RESOURCE_OPTIMIZATION, ExecutionMode.COMPLETION_PRIORITY) else 1.0
        input_tokens = int(self._tokens_per_step * 0.6 * scale)
        output_tokens = int(self._tokens_per_step * 0.4 * scale)
        self._remaining_tpm = max(0, self._remaining_tpm - (input_tokens + output_tokens))

        return ProviderResponse(
            content=f"[mock:{mode.value}] Completed work for step '{step.step_id}: {step.title}'",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            rate_limit_remaining=self._remaining_tpm,
            rate_limit_limit=self._simulated_tpm_limit,
            confidence=ResourceConfidence.EXACT,
        )
