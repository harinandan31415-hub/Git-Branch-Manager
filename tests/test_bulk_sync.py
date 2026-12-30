from __future__ import annotations

import tempfile
import unittest
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from git_branch_manager.bulk import BulkSyncCoordinator, BulkSyncError
from git_branch_manager.journal import (
    OperationBatchStatus, OperationItemStatus, OperationJournal, OperationJournalEntry,
)
from git_branch_manager.status import SyncAction, SyncPlan, SyncPlanItem
from git_branch_manager.sync import SyncOperation, SyncOperationResult


def item(name: str, action: SyncAction = SyncAction.PUSH) -> SyncPlanItem:
    return SyncPlanItem(
        repository_id=f"repo-{name}",
        repository_name=f"Repository {name}",
        worktree_path=Path(f"/projects/{name}"),
        branch=f"branch-{name}",
        upstream=f"origin/branch-{name}",
        dirty=False,
        ahead=1 if action is SyncAction.PUSH else 0,
        behind=1 if action is SyncAction.FAST_FORWARD else 0,
        action=action,
        reason="eligible test item",
        head="a" * 40,
        upstream_head="b" * 40,
    )


def result_for(plan_item: SyncPlanItem, success: bool = True) -> SyncOperationResult:
    operation = (
        SyncOperation.PUSH
        if plan_item.action is SyncAction.PUSH
        else SyncOperation.FAST_FORWARD
    )
    return SyncOperationResult(
        operation=operation,
        success=success,
        worktree_path=plan_item.worktree_path,
        branch=plan_item.branch,
        before=None,
        after=None,
        message="completed" if success else "simulated failure",
    )


class FakeSyncCoordinator:
    def __init__(
        self,
        items: tuple[SyncPlanItem, ...],
        failures: set[Path] | None = None,
        exceptions: set[Path] | None = None,
    ):
        self.items = {candidate.worktree_path: candidate for candidate in items}
        self.failures = failures or set()
        self.exceptions = exceptions or set()
        self.calls: list[tuple[Path, SyncAction, str | None, str | None, str | None, str | None, str | None]] = []
        self.refresh_calls: list[tuple[Path, str | None, str | None, str | None]] = []
        self.busy = False
        self.resolved_repository_ids = {
            candidate.worktree_path: candidate.repository_id for candidate in items
        }
        self.lock_calls: list[tuple[str, str]] = []

    def execute(
        self,
        path: Path,
        action: SyncAction,
        *,
        expected_repository_id: str | None = None,
        expected_branch: str | None = None,
        expected_upstream: str | None = None,
        expected_head: str | None = None,
        expected_upstream_head: str | None = None,
        on_started=None,
    ) -> SyncOperationResult:
        self.calls.append((
            path, action, expected_repository_id, expected_branch, expected_upstream,
            expected_head, expected_upstream_head,
        ))
        if on_started is not None:
            on_started()
        if path in self.exceptions:
            raise RuntimeError("simulated internal error")
        selected = self.items[path]
        return result_for(selected, success=path not in self.failures)

    def refresh_upstream(
        self,
        path: Path,
        *,
        expected_repository_id: str | None = None,
        expected_branch: str | None = None,
        expected_upstream: str | None = None,
        on_started=None,
    ) -> SyncOperationResult:
        self.refresh_calls.append((path, expected_repository_id, expected_branch, expected_upstream))
        if on_started is not None:
            on_started()
        selected = self.items[path]
        return SyncOperationResult(
            operation=SyncOperation.REFRESH_UPSTREAM,
            success=path not in self.failures,
            worktree_path=path,
            branch=selected.branch,
            before=None,
            after=None,
            message="fetched" if path not in self.failures else "fetch failed",
        )

    def _resolve_registered_worktree(self, path: Path):
        return (SimpleNamespace(id=self.resolved_repository_ids[path]), None, None)

    def _lock(self, record, branch):
        self.lock_calls.append((record.id, branch))
        if self.busy:
            from git_branch_manager.sync import SyncBusyError
            raise SyncBusyError("busy")
        return nullcontext()


class BulkSyncCoordinatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = OperationJournal(Path(self.temp.name) / "operations.sqlite3")
        self.first = item("alpha", SyncAction.PUSH)
        self.second = item("beta", SyncAction.FAST_FORWARD)
        self.third = item("gamma", SyncAction.PUSH)
        self.items = (self.first, self.second, self.third)
        self.plan = SyncPlan(self.items)
        self.executor = FakeSyncCoordinator(self.items)
        self.service = Mock()
        self.service.collect.return_value = ("status snapshot",)
        self.planner = Mock()
        self.planner.build.return_value = self.plan
        self.bulk = BulkSyncCoordinator(
            registry=object(),  # dependencies are injected for orchestration tests
            sync_coordinator=self.executor,
            status_service=self.service,
            planner=self.planner,
            journal=self.journal,
        )

    def test_preview_builds_from_one_status_snapshot(self) -> None:
        self.assertEqual(self.bulk.preview(), self.plan)
        self.service.collect.assert_called_once_with()
        self.planner.build.assert_called_once_with(("status snapshot",))

    def test_selected_items_execute_in_preview_order_and_bind_identity(self) -> None:
        outcome = self.bulk.execute(self.plan, (self.third, self.first))

        self.assertEqual(
            [call[0] for call in self.executor.calls],
            [self.first.worktree_path, self.third.worktree_path],
        )
        self.assertEqual(outcome.selected_items, (self.first, self.third))
        self.assertEqual(outcome.attempted, 2)
        self.assertEqual(outcome.succeeded, 2)
        self.assertEqual(outcome.failed, 0)
        self.assertEqual(
            self.executor.calls[0][2:],
            (
                self.first.repository_id, self.first.branch, self.first.upstream,
                self.first.head, self.first.upstream_head,
            ),
        )
        self.assertFalse(outcome.cancelled)
        batch = self.journal.get_batch(outcome.operation_id)
        self.assertEqual(batch.status, OperationBatchStatus.COMPLETED)
        self.assertEqual(
            [entry.status for entry in batch.items],
            [OperationItemStatus.SUCCEEDED, OperationItemStatus.SUCCEEDED],
        )
        self.assertEqual(batch.items[0].snapshot["head"], self.first.head)
        self.assertEqual(batch.items[0].snapshot["upstream_head"], self.first.upstream_head)

    def test_one_failed_branch_does_not_stop_later_branches(self) -> None:
        self.executor.failures.add(self.second.worktree_path)

        outcome = self.bulk.execute(self.plan, self.items)

        self.assertEqual(len(self.executor.calls), 3)
        self.assertEqual(outcome.attempted, 3)
        self.assertEqual(outcome.succeeded, 2)
        self.assertEqual(outcome.failed, 1)
        self.assertEqual(
            [result.success for result in outcome.results],
            [True, False, True],
        )
        batch = self.journal.get_batch(outcome.operation_id)
        self.assertEqual(batch.status, OperationBatchStatus.NEEDS_REVIEW)
        self.assertEqual(batch.items[1].status, OperationItemStatus.NEEDS_REVIEW)

    def test_unexpected_branch_exception_is_isolated(self) -> None:
        self.executor.exceptions.add(self.second.worktree_path)

        outcome = self.bulk.execute(self.plan, self.items)

        self.assertEqual(len(self.executor.calls), 3)
        self.assertEqual(outcome.failed, 1)
        self.assertIn("Unexpected RuntimeError", outcome.results[1].message)
        batch = self.journal.get_batch(outcome.operation_id)
        self.assertEqual(batch.items[1].status, OperationItemStatus.NEEDS_REVIEW)

    def test_cancellation_stops_between_worktrees(self) -> None:
        calls = 0

        def cancel_after_first() -> bool:
            nonlocal calls
            calls += 1
            return calls == 2

        outcome = self.bulk.execute(
            self.plan,
            self.items,
            cancel_requested=cancel_after_first,
        )

        self.assertEqual(outcome.attempted, 1)
        self.assertEqual(outcome.not_started, (self.second, self.third))
        self.assertTrue(outcome.cancelled)
        self.assertEqual(len(self.executor.calls), 1)
        batch = self.journal.get_batch(outcome.operation_id)
        self.assertEqual(
            [entry.status for entry in batch.items],
            [OperationItemStatus.SUCCEEDED, OperationItemStatus.NOT_STARTED, OperationItemStatus.NOT_STARTED],
        )

    def test_fetch_only_refreshes_selected_upstreams_without_syncing(self) -> None:
        dirty = replace(self.first, dirty=True)
        preview = SyncPlan((dirty, self.second, self.third))
        outcome = self.bulk.fetch_only(preview, (self.third, dirty))

        self.assertEqual(outcome.attempted, 2)
        self.assertEqual(outcome.succeeded, 2)
        self.assertEqual(self.executor.calls, [])
        self.assertEqual(
            self.executor.refresh_calls,
            [
                (dirty.worktree_path, dirty.repository_id, dirty.branch, dirty.upstream),
                (self.third.worktree_path, self.third.repository_id, self.third.branch, self.third.upstream),
            ],
        )
        batch = self.journal.get_batch(outcome.operation_id)
        self.assertEqual(batch.operation, "bulk-fetch")
        self.assertEqual(batch.status, OperationBatchStatus.COMPLETED)
        self.assertTrue(batch.items[0].snapshot["dirty"])

    def test_fetch_only_requires_upstream_before_any_fetch(self) -> None:
        missing = replace(self.second, upstream=None)
        with self.assertRaises(BulkSyncError):
            self.bulk.fetch_only(SyncPlan((missing,)), (missing,))
        self.assertEqual(self.executor.refresh_calls, [])

    def test_recovery_marks_abandoned_running_item_without_retrying(self) -> None:
        entry = OperationJournalEntry(
            repository_id=self.first.repository_id,
            repository_name=self.first.repository_name,
            worktree_path=str(self.first.worktree_path),
            branch=self.first.branch,
            upstream=self.first.upstream,
            action="push",
            snapshot={"preview_action": "push"},
        )
        batch = self.journal.create_batch("bulk-sync", (entry,))
        self.journal.mark_running(batch.items[0].id)
        recovered = self.bulk.recover_interrupted()

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].status, OperationItemStatus.INTERRUPTED)
        self.assertEqual(self.executor.calls, [])
        self.assertEqual(self.journal.get_batch(batch.id).status, OperationBatchStatus.NEEDS_REVIEW)

    def test_recovery_does_not_reinterpret_entry_for_replacement_registration(self) -> None:
        entry = OperationJournalEntry(
            repository_id=self.first.repository_id,
            repository_name=self.first.repository_name,
            worktree_path=str(self.first.worktree_path),
            branch=self.first.branch,
            upstream=self.first.upstream,
            action="push",
            snapshot={"head": self.first.head, "upstream_head": self.first.upstream_head},
        )
        batch = self.journal.create_batch("bulk-sync", (entry,))
        self.journal.mark_running(batch.items[0].id)
        self.executor.resolved_repository_ids[self.first.worktree_path] = "replacement-registration"

        recovered = self.bulk.recover_interrupted()

        self.assertEqual(recovered, ())
        self.assertEqual(
            self.journal.get_batch(batch.id).items[0].status,
            OperationItemStatus.RUNNING,
        )
        # A replacement registration must not be used to acquire the lock for
        # or rewrite the old journal entry.
        self.assertEqual(self.executor.lock_calls, [])

    def test_recovery_leaves_item_alone_when_branch_lock_is_held(self) -> None:
        entry = OperationJournalEntry(
            repository_id=self.first.repository_id,
            repository_name=self.first.repository_name,
            worktree_path=str(self.first.worktree_path),
            branch=self.first.branch,
            upstream=self.first.upstream,
            action="push",
            snapshot={},
        )
        batch = self.journal.create_batch("bulk-sync", (entry,))
        self.journal.mark_running(batch.items[0].id)
        self.executor.busy = True
        self.assertEqual(self.bulk.recover_interrupted(), ())
        self.assertEqual(self.journal.get_batch(batch.id).items[0].status, OperationItemStatus.RUNNING)

    def test_review_or_pause_item_is_rejected_before_execution(self) -> None:
        unsafe = item("unsafe", SyncAction.PAUSE)
        plan = SyncPlan((self.first, unsafe))

        with self.assertRaises(BulkSyncError):
            self.bulk.execute(plan, (unsafe,))
        self.assertEqual(self.executor.calls, [])

    def test_item_from_another_preview_is_rejected(self) -> None:
        outsider = item("outsider")

        with self.assertRaises(BulkSyncError):
            self.bulk.execute(self.plan, (outsider,))
        self.assertEqual(self.executor.calls, [])

    def test_duplicate_selection_is_rejected_before_execution(self) -> None:
        with self.assertRaises(BulkSyncError):
            self.bulk.execute(self.plan, (self.first, self.first))
        self.assertEqual(self.executor.calls, [])

    def test_duplicate_preview_entries_are_rejected(self) -> None:
        duplicate_plan = SyncPlan((self.first, self.first))

        with self.assertRaises(BulkSyncError):
            self.bulk.execute(duplicate_plan, (self.first,))
        self.assertEqual(self.executor.calls, [])

    def test_missing_preview_identity_is_rejected_before_execution(self) -> None:
        from dataclasses import replace

        incomplete = replace(self.first, upstream_head=None)
        plan = SyncPlan((incomplete,))

        with self.assertRaises(BulkSyncError):
            self.bulk.execute(plan, (incomplete,))
        self.assertEqual(self.executor.calls, [])

    def test_missing_repository_registration_id_is_rejected_for_both_modes(self) -> None:
        incomplete = replace(self.first, repository_id="")
        plan = SyncPlan((incomplete,))

        with self.assertRaises(BulkSyncError):
            self.bulk.execute(plan, (incomplete,))
        with self.assertRaises(BulkSyncError):
            self.bulk.fetch_only(plan, (incomplete,))
        self.assertEqual(self.executor.calls, [])
        self.assertEqual(self.executor.refresh_calls, [])

    def test_empty_selection_is_a_no_op(self) -> None:
        outcome = self.bulk.execute(self.plan, ())

        self.assertEqual(outcome.attempted, 0)
        self.assertEqual(outcome.not_started, ())
        self.assertFalse(outcome.cancelled)
        self.assertEqual(self.executor.calls, [])


if __name__ == "__main__":
    unittest.main()
