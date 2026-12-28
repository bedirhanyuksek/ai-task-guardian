"""Domain-specific exception hierarchy for AI Task Guardian."""


class GuardianError(Exception):
    """Base exception for all AI Task Guardian errors."""


class BudgetExhaustedError(GuardianError):
    """Raised when remaining effective budget cannot cover safe execution."""


class CheckpointCorruptedError(GuardianError):
    """Raised when a checkpoint fails checksum or schema validation."""


class CheckpointNotFoundError(GuardianError):
    """Raised when no valid checkpoint exists for recovery."""


class VerificationFailedError(GuardianError):
    """Raised when a required test or build verification gate fails."""


class ProviderError(GuardianError):
    """Raised when an AI provider adapter encounters an unrecoverable error."""
