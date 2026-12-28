"""Core data models, enums, configuration, and exceptions for AI Task Guardian."""

from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import (
    CompletionOutcome,
    ExecutionMode,
    ResourceConfidence,
    TaskStatus,
)
from task_guardian.core.exceptions import (
    BudgetExhaustedError,
    CheckpointCorruptedError,
    CheckpointNotFoundError,
    GuardianError,
    ProviderError,
    VerificationFailedError,
)
from task_guardian.core.models import (
    Checkpoint,
    GitSnapshot,
    ResourceSnapshot,
    ShutdownReport,
    TaskStep,
    VerificationResult,
)

__all__ = [
    "BudgetExhaustedError",
    "Checkpoint",
    "CheckpointCorruptedError",
    "CheckpointNotFoundError",
    "CompletionOutcome",
    "ExecutionMode",
    "GitSnapshot",
    "GuardianConfig",
    "GuardianError",
    "ProviderError",
    "ResourceConfidence",
    "ResourceSnapshot",
    "ShutdownReport",
    "TaskStep",
    "TaskStatus",
    "VerificationFailedError",
    "VerificationResult",
]
