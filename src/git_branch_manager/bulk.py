"""Preview and execute selected multi-worktree operations safely."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .journal import (
    JournalItem,
    OperationBatch,
    OperationItemStatus,
    OperationJournal,
    OperationJournalEntry,
)
from .registry import RepositoryRegistry
from .status import (
    RepositoryStatusService, SyncAction, SyncPlan, SyncPlanItem, SyncPlanner,
)
from .sync import SyncBusyError, SyncCoordinator, SyncOperation, SyncOperationResult


class BulkSyncError(ValueError):
    """Raised when a bulk selection is not part of the supplied preview."""


@dataclass(frozen=True, slots=True)
class BulkSyncResult:
    """Results from one selected bulk operation."""

    selected_items: tuple[SyncPlanItem, ...]
    results: tuple[SyncOperationResult, ...]
    not_started: tuple[SyncPlanItem, ...]
    cancelled: bool
    operation_id: str | None = None

    @property
    def attempted(self) -> int:
        return len(self.results)

    @property
    def succeeded(self) -> int:
        return sum(result.success for result in self.results)

    @property
    def failed(self) -> int:
        return self.attempted - self.succeeded


class BulkSyncCoordinator:
    """Build deterministic previews and execute explicitly selected operations."""

    _EXECUTABLE_ACTIONS = frozenset({SyncAction.PUSH, SyncAction.FAST_FORWARD})

    def __init__(
        self,
        registry: RepositoryRegistry,
        *,
        runner=None,
        sync_coordinator: SyncCoordinator | None = None,
        status_service: RepositoryStatusService | None = None,
        planner: SyncPlanner | None = None,
        journal: OperationJournal | None = None,
    ) -> None:
        self.status_service = status_service or RepositoryStatusService(registry, runner=runner)
        self.planner = planner or SyncPlanner()
        self.sync_coordinator = sync_coordinator or SyncCoordinator(registry, runner=runner)
        if journal is None:
            database = getattr(registry, "database", None)
            if database is None:
                raise TypeError("registry must expose a database path when no journal is supplied")
            database = Path(database).expanduser().absolute()
            journal = OperationJournal(database.with_name(f"{database.stem}.operations.sqlite3"))
        self.journal = journal

    def preview(self) -> SyncPlan:
        """Return a stable, non-mutating preview of registered worktrees."""
        return self.planner.build(self.status_service.collect())

    def execute(
        self,
        preview: SyncPlan,
        selected_items: Iterable[SyncPlanItem],
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> BulkSyncResult:
        ordered = self._select(preview, selected_items, sync_actions=True)
        return self._run("bulk-sync", ordered, cancel_requested=cancel_requested)

    def fetch_only(
        self,
        preview: SyncPlan,
        selected_items: Iterable[SyncPlanItem],
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> BulkSyncResult:
        """Refresh only remote-tracking refs; never push or change checked-out files."""
        ordered = self._select(preview, selected_items, sync_actions=False)
        return self._run("bulk-fetch", ordered, cancel_requested=cancel_requested)

    def recover_interrupted(self) -> tuple[JournalItem, ...]:
        """Mark abandoned running items for review when their branch lock is free.

        The active operation writes RUNNING while holding the same lock. If the
        lock is still owned, another process may still be working, so leave it
        untouched. Once free, mark it interrupted and never replay it blindly.
        """
        recovered: list[JournalItem] = []
        for item in self.journal.list_running_items():
            try:
                record, _manager, _worktree = self.sync_coordinator._resolve_registered_worktree(
                    item.worktree_path
                )
                if record.id != item.repository_id:
                    # The path may now resolve to a replacement registration.
                    # Do not take its lock or rewrite the old journal item.
                    continue
                with self.sync_coordinator._lock(record, item.branch):
                    recovered.append(self.journal.mark_interrupted(
                        item.id,
                        "The previous operation ended without a recorded result. "
                        "No retry was attempted; inspect Git state and create a fresh preview.",
                    ))
            except SyncBusyError:
                continue
            except Exception:
                # If repository identity or lock state cannot be proven, do not guess.
                continue
        return tuple(recovered)

    @staticmethod
    def _select(
        preview: SyncPlan,
        selected_items: Iterable[SyncPlanItem],
        *,
        sync_actions: bool,
    ) -> tuple[SyncPlanItem, ...]:
        if not isinstance(preview, SyncPlan):
            raise TypeError("preview must be a SyncPlan returned by preview()")
        if len(preview.items) != len(set(preview.items)):
            raise BulkSyncError("The preview contains duplicate entries; rebuild it before executing")

        requested = tuple(selected_items)
        selected_set: set[SyncPlanItem] = set()
        allowed = set(preview.items)
        for item in requested:
            if not isinstance(item, SyncPlanItem):
                raise BulkSyncError("Every selected entry must be a SyncPlanItem from the supplied preview")
            if item in selected_set:
                raise BulkSyncError("A worktree was selected more than once")
            if item not in allowed:
                raise BulkSyncError("A selected entry does not belong to the supplied preview")
            if sync_actions and item.action not in BulkSyncCoordinator._EXECUTABLE_ACTIONS:
                raise BulkSyncError(
                    f"Action '{item.action.value}' is not eligible for automatic bulk synchronization"
                )
            if not isinstance(item.repository_id, str) or not item.repository_id.strip():
                raise BulkSyncError("Every selected item must include its stable repository registration ID")
            if not item.branch or not item.upstream:
                raise BulkSyncError("Every selected item must include its branch and configured upstream")
            if sync_actions and (not item.head or not item.upstream_head):
                raise BulkSyncError(
                    "Every synchronization item must include the exact local and upstream commit IDs from its preview"
                )
            selected_set.add(item)

        return tuple(item for item in preview.items if item in selected_set)

    def _run(
        self,
        operation: str,
        selected: tuple[SyncPlanItem, ...],
        *,
        cancel_requested: Callable[[], bool] | None,
    ) -> BulkSyncResult:
        if cancel_requested is not None and not callable(cancel_requested):
            raise TypeError("cancel_requested must be a callable returning a boolean")
        if not selected:
            return BulkSyncResult((), (), (), False, None)

        entries = tuple(
            OperationJournalEntry(
                repository_id=item.repository_id,
                repository_name=item.repository_name,
                worktree_path=str(item.worktree_path),
                branch=item.branch or "",
                upstream=item.upstream or "",
                action="refresh-upstream" if operation == "bulk-fetch" else item.action.value,
                snapshot={
                    "preview_action": item.action.value,
                    "head": item.head,
                    "upstream_head": item.upstream_head,
                    "dirty": item.dirty,
                    "ahead": item.ahead,
                    "behind": item.behind,
                    "reason": item.reason,
                },
            )
            for item in selected
        )
        batch: OperationBatch = self.journal.create_batch(operation, entries)

        results: list[SyncOperationResult] = []
        not_started: tuple[SyncPlanItem, ...] = ()
        cancelled = False

        for index, (item, journal_item) in enumerate(zip(selected, batch.items)):
            if cancel_requested is not None and cancel_requested():
                cancelled = True
                not_started = selected[index:]
                for remaining in batch.items[index:]:
                    self.journal.finish_item(
                        remaining.id,
                        OperationItemStatus.NOT_STARTED,
                        "Not started because cancellation was requested between worktrees.",
                    )
                break

            operation_kind = (
                SyncOperation.REFRESH_UPSTREAM if operation == "bulk-fetch"
                else SyncOperation.PUSH if item.action is SyncAction.PUSH
                else SyncOperation.FAST_FORWARD
            )
            started = False

            def mark_started(item_id: str = journal_item.id) -> None:
                nonlocal started
                self.journal.mark_running(item_id)
                started = True

            try:
                if operation == "bulk-fetch":
                    outcome = self.sync_coordinator.refresh_upstream(
                        item.worktree_path,
                        expected_repository_id=item.repository_id,
                        expected_branch=item.branch,
                        expected_upstream=item.upstream,
                        on_started=mark_started,
                    )
                else:
                    outcome = self.sync_coordinator.execute(
                        item.worktree_path,
                        item.action,
                        expected_repository_id=item.repository_id,
                        expected_branch=item.branch,
                        expected_upstream=item.upstream,
                        expected_head=item.head,
                        expected_upstream_head=item.upstream_head,
                        on_started=mark_started,
                    )
            except Exception as exc:
                status = OperationItemStatus.NEEDS_REVIEW if started else OperationItemStatus.FAILED
                message = (
                    f"Unexpected {type(exc).__name__}; "
                    + ("the operation had started; inspect Git state before retrying."
                       if started else "Git work was not started.")
                )
                self.journal.finish_item(journal_item.id, status, message)
                outcome = SyncOperationResult(
                    operation=operation_kind, success=False,
                    worktree_path=item.worktree_path, branch=item.branch,
                    before=None, after=None, message=message,
                )
            else:
                status = (
                    OperationItemStatus.SUCCEEDED if outcome.success
                    else OperationItemStatus.NEEDS_REVIEW if started
                    else OperationItemStatus.FAILED
                )
                self.journal.finish_item(journal_item.id, status, outcome.message)

            results.append(outcome)

        return BulkSyncResult(
            selected_items=selected,
            results=tuple(results),
            not_started=not_started,
            cancelled=cancelled,
            operation_id=batch.id,
        )
