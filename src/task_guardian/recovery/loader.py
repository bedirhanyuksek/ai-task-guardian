"""Verifies checkpoint integrity and falls back to the latest valid checkpoint."""

from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from task_guardian.checkpoint.manager import compute_checkpoint_checksum
from task_guardian.checkpoint.store import CheckpointStore
from task_guardian.core.config import GuardianConfig
from task_guardian.core.exceptions import CheckpointCorruptedError, CheckpointNotFoundError
from task_guardian.core.models import Checkpoint


@dataclass(frozen=True)
class RecoveryOutcome:
    """Recovered checkpoint along with any warnings about skipped corrupted files."""

    checkpoint: Checkpoint
    recovered_from_fallback: bool = False
    warnings: list[str] = field(default_factory=list)


class RecoveryLoader:
    """Loads and verifies checkpoints, falling back to earlier valid ones on corruption."""

    def __init__(self, config: GuardianConfig) -> None:
        self.config = config
        self.store = CheckpointStore(config.db_path)

    def load_file(self, file_path: Path, expected_checksum: str | None = None) -> Checkpoint:
        """Read and verify a single checkpoint JSON file."""
        if not file_path.exists():
            raise CheckpointNotFoundError(f"Checkpoint file missing: {file_path}")
        try:
            raw = file_path.read_text(encoding="utf-8")
            ckpt = Checkpoint.model_validate_json(raw)
        except (OSError, ValidationError, ValueError) as exc:
            raise CheckpointCorruptedError(f"Invalid checkpoint payload in {file_path}: {exc}") from exc

        actual_checksum = compute_checkpoint_checksum(ckpt)
        if ckpt.checksum_sha256 != actual_checksum:
            raise CheckpointCorruptedError(
                f"Checksum mismatch in {file_path}: expected {ckpt.checksum_sha256}, got {actual_checksum}"
            )
        if expected_checksum and ckpt.checksum_sha256 != expected_checksum:
            raise CheckpointCorruptedError(
                f"Store checksum mismatch for {file_path}"
            )
        return ckpt

    def load_latest(self, session_id: str | None = None) -> RecoveryOutcome:
        """Load the newest valid checkpoint, falling back if the newest is corrupted."""
        records = self.store.list_checkpoints(session_id=session_id)
        if not records:
            raise CheckpointNotFoundError("No checkpoints recorded in store.")

        warnings: list[str] = []
        for idx, rec in enumerate(records):
            path = Path(rec["file_path"])
            try:
                ckpt = self.load_file(path, expected_checksum=rec["checksum_sha256"])
                return RecoveryOutcome(
                    checkpoint=ckpt,
                    recovered_from_fallback=(idx > 0),
                    warnings=warnings,
                )
            except (CheckpointCorruptedError, CheckpointNotFoundError) as exc:
                warnings.append(f"Skipped {rec['checkpoint_id']} ({path.name}): {exc}")

        raise CheckpointCorruptedError(
            "All recorded checkpoints are missing or corrupted: " + "; ".join(warnings)
        )
