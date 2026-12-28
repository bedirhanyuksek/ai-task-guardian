"""Configuration schema for AI Task Guardian."""

from pathlib import Path
from pydantic import BaseModel, Field


class PolicyThresholds(BaseModel):
    """Multi-signal thresholds controlling adaptive mode transitions."""

    # Budget runway ratio = effective_remaining / estimated_next_step_cost
    optimization_runway_ratio: float = Field(default=3.0, ge=1.0)
    completion_runway_ratio: float = Field(default=1.8, ge=1.0)
    shutdown_runway_ratio: float = Field(default=1.0, ge=0.0)

    # Context window pressure = context_used / context_max
    optimization_context_pressure: float = Field(default=0.65, gt=0.0, lt=1.0)
    completion_context_pressure: float = Field(default=0.82, gt=0.0, lt=1.0)
    shutdown_context_pressure: float = Field(default=0.92, gt=0.0, le=1.0)

    # Rate-limit headroom ratio = remaining_limit / max_limit
    completion_rate_limit_headroom: float = Field(default=0.15, ge=0.0, le=1.0)
    shutdown_rate_limit_headroom: float = Field(default=0.05, ge=0.0, le=1.0)

    # Hysteresis buffer to prevent oscillation between NORMAL and RESOURCE_OPTIMIZATION
    hysteresis_margin: float = Field(default=0.25, ge=0.0)

    # Failure anomaly threshold (consecutive or recent failure ratio)
    max_consecutive_failures: int = Field(default=3, ge=1)


class GuardianConfig(BaseModel):
    """Top-level runtime configuration for a Guardian session."""

    project_root: Path = Field(default_factory=Path.cwd)
    state_dir_name: str = Field(default=".guardian")
    session_budget_tokens: int | None = Field(default=100_000, gt=0)
    context_max_tokens: int = Field(default=200_000, gt=0)
    base_shutdown_reserve_tokens: int = Field(default=4_000, ge=500)
    per_file_verify_reserve_tokens: int = Field(default=500, ge=0)
    unknown_quota_safety_factor: float = Field(default=0.80, gt=0.0, le=1.0)
    allow_monotonic_lock: bool = Field(default=True)
    thresholds: PolicyThresholds = Field(default_factory=PolicyThresholds)

    @property
    def state_dir(self) -> Path:
        """Directory storing SQLite DB, checkpoints, and diff patches."""
        return self.project_root / self.state_dir_name

    @property
    def checkpoints_dir(self) -> Path:
        """Directory storing atomic JSON checkpoint files."""
        return self.state_dir / "checkpoints"

    @property
    def db_path(self) -> Path:
        """Path to local SQLite persistence database."""
        return self.state_dir / "guardian.db"
