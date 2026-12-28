"""SQLite WAL-mode persistence for checkpoint index and session metadata."""

import sqlite3
from pathlib import Path


class CheckpointStore:
    """Local SQLite metadata store for sessions and checkpoint pointers."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    checkpoint_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    execution_mode TEXT NOT NULL,
                    execution_state TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    checksum_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_checkpoints_session_created
                ON checkpoints (session_id, id DESC)
                """
            )

    def record_checkpoint(
        self,
        *,
        checkpoint_id: str,
        session_id: str,
        task_id: str,
        execution_mode: str,
        execution_state: str,
        file_path: Path,
        checksum_sha256: str,
        created_at: str,
    ) -> None:
        """Insert a checkpoint metadata record."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO checkpoints (
                    checkpoint_id, session_id, task_id, execution_mode,
                    execution_state, file_path, checksum_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    checkpoint_id,
                    session_id,
                    task_id,
                    execution_mode,
                    execution_state,
                    str(file_path),
                    checksum_sha256,
                    created_at,
                ),
            )

    def list_checkpoints(self, session_id: str | None = None) -> list[dict[str, str]]:
        """Return checkpoint records ordered newest-first."""
        with self._connect() as conn:
            if session_id:
                rows = conn.execute(
                    "SELECT * FROM checkpoints WHERE session_id = ? ORDER BY id DESC",
                    (session_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM checkpoints ORDER BY id DESC"
                ).fetchall()
            return [dict(row) for row in rows]
