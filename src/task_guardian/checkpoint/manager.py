"""Atomic checkpoint writer with SHA-256 integrity hashing."""

import hashlib
import json
import os
from pathlib import Path

from task_guardian.checkpoint.git_snapshot import capture_git_snapshot
from task_guardian.checkpoint.store import CheckpointStore
from task_guardian.core.config import GuardianConfig
from task_guardian.core.models import Checkpoint


def compute_checkpoint_checksum(checkpoint: Checkpoint) -> str:
    """Compute deterministic SHA-256 checksum over checkpoint payload (excluding checksum field)."""
    payload = checkpoint.model_dump(mode="json", exclude={"checksum_sha256"})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def atomic_write_text(target: Path, content: str) -> None:
    """Atomically write text to target using temp file + fsync + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.{os.getpid()}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(content)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, target)


class CheckpointManager:
    """Persists checkpoints atomically to disk and registers them in SQLite."""

    def __init__(self, config: GuardianConfig) -> None:
        self.config = config
        self.store = CheckpointStore(config.db_path)

    def save(self, checkpoint: Checkpoint, *, capture_git: bool = True) -> Checkpoint:
        """Attach Git snapshot (if in repo), compute checksum, and save atomically."""
        if capture_git and checkpoint.git_snapshot is None:
            diffs_dir = self.config.state_dir / "diffs"
            git_snap = capture_git_snapshot(
                self.config.project_root,
                diff_output_dir=diffs_dir,
                tag=f"{checkpoint.session_id}_{checkpoint.checkpoint_id}",
            )
            if git_snap is not None:
                checkpoint = checkpoint.model_copy(update={"git_snapshot": git_snap})

        checksum = compute_checkpoint_checksum(checkpoint)
        sealed = checkpoint.model_copy(update={"checksum_sha256": checksum})

        ckpt_file = self.config.checkpoints_dir / f"{sealed.session_id}_{sealed.checkpoint_id}.json"
        atomic_write_text(ckpt_file, sealed.model_dump_json(indent=2))

        self.store.record_checkpoint(
            checkpoint_id=sealed.checkpoint_id,
            session_id=sealed.session_id,
            task_id=sealed.task_id,
            execution_mode=sealed.execution_mode.value,
            execution_state=sealed.execution_state,
            file_path=ckpt_file,
            checksum_sha256=sealed.checksum_sha256,
            created_at=sealed.created_at.isoformat(),
        )
        return sealed
