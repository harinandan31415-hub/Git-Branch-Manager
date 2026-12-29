from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import Mock

from git_branch_manager.bulk import BulkSyncCoordinator, BulkSyncError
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
        self.calls: list[tuple[Path, SyncAction, str | None, str | None]] = []

    def execute(
        self,
        path: Path,
        action: SyncAction,
        *,
        expected_branch: str | None = None,
        expected_upstream: str | None = None,
    ) -> SyncOperationResult:
        self.calls.append((path, action, expected_branch, expected_upstream))
        if path in self.exceptions:
            raise RuntimeError("simulated internal error")
        selected = self.items[path]
        return result_for(selected, success=path not in self.failures)


class BulkSyncCoordinatorTests(unittest.TestCase):
    def setUp(self) -> None:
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
            (self.first.branch, self.first.upstream),
        )
        self.assertFalse(outcome.cancelled)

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

    def test_unexpected_branch_exception_is_isolated(self) -> None:
        self.executor.exceptions.add(self.second.worktree_path)

        outcome = self.bulk.execute(self.plan, self.items)

        self.assertEqual(len(self.executor.calls), 3)
        self.assertEqual(outcome.failed, 1)
        self.assertIn("Unexpected RuntimeError", outcome.results[1].message)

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

        incomplete = replace(self.first, upstream=None)
        plan = SyncPlan((incomplete,))

        with self.assertRaises(BulkSyncError):
            self.bulk.execute(plan, (incomplete,))
        self.assertEqual(self.executor.calls, [])

    def test_empty_selection_is_a_no_op(self) -> None:
        outcome = self.bulk.execute(self.plan, ())

        self.assertEqual(outcome.attempted, 0)
        self.assertEqual(outcome.not_started, ())
        self.assertFalse(outcome.cancelled)
        self.assertEqual(self.executor.calls, [])


if __name__ == "__main__":
    unittest.main()
