"""Durable SQLite audit journal for bulk Git operations."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path


class OperationJournalError(RuntimeError):
    """A journal transition could not be completed safely."""


class OperationBatchStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"
    NEEDS_REVIEW = "needs-review"


class OperationItemStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NEEDS_REVIEW = "needs-review"
    NOT_STARTED = "not-started"
    SKIPPED = "skipped"
    NOT_SELECTED = "not-selected"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True, slots=True)
class OperationJournalEntry:
    repository_id: str
    repository_name: str
    worktree_path: str
    branch: str
    upstream: str
    action: str
    snapshot: dict[str, object]


@dataclass(frozen=True, slots=True)
class JournalItem:
    id: str
    batch_id: str
    ordinal: int
    repository_id: str
    repository_name: str
    worktree_path: Path
    branch: str
    upstream: str
    action: str
    status: OperationItemStatus
    created_at: str
    started_at: str | None
    finished_at: str | None
    message: str | None
    snapshot: dict[str, object]


@dataclass(frozen=True, slots=True)
class OperationBatch:
    id: str
    operation: str
    status: OperationBatchStatus
    created_at: str
    finished_at: str | None
    items: tuple[JournalItem, ...]


class OperationJournal:
    """Persistent batch/item state stored apart from registered repositories."""

    SCHEMA_VERSION = 1

    def __init__(self, database: str | Path) -> None:
        self.database = Path(database).expanduser().absolute()
        if self.database.exists() and self.database.is_dir():
            raise OperationJournalError(f"Journal path is a directory: {self.database}")
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.database, timeout=10.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("PRAGMA synchronous = FULL")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        try:
            with self._connection() as connection:
                connection.execute("PRAGMA journal_mode = WAL")
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version > self.SCHEMA_VERSION:
                    raise OperationJournalError(
                        f"Journal schema {version} is newer than supported schema {self.SCHEMA_VERSION}"
                    )
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS operation_batches (
                        id TEXT PRIMARY KEY,
                        operation TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        finished_at TEXT
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS operation_items (
                        id TEXT PRIMARY KEY,
                        batch_id TEXT NOT NULL REFERENCES operation_batches(id) ON DELETE CASCADE,
                        ordinal INTEGER NOT NULL,
                        repository_id TEXT NOT NULL,
                        repository_name TEXT NOT NULL,
                        worktree_path TEXT NOT NULL,
                        branch TEXT NOT NULL,
                        upstream TEXT NOT NULL,
                        action TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        started_at TEXT,
                        finished_at TEXT,
                        message TEXT,
                        snapshot_json TEXT NOT NULL,
                        UNIQUE(batch_id, ordinal)
                    )
                """)
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS operation_items_batch_idx ON operation_items(batch_id, ordinal)"
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS operation_items_status_idx ON operation_items(status)"
                )
                connection.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
        except OperationJournalError:
            raise
        except sqlite3.Error as exc:
            raise OperationJournalError(f"Could not initialize operation journal: {exc}") from exc

    def create_batch(
        self,
        operation: str,
        entries: tuple[OperationJournalEntry, ...] | list[OperationJournalEntry],
    ) -> OperationBatch:
        """Atomically persist a batch and all selected items before any Git operation."""
        if not isinstance(operation, str) or not operation.strip():
            raise ValueError("operation must be a non-empty string")
        normalized = tuple(entries)
        if not normalized:
            raise ValueError("a journal batch must contain at least one item")
        if any(not isinstance(entry, OperationJournalEntry) for entry in normalized):
            raise TypeError("entries must contain only OperationJournalEntry values")

        batch_id = uuid.uuid4().hex
        created_at = _now()
        try:
            with self._connection() as connection:
                connection.execute(
                    "INSERT INTO operation_batches(id, operation, status, created_at) VALUES (?, ?, ?, ?)",
                    (batch_id, operation.strip(), OperationBatchStatus.PENDING.value, created_at),
                )
                for ordinal, entry in enumerate(normalized):
                    item_id = uuid.uuid4().hex
                    snapshot = json.dumps(entry.snapshot, sort_keys=True, separators=(",", ":"))
                    connection.execute(
                        """INSERT INTO operation_items
                           (id, batch_id, ordinal, repository_id, repository_name, worktree_path,
                            branch, upstream, action, status, created_at, snapshot_json)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            item_id, batch_id, ordinal, entry.repository_id, entry.repository_name,
                            entry.worktree_path, entry.branch, entry.upstream, entry.action,
                            OperationItemStatus.PENDING.value, created_at, snapshot,
                        ),
                    )
        except (TypeError, ValueError):
            raise
        except sqlite3.Error as exc:
            raise OperationJournalError(f"Could not create operation batch: {exc}") from exc

        batch = self.get_batch(batch_id)
        if batch is None:
            raise OperationJournalError("Created operation batch could not be read back")
        return batch

    def mark_running(self, item_id: str) -> JournalItem:
        """Commit the running state immediately before the first external Git operation."""
        now = _now()
        try:
            with self._connection() as connection:
                cursor = connection.execute(
                    """UPDATE operation_items SET status = ?, started_at = ?
                       WHERE id = ? AND status = ?""",
                    (OperationItemStatus.RUNNING.value, now, item_id, OperationItemStatus.PENDING.value),
                )
                if cursor.rowcount != 1:
                    raise OperationJournalError("Only a pending item can transition to running")
                row = connection.execute(
                    "SELECT batch_id FROM operation_items WHERE id = ?", (item_id,)
                ).fetchone()
                if row is None:
                    raise OperationJournalError("Journal item disappeared during transition")
                connection.execute(
                    "UPDATE operation_batches SET status = ?, finished_at = NULL WHERE id = ?",
                    (OperationBatchStatus.RUNNING.value, row["batch_id"]),
                )
        except OperationJournalError:
            raise
        except sqlite3.Error as exc:
            raise OperationJournalError(f"Could not start journal item: {exc}") from exc
        item = self.get_item(item_id)
        if item is None:
            raise OperationJournalError("Running journal item could not be read back")
        return item

    def finish_item(
        self,
        item_id: str,
        status: OperationItemStatus,
        message: str,
    ) -> JournalItem:
        terminal = {
            OperationItemStatus.SUCCEEDED,
            OperationItemStatus.FAILED,
            OperationItemStatus.NEEDS_REVIEW,
            OperationItemStatus.NOT_STARTED,
            OperationItemStatus.SKIPPED,
            OperationItemStatus.NOT_SELECTED,
            OperationItemStatus.INTERRUPTED,
        }
        if not isinstance(status, OperationItemStatus) or status not in terminal:
            raise ValueError("status must be a terminal OperationItemStatus")
        if not isinstance(message, str):
            raise TypeError("message must be a string")
        now = _now()
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT batch_id, status FROM operation_items WHERE id = ?", (item_id,)
                ).fetchone()
                if row is None:
                    raise OperationJournalError("Journal item does not exist")
                current = OperationItemStatus(row["status"])
                if current not in {OperationItemStatus.PENDING, OperationItemStatus.RUNNING}:
                    raise OperationJournalError(f"Cannot finish item currently marked {current.value}")
                connection.execute(
                    "UPDATE operation_items SET status = ?, finished_at = ?, message = ? WHERE id = ?",
                    (status.value, now, message, item_id),
                )
                self._refresh_batch_status(connection, row["batch_id"])
        except OperationJournalError:
            raise
        except sqlite3.Error as exc:
            raise OperationJournalError(f"Could not finish journal item: {exc}") from exc
        item = self.get_item(item_id)
        if item is None:
            raise OperationJournalError("Finished journal item could not be read back")
        return item

    def mark_interrupted(self, item_id: str, message: str) -> JournalItem:
        """Mark an abandoned operation as requiring inspection; never replay it."""
        return self.finish_item(item_id, OperationItemStatus.INTERRUPTED, message)

    def get_item(self, item_id: str) -> JournalItem | None:
        try:
            with self._connection() as connection:
                row = connection.execute("SELECT * FROM operation_items WHERE id = ?", (item_id,)).fetchone()
            return self._item(row) if row is not None else None
        except (sqlite3.Error, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise OperationJournalError(f"Could not read journal item: {exc}") from exc

    def get_batch(self, batch_id: str) -> OperationBatch | None:
        try:
            with self._connection() as connection:
                batch = connection.execute(
                    "SELECT * FROM operation_batches WHERE id = ?", (batch_id,)
                ).fetchone()
                if batch is None:
                    return None
                rows = connection.execute(
                    "SELECT * FROM operation_items WHERE batch_id = ? ORDER BY ordinal", (batch_id,)
                ).fetchall()
            return OperationBatch(
                id=batch["id"],
                operation=batch["operation"],
                status=OperationBatchStatus(batch["status"]),
                created_at=batch["created_at"],
                finished_at=batch["finished_at"],
                items=tuple(self._item(row) for row in rows),
            )
        except (sqlite3.Error, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise OperationJournalError(f"Could not read operation batch: {exc}") from exc

    def list_running_items(self) -> tuple[JournalItem, ...]:
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    "SELECT * FROM operation_items WHERE status = ? ORDER BY created_at, batch_id, ordinal",
                    (OperationItemStatus.RUNNING.value,),
                ).fetchall()
            return tuple(self._item(row) for row in rows)
        except (sqlite3.Error, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise OperationJournalError(f"Could not list running items: {exc}") from exc

    @staticmethod
    def _refresh_batch_status(connection: sqlite3.Connection, batch_id: str) -> None:
        rows = connection.execute(
            "SELECT status FROM operation_items WHERE batch_id = ?", (batch_id,)
        ).fetchall()
        statuses = [OperationItemStatus(row["status"]) for row in rows]
        if OperationItemStatus.RUNNING in statuses:
            batch_status = OperationBatchStatus.RUNNING
        elif OperationItemStatus.PENDING in statuses:
            batch_status = OperationBatchStatus.PENDING
        elif any(status in statuses for status in {
            OperationItemStatus.NEEDS_REVIEW, OperationItemStatus.INTERRUPTED,
        }):
            batch_status = OperationBatchStatus.NEEDS_REVIEW
        else:
            participants = [
                status for status in statuses
                if status is not OperationItemStatus.NOT_SELECTED
            ]
            if not participants or all(status in {
                OperationItemStatus.SUCCEEDED, OperationItemStatus.SKIPPED,
            } for status in participants):
                batch_status = OperationBatchStatus.COMPLETED
            elif all(status in {
                OperationItemStatus.NOT_STARTED, OperationItemStatus.SKIPPED,
            } for status in participants):
                batch_status = OperationBatchStatus.CANCELLED
            elif OperationItemStatus.NOT_STARTED in participants or OperationItemStatus.SUCCEEDED in participants:
                batch_status = OperationBatchStatus.PARTIAL
            elif OperationItemStatus.FAILED in participants:
                batch_status = OperationBatchStatus.FAILED
            else:
                batch_status = OperationBatchStatus.FAILED
        finished_at = None if batch_status in {
            OperationBatchStatus.PENDING, OperationBatchStatus.RUNNING,
        } else _now()
        connection.execute(
            "UPDATE operation_batches SET status = ?, finished_at = ? WHERE id = ?",
            (batch_status.value, finished_at, batch_id),
        )

    @staticmethod
    def _item(row: sqlite3.Row) -> JournalItem:
        return JournalItem(
            id=row["id"], batch_id=row["batch_id"], ordinal=row["ordinal"],
            repository_id=row["repository_id"], repository_name=row["repository_name"],
            worktree_path=Path(row["worktree_path"]), branch=row["branch"],
            upstream=row["upstream"], action=row["action"],
            status=OperationItemStatus(row["status"]), created_at=row["created_at"],
            started_at=row["started_at"], finished_at=row["finished_at"],
            message=row["message"], snapshot=json.loads(row["snapshot_json"]),
        )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
