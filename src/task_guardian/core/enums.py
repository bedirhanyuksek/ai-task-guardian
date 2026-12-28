"""Core enumerations for execution modes, task states, and telemetry confidence."""

from enum import Enum


class ExecutionMode(str, Enum):
    """Adaptive execution modes ordered from least to most restrictive."""

    NORMAL = "normal"
    RESOURCE_OPTIMIZATION = "resource_optimization"
    COMPLETION_PRIORITY = "completion_priority"
    SAFE_SHUTDOWN = "safe_shutdown"

    @property
    def severity(self) -> int:
        """Numeric severity level used for monotonic mode narrowing."""
        order = {
            ExecutionMode.NORMAL: 0,
            ExecutionMode.RESOURCE_OPTIMIZATION: 1,
            ExecutionMode.COMPLETION_PRIORITY: 2,
            ExecutionMode.SAFE_SHUTDOWN: 3,
        }
        return order[self]


class TaskStatus(str, Enum):
    """Lifecycle states of an individual task step."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    PAUSED_SAFE = "paused_safe"


class ResourceConfidence(str, Enum):
    """Reliability level of reported quota/usage telemetry."""

    EXACT = "exact"
    HEADER_DERIVED = "header_derived"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"


class CompletionOutcome(str, Enum):
    """Honest final outcome of an execution session."""

    COMPLETED = "completed"
    PARTIAL_SAFE_SHUTDOWN = "partial_safe_shutdown"
    FAILED_SAFE_SHUTDOWN = "failed_safe_shutdown"
