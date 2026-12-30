"""Preview and execute selected multi-worktree operations safely."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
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


class RecoveryOutcome(str, Enum):
    """A conservative outcome for one interrupted journal item."""

    MARKED_INTERRUPTED = "marked-interrupted"
    LOCK_BUSY = "lock-busy"
    REGISTRATION_MISMATCH = "registration-mismatch"
    BRANCH_MISMATCH = "branch-mismatch"
    INSPECTION_FAILED = "inspection-failed"


@dataclass(frozen=True, slots=True)
class RecoveryItemResult:
    """Recovery decision for one journal item; no outcome replays Git work."""

    journal_item: JournalItem
    outcome: RecoveryOutcome
    message: str


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    """Inspectable recovery results for every item that was running at inspection time."""

    items: tuple[RecoveryItemResult, ...]

    @property
    def recovered_items(self) -> tuple[JournalItem, ...]:
        """Return only items durably marked interrupted for manual review."""
        return tuple(
            result.journal_item
            for result in self.items
            if result.outcome is RecoveryOutcome.MARKED_INTERRUPTED
        )

    @property
    def unresolved_items(self) -> tuple[RecoveryItemResult, ...]:
        """Return items that were not confirmed as marked interrupted."""
        return tuple(
            result
            for result in self.items
            if result.outcome is not RecoveryOutcome.MARKED_INTERRUPTED
        )

    @property
    def counts(self) -> dict[str, int]:
        """Return a stable count for every recovery outcome."""
        return {
            outcome.value: sum(result.outcome is outcome for result in self.items)
            for outcome in RecoveryOutcome
        }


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
        """Backward-compatible summary of items marked interrupted for review."""
        return self.recover_interrupted_report().recovered_items

    def recover_interrupted_report(self) -> RecoveryReport:
        """Inspect every running journal item and explain its conservative outcome.

        Recovery never replays Git work. An item is marked interrupted only after
        both its stable repository registration ID and checked-out branch still
        match the journal, and the matching branch lock is successfully acquired.
        Every other item is left unchanged and reported for operator review.
        """
        results: list[RecoveryItemResult] = []
        for item in self.journal.list_running_items():
            try:
                record, _manager, worktree = self.sync_coordinator._resolve_registered_worktree(
                    item.worktree_path
                )
                resolved_branch = worktree.branch
            except Exception as exc:
                message = (
                    "Could not verify the registered worktree; the journal item "
                    f"was left unchanged for review ({type(exc).__name__}: {exc})."
                )
                results.append(RecoveryItemResult(
                    item, RecoveryOutcome.INSPECTION_FAILED, message,
                ))
                continue

            if record.id != item.repository_id:
                message = (
                    "The worktree path now resolves to a different repository registration; "
                    "the original journal item was left unchanged."
                )
                results.append(RecoveryItemResult(
                    item, RecoveryOutcome.REGISTRATION_MISMATCH, message,
                ))
                continue

            if resolved_branch != item.branch:
                current_branch = resolved_branch or "detached HEAD"
                message = (
                    f"The worktree is now on '{current_branch}', not the journaled branch "
                    f"'{item.branch}'; the journal item was left unchanged."
                )
                results.append(RecoveryItemResult(
                    item, RecoveryOutcome.BRANCH_MISMATCH, message,
                ))
                continue

            try:
                with self.sync_coordinator._lock(record, item.branch):
                    recovered = self.journal.mark_interrupted(
                        item.id,
                        "The previous operation ended without a recorded result. "
                        "No retry was attempted; inspect Git state and create a fresh preview.",
                    )
            except SyncBusyError as exc:
                message = (
                    "The matching branch lock is still held; the journal item remains running. "
                    f"{exc}"
                )
                results.append(RecoveryItemResult(
                    item, RecoveryOutcome.LOCK_BUSY, message,
                ))
            except Exception as exc:
                # The journal method may have committed the transition before a
                # later readback/cleanup error was raised. Re-read durable state
                # rather than incorrectly claiming that the item stayed RUNNING.
                try:
                    latest = self.journal.get_item(item.id)
                except Exception as read_exc:
                    latest = None
                    readback_error = (
                        f" Journal readback also failed ({type(read_exc).__name__}: {read_exc})."
                    )
                else:
                    readback_error = ""

                if latest is not None and latest.status is OperationItemStatus.INTERRUPTED:
                    results.append(RecoveryItemResult(
                        latest,
                        RecoveryOutcome.MARKED_INTERRUPTED,
                        "Journal readback confirms the item is marked interrupted. "
                        "The recovery call raised after or during its finalization "
                        f"({type(exc).__name__}: {exc}); no Git operation was replayed. "
                        "Inspect Git state before creating a fresh preview.",
                    ))
                else:
                    current_state = (
                        f" The persisted journal status is '{latest.status.value}'."
                        if latest is not None else
                        " The persisted journal status could not be confirmed."
                    )
                    message = (
                        "Could not confirm safe recovery finalization; do not retry this "
                        "operation automatically. Inspect the persisted journal and Git state. "
                        f"({type(exc).__name__}: {exc})."
                        + current_state
                        + readback_error
                    )
                    results.append(RecoveryItemResult(
                        latest or item, RecoveryOutcome.INSPECTION_FAILED, message,
                    ))
            else:
                results.append(RecoveryItemResult(
                    recovered,
                    RecoveryOutcome.MARKED_INTERRUPTED,
                    "Marked interrupted while holding the matching branch lock. "
                    "No Git operation was replayed; inspect Git state before creating a fresh preview.",
                ))

        return RecoveryReport(tuple(results))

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
