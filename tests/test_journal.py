from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from git_branch_manager.journal import (
    OperationBatchStatus,
    OperationItemStatus,
    OperationJournal,
    OperationJournalEntry,
    OperationJournalError,
)


def entry(name: str) -> OperationJournalEntry:
    return OperationJournalEntry(
        repository_id=f"repo-{name}",
        repository_name=f"Repository {name}",
        worktree_path=f"/projects/{name}",
        branch=f"branch-{name}",
        upstream=f"origin/branch-{name}",
        action="push",
        snapshot={"ahead": 1, "dirty": False},
    )


class OperationJournalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "operations.sqlite3"
        self.journal = OperationJournal(self.database)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_batch_and_preview_snapshot_persist_across_reopen(self) -> None:
        batch = self.journal.create_batch("bulk-sync", (entry("alpha"), entry("beta")))
        reopened = OperationJournal(self.database)
        stored = reopened.get_batch(batch.id)
        self.assertEqual(stored.status, OperationBatchStatus.PENDING)
        self.assertEqual(len(stored.items), 2)
        self.assertEqual(stored.items[0].snapshot, {"ahead": 1, "dirty": False})
        self.assertEqual(stored.items[1].status, OperationItemStatus.PENDING)

    def test_running_transition_is_durable_and_cannot_be_started_twice(self) -> None:
        batch = self.journal.create_batch("bulk-sync", (entry("alpha"),))
        running = self.journal.mark_running(batch.items[0].id)
        self.assertEqual(running.status, OperationItemStatus.RUNNING)
        self.assertEqual(self.journal.get_batch(batch.id).status, OperationBatchStatus.RUNNING)
        reopened = OperationJournal(self.database)
        self.assertEqual(reopened.list_running_items()[0].id, running.id)
        with self.assertRaises(OperationJournalError):
            reopened.mark_running(running.id)

    def test_interrupted_item_requires_review_and_is_not_replayed(self) -> None:
        batch = self.journal.create_batch("bulk-sync", (entry("alpha"),))
        self.journal.mark_running(batch.items[0].id)
        interrupted = self.journal.mark_interrupted(
            batch.items[0].id, "Process stopped before a result was recorded."
        )
        self.assertEqual(interrupted.status, OperationItemStatus.INTERRUPTED)
        self.assertEqual(self.journal.list_running_items(), ())
        self.assertEqual(self.journal.get_batch(batch.id).status, OperationBatchStatus.NEEDS_REVIEW)

    def test_skipped_and_unselected_items_complete(self) -> None:
        batch=self.journal.create_batch("bulk-sync",(entry("a"),entry("b")))
        self.journal.finish_item(batch.items[0].id,OperationItemStatus.SKIPPED,"already current")
        self.journal.finish_item(batch.items[1].id,OperationItemStatus.NOT_SELECTED,"not selected")
        self.assertEqual(self.journal.get_batch(batch.id).status,OperationBatchStatus.COMPLETED)

    def test_cancelled_batch_with_skips_and_unselected_items(self) -> None:
        batch=self.journal.create_batch("bulk-fetch",(entry("a"),entry("b"),entry("c")))
        self.journal.finish_item(batch.items[0].id,OperationItemStatus.SKIPPED,"no upstream")
        self.journal.finish_item(batch.items[1].id,OperationItemStatus.NOT_STARTED,"cancelled")
        self.journal.finish_item(batch.items[2].id,OperationItemStatus.NOT_SELECTED,"not selected")
        self.assertEqual(self.journal.get_batch(batch.id).status,OperationBatchStatus.CANCELLED)

    def test_batch_completes_only_after_every_item_is_terminal(self) -> None:
        batch = self.journal.create_batch("bulk-fetch", (entry("alpha"), entry("beta")))
        self.journal.mark_running(batch.items[0].id)
        self.journal.finish_item(batch.items[0].id, OperationItemStatus.SUCCEEDED, "Fetched.")
        self.assertEqual(self.journal.get_batch(batch.id).status, OperationBatchStatus.PENDING)
        self.journal.mark_running(batch.items[1].id)
        self.journal.finish_item(batch.items[1].id, OperationItemStatus.SUCCEEDED, "Fetched.")
        stored = self.journal.get_batch(batch.id)
        self.assertEqual(stored.status, OperationBatchStatus.COMPLETED)
        self.assertIsNotNone(stored.finished_at)


if __name__ == "__main__":
    unittest.main()
