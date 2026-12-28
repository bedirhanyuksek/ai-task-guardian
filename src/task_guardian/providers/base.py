"""Abstract provider adapter interface and capability declaration."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from task_guardian.core.enums import ExecutionMode, ResourceConfidence
from task_guardian.core.models import TaskStep


@dataclass(frozen=True)
class ProviderCapabilities:
    """Explicitly declares what telemetry and control features a provider supports."""

    supports_token_usage: bool = True
    supports_rate_limit_headers: bool = False
    supports_account_quota_query: bool = False
    supports_server_pause: bool = False
    supports_local_resume: bool = True


@dataclass
class ProviderResponse:
    """Normalized response and telemetry returned by a provider call."""

    content: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int = 0
    provider_remaining_tokens: int | None = None
    rate_limit_remaining: int | None = None
    rate_limit_limit: int | None = None
    rate_limit_reset_at: datetime | None = None
    confidence: ResourceConfidence = ResourceConfidence.EXACT
    raw_metadata: dict[str, object] = field(default_factory=dict)


class ProviderAdapter(ABC):
    """Base interface for all AI provider integrations."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable provider identifier."""

    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Declare supported telemetry and lifecycle capabilities honestly."""

    @abstractmethod
    def execute_step(self, step: TaskStep, mode: ExecutionMode) -> ProviderResponse:
        """Execute a single task step under the given adaptive ExecutionMode."""

    def pause(self) -> bool:
        """Request provider-side pause if supported; otherwise local checkpoint handles it."""
        return False

    def resume(self) -> bool:
        """Resume provider-side session if supported; otherwise local recovery handles it."""
        return self.capabilities.supports_local_resume
