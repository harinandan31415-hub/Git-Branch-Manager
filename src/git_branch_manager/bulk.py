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


class BulkItemDisposition(str, Enum):
    NOT_SELECTED = "not-selected"
    SKIPPED = "skipped"
    NEEDS_REVIEW = "needs-review"
    NOT_STARTED = "not-started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class BulkItemResult:
    plan_item: SyncPlanItem
    disposition: BulkItemDisposition
    attempted: bool
    message: str
    operation_result: SyncOperationResult | None = None
    journal_item: JournalItem | None = None


@dataclass(frozen=True, slots=True)
class BulkSyncResult:
    """Complete preview report plus operation outcomes."""

    selected_items: tuple[SyncPlanItem, ...]
    results: tuple[SyncOperationResult, ...]
    not_started: tuple[SyncPlanItem, ...]
    cancelled: bool
    operation_id: str | None = None
    item_results: tuple[BulkItemResult, ...] = ()

    @property
    def attempted(self) -> int:
        return sum(x.attempted for x in self.item_results) if self.item_results else len(self.results)

    @property
    def succeeded(self) -> int:
        return sum(x.disposition is BulkItemDisposition.SUCCEEDED for x in self.item_results) if self.item_results else sum(x.success for x in self.results)

    @property
    def failed(self) -> int:
        return sum(x.disposition is BulkItemDisposition.FAILED or (x.operation_result is not None and not x.operation_result.success) for x in self.item_results) if self.item_results else self.attempted-self.succeeded

    @property
    def skipped(self) -> int:
        return sum(x.disposition is BulkItemDisposition.SKIPPED for x in self.item_results)

    @property
    def needs_review(self) -> int:
        return sum(x.disposition is BulkItemDisposition.NEEDS_REVIEW for x in self.item_results)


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
        selected = set(ordered)
        preclassified = {item: (BulkItemDisposition.NOT_SELECTED, "Not selected for this operation.") for item in preview.items if item not in selected}
        return self._run("bulk-sync", preview, ordered, preclassified, cancel_requested=cancel_requested, record_empty=False)

    def fetch_only(
        self,
        preview: SyncPlan,
        selected_items: Iterable[SyncPlanItem],
        *,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> BulkSyncResult:
        """Refresh only remote-tracking refs; never push or change checked-out files."""
        ordered = self._select(preview, selected_items, sync_actions=False)
        selected = set(ordered)
        preclassified = {item: (BulkItemDisposition.NOT_SELECTED, "Not selected for this operation.") for item in preview.items if item not in selected}
        return self._run("bulk-fetch", preview, ordered, preclassified, cancel_requested=cancel_requested, record_empty=False)

    def execute_all_eligible(self, preview: SyncPlan, *, cancel_requested: Callable[[], bool] | None = None) -> BulkSyncResult:
        self._validate_preview(preview)
        selected=[]; classified={}
        for item in preview.items:
            if item.action in self._EXECUTABLE_ACTIONS:
                reason=self._sync_eligibility_reason(item)
                if reason is None: selected.append(item)
                else: classified[item]=(BulkItemDisposition.NEEDS_REVIEW,reason)
            elif item.action in {SyncAction.IN_SYNC,SyncAction.SKIP}:
                classified[item]=(BulkItemDisposition.SKIPPED,"Already in sync; no Git operation is needed." if item.action is SyncAction.IN_SYNC else item.reason)
            else: classified[item]=(BulkItemDisposition.NEEDS_REVIEW,item.reason)
        return self._run("bulk-sync",preview,tuple(selected),classified,cancel_requested=cancel_requested,record_empty=True)

    def fetch_all_eligible(self, preview: SyncPlan, *, cancel_requested: Callable[[], bool] | None = None) -> BulkSyncResult:
        self._validate_preview(preview)
        selected=[]; classified={}
        for item in preview.items:
            disposition,reason=self._fetch_disposition(item)
            if disposition is None: selected.append(item)
            else: classified[item]=(disposition,reason)
        return self._run("bulk-fetch",preview,tuple(selected),classified,cancel_requested=cancel_requested,record_empty=True)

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
    def _validate_preview(preview: SyncPlan) -> None:
        if not isinstance(preview,SyncPlan): raise TypeError("preview must be a SyncPlan returned by preview()")
        if len(preview.items)!=len(set(preview.items)): raise BulkSyncError("The preview contains duplicate entries; rebuild it before executing")

    @staticmethod
    def _sync_eligibility_reason(item: SyncPlanItem) -> str | None:
        if item.bare: return "Bare worktrees are not synchronization targets."
        if item.detached or not item.branch: return "Detached HEAD has no local branch to synchronize."
        if item.locked_reason: return f"Worktree is locked: {item.locked_reason}"
        if item.prunable_reason: return f"Worktree is marked prunable: {item.prunable_reason}"
        if item.inspection_error: return f"Worktree inspection failed: {item.inspection_error}"
        if item.dirty is not False: return item.reason or "Working-tree cleanliness could not be established."
        if not item.repository_id or not item.upstream: return "Stable registration identity or upstream is unavailable."
        if not item.head or not item.upstream_head: return "Exact local and upstream commit IDs are missing."
        if item.action is SyncAction.PUSH and not (isinstance(item.ahead,int) and item.ahead>0 and item.behind==0): return "Preview does not establish a local-only push."
        if item.action is SyncAction.FAST_FORWARD and not (item.ahead==0 and isinstance(item.behind,int) and item.behind>0 and item.fast_forward_safe is True): return "Preview does not establish a verified fast-forward."
        return None

    @staticmethod
    def _fetch_disposition(item: SyncPlanItem) -> tuple[BulkItemDisposition | None,str]:
        if item.bare: return BulkItemDisposition.SKIPPED,"Bare worktrees are not fetch targets."
        if item.detached: return BulkItemDisposition.SKIPPED,"Detached HEAD has no branch-specific upstream."
        if item.locked_reason: return BulkItemDisposition.SKIPPED,f"Worktree is locked: {item.locked_reason}"
        if item.prunable_reason: return BulkItemDisposition.SKIPPED,f"Worktree is marked prunable: {item.prunable_reason}"
        if item.inspection_error: return BulkItemDisposition.NEEDS_REVIEW,f"Worktree inspection failed: {item.inspection_error}"
        if not item.branch or not item.repository_id or not item.upstream: return BulkItemDisposition.SKIPPED,"Branch, registration identity or configured upstream is unavailable."
        return None,""

    @staticmethod
    def _select(
        preview: SyncPlan,
        selected_items: Iterable[SyncPlanItem],
        *,
        sync_actions: bool,
    ) -> tuple[SyncPlanItem, ...]:
        BulkSyncCoordinator._validate_preview(preview)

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
                raise BulkSyncError("Every synchronization item must include exact local and upstream commit IDs")
            if sync_actions and item.action is SyncAction.PUSH and not (isinstance(item.ahead,int) and item.ahead>0 and item.behind==0):
                raise BulkSyncError("A push preview must show local-only commits.")
            if sync_actions and item.action is SyncAction.FAST_FORWARD and not (item.ahead==0 and isinstance(item.behind,int) and item.behind>0 and item.fast_forward_safe is True):
                raise BulkSyncError("A fast-forward preview must contain verified ancestry.")
            selected_set.add(item)

        return tuple(item for item in preview.items if item in selected_set)

    def _run(self, operation: str, preview: SyncPlan, selected: tuple[SyncPlanItem,...],
             preclassified: dict[SyncPlanItem,tuple[BulkItemDisposition,str]], *,
             cancel_requested: Callable[[],bool] | None, record_empty: bool) -> BulkSyncResult:
        if cancel_requested is not None and not callable(cancel_requested): raise TypeError("cancel_requested must be callable")
        selected_set=set(selected)
        if any(x not in preview.items for x in selected_set): raise BulkSyncError("Executable item is outside supplied preview")
        if any(x in selected_set or x not in preview.items for x in preclassified): raise BulkSyncError("Invalid preclassified item")
        if not selected and not record_empty:
            rows=tuple(BulkItemResult(x,BulkItemDisposition.NOT_SELECTED,False,"No items were selected.") for x in preview.items)
            return BulkSyncResult((),(),(),False,None,rows)
        if not preview.items: return BulkSyncResult((),(),(),False,None,())
        for item in preview.items:
            if item not in selected_set and item not in preclassified: preclassified[item]=(BulkItemDisposition.NOT_SELECTED,"Not selected for this operation.")
        entries=tuple(OperationJournalEntry(
            repository_id=x.repository_id,repository_name=x.repository_name,worktree_path=str(x.worktree_path),
            branch=x.branch or "",upstream=x.upstream or "",
            action="refresh-upstream" if operation=="bulk-fetch" else x.action.value,
            snapshot={"preview_action":x.action.value,"head":x.head,"upstream_head":x.upstream_head,
            "fast_forward_safe":x.fast_forward_safe,"dirty":x.dirty,"ahead":x.ahead,"behind":x.behind,
            "reason":x.reason,"bare":x.bare,"detached":x.detached,"locked_reason":x.locked_reason,
            "prunable_reason":x.prunable_reason,"inspection_error":x.inspection_error}) for x in preview.items)
        batch=self.journal.create_batch(operation,entries)
        journal_by_item=dict(zip(preview.items,batch.items))
        terminal={BulkItemDisposition.NOT_SELECTED:OperationItemStatus.NOT_SELECTED,
                  BulkItemDisposition.SKIPPED:OperationItemStatus.SKIPPED,
                  BulkItemDisposition.NEEDS_REVIEW:OperationItemStatus.NEEDS_REVIEW}
        for item,(disp,msg) in preclassified.items(): self.journal.finish_item(journal_by_item[item].id,terminal[disp],msg)
        results={}; not_started=[]; cancelled=False
        for index,item in enumerate(selected):
            ji=journal_by_item[item]
            if cancel_requested is not None and cancel_requested():
                cancelled=True; not_started.extend(selected[index:])
                for rest in selected[index:]: self.journal.finish_item(journal_by_item[rest].id,OperationItemStatus.NOT_STARTED,"Not started because cancellation was requested between worktrees.")
                break
            kind=SyncOperation.REFRESH_UPSTREAM if operation=="bulk-fetch" else (SyncOperation.PUSH if item.action is SyncAction.PUSH else SyncOperation.FAST_FORWARD)
            started=False
            def mark_started(item_id=ji.id):
                nonlocal started
                self.journal.mark_running(item_id); started=True
            try:
                if operation=="bulk-fetch":
                    outcome=self.sync_coordinator.refresh_upstream(item.worktree_path,expected_repository_id=item.repository_id,expected_branch=item.branch,expected_upstream=item.upstream,on_started=mark_started)
                else:
                    outcome=self.sync_coordinator.execute(item.worktree_path,item.action,expected_repository_id=item.repository_id,expected_branch=item.branch,expected_upstream=item.upstream,expected_head=item.head,expected_upstream_head=item.upstream_head,on_started=mark_started)
            except Exception as exc:
                if not started:
                    try: persisted=self.journal.get_item(ji.id)
                    except Exception: persisted=None
                    started=persisted is not None and persisted.started_at is not None
                state=OperationItemStatus.NEEDS_REVIEW if started else OperationItemStatus.FAILED
                msg=f"Unexpected {type(exc).__name__}; "+("operation had started; inspect Git state before retrying." if started else "Git work was not started.")
                self.journal.finish_item(ji.id,state,msg)
                outcome=SyncOperationResult(operation=kind,success=False,worktree_path=item.worktree_path,branch=item.branch,before=None,after=None,message=msg)
            else:
                state=OperationItemStatus.SUCCEEDED if outcome.success else (OperationItemStatus.NEEDS_REVIEW if started else OperationItemStatus.FAILED)
                self.journal.finish_item(ji.id,state,outcome.message)
            results[item]=outcome
        final=self.journal.get_batch(batch.id)
        if final is None: raise RuntimeError("Completed bulk batch could not be read back")
        mapping={OperationItemStatus.NOT_SELECTED:BulkItemDisposition.NOT_SELECTED,OperationItemStatus.SKIPPED:BulkItemDisposition.SKIPPED,
        OperationItemStatus.NEEDS_REVIEW:BulkItemDisposition.NEEDS_REVIEW,OperationItemStatus.INTERRUPTED:BulkItemDisposition.NEEDS_REVIEW,
        OperationItemStatus.NOT_STARTED:BulkItemDisposition.NOT_STARTED,OperationItemStatus.SUCCEEDED:BulkItemDisposition.SUCCEEDED,
        OperationItemStatus.FAILED:BulkItemDisposition.FAILED,OperationItemStatus.PENDING:BulkItemDisposition.NEEDS_REVIEW,
        OperationItemStatus.RUNNING:BulkItemDisposition.NEEDS_REVIEW}
        rows=tuple(BulkItemResult(x,mapping[ji.status],ji.started_at is not None,ji.message or x.reason,results.get(x),ji)
                   for x,ji in zip(preview.items,final.items))
        return BulkSyncResult(selected,tuple(results[x] for x in selected if x in results),tuple(not_started),cancelled,batch.id,rows)
