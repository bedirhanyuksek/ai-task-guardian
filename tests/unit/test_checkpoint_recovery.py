"""Unit tests for atomic checkpointing, SHA-256 verification, and corruption recovery."""

from pathlib import Path

import pytest

from task_guardian.checkpoint.manager import CheckpointManager
from task_guardian.core.config import GuardianConfig
from task_guardian.core.enums import ExecutionMode, ResourceConfidence
from task_guardian.core.exceptions import CheckpointCorruptedError
from task_guardian.core.models import Checkpoint, ResourceSnapshot
from task_guardian.recovery.loader import RecoveryLoader


def _make_ckpt(ckpt_id: str, session_id: str = "sess_1") -> Checkpoint:
    return Checkpoint(
        checkpoint_id=ckpt_id,
        session_id=session_id,
        task_id="task_1",
        task_description="Test checkpoint persistence",
        execution_mode=ExecutionMode.NORMAL,
        resource_snapshot=ResourceSnapshot(
            input_tokens=500,
            output_tokens=200,
            session_budget_tokens=10_000,
            confidence=ResourceConfidence.EXACT,
        ),
    )


def test_atomic_checkpoint_save_and_verify(tmp_path: Path) -> None:
    config = GuardianConfig(project_root=tmp_path)
    manager = CheckpointManager(config)
    saved = manager.save(_make_ckpt("ckpt_0001"), capture_git=False)

    assert saved.checksum_sha256
    outcome = RecoveryLoader(config).load_latest(session_id="sess_1")
    assert outcome.recovered_from_fallback is False
    assert outcome.checkpoint.checkpoint_id == "ckpt_0001"


def test_recovery_falls_back_when_latest_checkpoint_corrupted(tmp_path: Path) -> None:
    config = GuardianConfig(project_root=tmp_path)
    manager = CheckpointManager(config)
    manager.save(_make_ckpt("ckpt_0001"), capture_git=False)
    manager.save(_make_ckpt("ckpt_0002"), capture_git=False)

    # Corrupt ckpt_0002 on disk
    bad_file = config.checkpoints_dir / "sess_1_ckpt_0002.json"
    bad_file.write_text("{corrupted json", encoding="utf-8")

    outcome = RecoveryLoader(config).load_latest(session_id="sess_1")
    assert outcome.recovered_from_fallback is True
    assert outcome.checkpoint.checkpoint_id == "ckpt_0001"
    assert len(outcome.warnings) == 1


def test_tampered_checksum_raises_corrupted_error(tmp_path: Path) -> None:
    config = GuardianConfig(project_root=tmp_path)
    manager = CheckpointManager(config)
    manager.save(_make_ckpt("ckpt_0001"), capture_git=False)

    ckpt_file = config.checkpoints_dir / "sess_1_ckpt_0001.json"
    tampered = ckpt_file.read_text(encoding="utf-8").replace(
        "Test checkpoint persistence", "Tampered description"
    )
    ckpt_file.write_text(tampered, encoding="utf-8")

    with pytest.raises(CheckpointCorruptedError):
        RecoveryLoader(config).load_latest(session_id="sess_1")
