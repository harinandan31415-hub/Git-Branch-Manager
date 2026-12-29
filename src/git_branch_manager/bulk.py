"""Preview and execute selected multi-worktree synchronization safely.

Bulk execution deliberately delegates each mutation to SyncCoordinator. That
keeps the refresh, lock, revalidation and Git safety checks in one place.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from .registry import RepositoryRegistry
from .status import (
    RepositoryStatusService,
    SyncAction,
    SyncPlan,
    SyncPlanItem,
    SyncPlanner,
)
from .sync import SyncCoordinator, SyncOperation, SyncOperationResult


class BulkSyncError(ValueError):
    """Raised when a bulk selection is not part of the supplied preview."""


@dataclass(frozen=True, slots=True)
class BulkSyncResult:
    """Results from one selected bulk operation.

    `results` contains every attempted item in preview order. `not_started`
    contains the remaining selected items when cancellation was requested.
    A running Git operation is never interrupted; cancellation is checked
    only between worktrees.
    """

    selected_items: tuple[SyncPlanItem, ...]
    results: tuple[SyncOperationResult, ...]
    not_started: tuple[SyncPlanItem, ...]
    cancelled: bool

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
    """Build deterministic previews and execute explicitly selected items.

    The preview uses cached status only and does not fetch or mutate Git state.
    Callers must pass the exact preview and explicitly select eligible PUSH or
    FAST_FORWARD entries. Each item is then refreshed and revalidated by the
    single-worktree coordinator immediately before its operation.
    """

    _EXECUTABLE_ACTIONS = frozenset({SyncAction.PUSH, SyncAction.FAST_FORWARD})

    def __init__(
        self,
        registry: RepositoryRegistry,
        *,
        runner=None,
        sync_coordinator: SyncCoordinator | None = None,
        status_service: RepositoryStatusService | None = None,
        planner: SyncPlanner | None = None,
    ) -> None:
        self.status_service = status_service or RepositoryStatusService(registry, runner=runner)
        self.planner = planner or SyncPlanner()
        self.sync_coordinator = sync_coordinator or SyncCoordinator(registry, runner=runner)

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
        """Execute selected preview entries in deterministic preview order.

        Invalid, stale-to-this-preview, duplicate, or non-executable selections
        are rejected before any Git operation starts. Runtime failures are
        isolated to their item so later selected branches still run.
        """
        if not isinstance(preview, SyncPlan):
            raise TypeError("preview must be a SyncPlan returned by preview()")
        if cancel_requested is not None and not callable(cancel_requested):
            raise TypeError("cancel_requested must be a callable returning a boolean")

        preview_items = preview.items
        if len(preview_items) != len(set(preview_items)):
            raise BulkSyncError("The preview contains duplicate entries; rebuild the preview before executing")

        requested = tuple(selected_items)
        selected_set: set[SyncPlanItem] = set()
        allowed = set(preview_items)

        for item in requested:
            if not isinstance(item, SyncPlanItem):
                raise BulkSyncError("Every selected entry must be a SyncPlanItem from the supplied preview")
            if item in selected_set:
                raise BulkSyncError("A worktree was selected more than once")
            if item not in allowed:
                raise BulkSyncError("A selected entry does not belong to the supplied preview")
            if item.action not in self._EXECUTABLE_ACTIONS:
                raise BulkSyncError(
                    f"Action '{item.action.value}' is not eligible for automatic bulk execution"
                )
            if not item.branch or not item.upstream:
                raise BulkSyncError("An executable preview item must include its branch and upstream identity")
            selected_set.add(item)

        # The preview order is stable and independent of UI selection order.
        ordered_selection = tuple(item for item in preview_items if item in selected_set)
        results: list[SyncOperationResult] = []
        not_started: tuple[SyncPlanItem, ...] = ()
        cancelled = False

        for index, item in enumerate(ordered_selection):
            if cancel_requested is not None and cancel_requested():
                cancelled = True
                not_started = ordered_selection[index:]
                break

            operation = (
                SyncOperation.PUSH
                if item.action is SyncAction.PUSH
                else SyncOperation.FAST_FORWARD
            )
            try:
                outcome = self.sync_coordinator.execute(
                    item.worktree_path,
                    item.action,
                    expected_branch=item.branch,
                    expected_upstream=item.upstream,
                )
            except Exception as exc:
                # Do not let one unexpected per-worktree error abort the batch.
                # Avoid copying arbitrary exception text into user-visible logs.
                outcome = SyncOperationResult(
                    operation=operation,
                    success=False,
                    worktree_path=item.worktree_path,
                    branch=item.branch,
                    before=None,
                    after=None,
                    message=(
                        f"Unexpected {type(exc).__name__}; this worktree failed "
                        "and the remaining selected items will continue."
                    ),
                )
            results.append(outcome)

        return BulkSyncResult(
            selected_items=ordered_selection,
            results=tuple(results),
            not_started=not_started,
            cancelled=cancelled,
        )
