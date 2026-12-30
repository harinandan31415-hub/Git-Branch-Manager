"""Read-only repository/worktree status collection and sync planning.

This module never fetches, pulls, pushes, checks out branches or edits files.
Upstream comparisons use the locally cached remote-tracking refs, so callers
must fetch separately when they need a fresh view of GitHub.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterable

from .git import GitError, GitRunner
from .registry import RepositoryRecord, RepositoryRegistry
from .worktrees import BranchInventory, LocalBranchInfo, WorktreeInfo, WorktreeManager


class UpstreamAvailability(str, Enum):
    """Typed state of the configured upstream relationship in the local cache."""

    NOT_APPLICABLE = "not_applicable"
    NOT_CONFIGURED = "not_configured"
    AVAILABLE = "available"
    REMOTE_MISSING = "remote_missing"
    TRACKING_REF_MISSING = "tracking_ref_missing"
    TRACKING_REF_UNMAPPED = "tracking_ref_unmapped"
    RESOLUTION_ERROR = "resolution_error"


class SyncAction(str, Enum):
    """A proposed action only; no action in this module is executed."""

    IN_SYNC = "in-sync"
    PUSH = "push"
    FAST_FORWARD = "fast-forward"
    PAUSE = "pause"
    REVIEW = "review"
    SKIP = "skip"


@dataclass(frozen=True, slots=True)
class WorktreeStatus:
    """Read-only state for one registered worktree."""

    worktree: WorktreeInfo
    dirty: bool | None
    upstream: str | None
    ahead: int | None
    behind: int | None
    fast_forward_safe: bool | None = None
    error: str | None = None
    head: str | None = None
    upstream_head: str | None = None
    upstream_availability: UpstreamAvailability = UpstreamAvailability.NOT_CONFIGURED
    configured_remote: str | None = None
    configured_upstream_ref: str | None = None
    conflicted: bool | None = None


@dataclass(frozen=True, slots=True)
class RepositoryStatus:
    """Status for one registered repository and all of its worktrees."""

    repository: RepositoryRecord
    worktrees: tuple[WorktreeStatus, ...]
    error: str | None = None
    inventory: BranchInventory | None = None


@dataclass(frozen=True, slots=True)
class SyncPlanItem:
    """One deterministic, non-executing synchronization preview entry."""

    repository_id: str
    repository_name: str
    worktree_path: Path
    branch: str | None
    upstream: str | None
    dirty: bool | None
    ahead: int | None
    behind: int | None
    action: SyncAction
    reason: str
    head: str | None = None
    upstream_head: str | None = None
    fast_forward_safe: bool | None = None
    bare: bool = False
    detached: bool = False
    locked_reason: str | None = None
    prunable_reason: str | None = None
    inspection_error: str | None = None


@dataclass(frozen=True, slots=True)
class SyncPlan:
    """Immutable preview across the supplied repository status snapshot."""

    items: tuple[SyncPlanItem, ...]

    @property
    def counts(self) -> dict[str, int]:
        """Return counts by proposed action, including zero-count actions."""
        return {action.value: sum(item.action is action for item in self.items) for action in SyncAction}


class RepositoryStatusService:
    """Collect repository and branch status without mutating Git state."""

    def __init__(
        self,
        registry: RepositoryRegistry,
        *,
        runner: GitRunner | None = None,
    ) -> None:
        self.registry = registry
        self.runner = runner or GitRunner()

    def collect(self) -> tuple[RepositoryStatus, ...]:
        """Inspect registered repositories in stable order using one inventory each."""
        reports: list[RepositoryStatus] = []
        for repository in self.registry.list():
            try:
                manager = WorktreeManager(repository.path, runner=self.runner)
                inventory = manager.inventory_branches()
                reports.append(self.collect_inventory(repository, inventory))
            except (GitError, OSError) as exc:
                reports.append(RepositoryStatus(repository, (), error=str(exc)))
        return tuple(reports)

    def collect_inventory(
        self,
        repository: RepositoryRecord,
        inventory: BranchInventory,
    ) -> RepositoryStatus:
        """Build status from an already captured inventory; no rediscovery occurs."""
        branches = {item.name: item for item in inventory.local_branches}
        cached_refs = {
            *(item.ref for item in inventory.local_branches),
            *(item.ref for item in inventory.remote_branches),
        }
        statuses = tuple(
            self._inspect_worktree(
                worktree,
                branches.get(worktree.branch) if worktree.branch is not None else None,
                configured_remotes=inventory.configured_remotes,
                cached_refs=cached_refs,
            )
            for worktree in sorted(inventory.worktrees, key=lambda item: str(item.path).casefold())
        )
        return RepositoryStatus(repository, statuses, inventory=inventory)

    def inspect_worktree(
        self,
        manager: WorktreeManager,
        worktree: WorktreeInfo,
    ) -> WorktreeStatus:
        """Re-inspect one worktree with its current typed branch configuration."""
        inventory = manager.inventory_branches()
        branches = {item.name: item for item in inventory.local_branches}
        cached_refs = {
            *(item.ref for item in inventory.local_branches),
            *(item.ref for item in inventory.remote_branches),
        }
        branch_info = branches.get(worktree.branch) if worktree.branch is not None else None
        return self._inspect_worktree(
            worktree,
            branch_info,
            configured_remotes=inventory.configured_remotes,
            cached_refs=cached_refs,
        )

    def _inspect_worktree(
        self,
        worktree: WorktreeInfo,
        branch_info: LocalBranchInfo | None = None,
        *,
        configured_remotes: tuple[str, ...] = (),
        cached_refs: set[str] | frozenset[str] = frozenset(),
    ) -> WorktreeStatus:
        head = worktree.head
        if worktree.bare:
            return WorktreeStatus(
                worktree, None, None, None, None, head=head,
                conflicted=False,
                upstream_availability=UpstreamAvailability.NOT_APPLICABLE,
            )

        try:
            status_result = self.runner.run(
                ["status", "--porcelain=v1", "--untracked-files=all"],
                cwd=worktree.path,
                check=False,
            )
        except (GitError, OSError) as exc:
            return WorktreeStatus(worktree, None, None, None, None, error=str(exc), head=head)

        if status_result.returncode != 0:
            return WorktreeStatus(
                worktree, None, None, None, None,
                error=_git_diagnostic(status_result.stderr, status_result.stdout, status_result.returncode),
                head=head,
            )
        status_lines = status_result.stdout.splitlines()
        dirty = bool(status_lines)
        unmerged_statuses = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}
        conflicted = any(len(line) >= 2 and line[:2] in unmerged_statuses for line in status_lines)

        # Detached HEAD has no branch-specific upstream to compare.
        if worktree.detached or worktree.branch is None:
            return WorktreeStatus(
                worktree, dirty, None, None, None, head=head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.NOT_APPLICABLE,
            )

        remote = branch_info.configured_remote if branch_info is not None else None
        merge_ref = branch_info.configured_merge_ref if branch_info is not None else None
        target_ref = (
            (branch_info.upstream or branch_info.expected_upstream_ref)
            if branch_info is not None else None
        )
        if remote is None and merge_ref is None:
            return WorktreeStatus(
                worktree, dirty, None, None, None, head=head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.NOT_CONFIGURED,
            )
        if not remote or not merge_ref:
            return WorktreeStatus(
                worktree, dirty, None, None, None,
                error="Git branch tracking configuration is incomplete.",
                head=head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                configured_remote=remote,
                configured_upstream_ref=target_ref,
            )
        if remote != "." and remote not in configured_remotes:
            label = target_ref.removeprefix("refs/remotes/") if target_ref else merge_ref
            return WorktreeStatus(
                worktree, dirty, label, None, None, head=head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.REMOTE_MISSING,
                configured_remote=remote,
                configured_upstream_ref=target_ref,
            )
        if target_ref is None:
            return WorktreeStatus(
                worktree, dirty, None, None, None, head=head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.TRACKING_REF_UNMAPPED,
                configured_remote=remote,
            )
        upstream = target_ref.removeprefix("refs/remotes/")
        if target_ref not in cached_refs:
            return WorktreeStatus(
                worktree, dirty, upstream, None, None, head=head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.TRACKING_REF_MISSING,
                configured_remote=remote,
                configured_upstream_ref=target_ref,
            )

        if not _is_object_id(head):
            return WorktreeStatus(
                worktree, dirty, upstream, None, None,
                error="Git did not report a full commit ID for the worktree HEAD.",
                head=head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                configured_remote=remote,
                configured_upstream_ref=target_ref,
            )

        try:
            upstream_head_result = self.runner.run(
                ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{target_ref}^{{commit}}"],
                cwd=worktree.path,
                check=False,
            )
        except (GitError, OSError) as exc:
            return WorktreeStatus(
                worktree, dirty, upstream, None, None, error=str(exc),
                head=head, conflicted=conflicted,
                upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                configured_remote=remote, configured_upstream_ref=target_ref,
            )

        upstream_head = upstream_head_result.stdout.strip()
        if upstream_head_result.returncode != 0 or not _is_object_id(upstream_head):
            detail = _git_diagnostic(
                upstream_head_result.stderr,
                upstream_head_result.stdout,
                upstream_head_result.returncode,
            )
            return WorktreeStatus(
                worktree, dirty, upstream, None, None,
                error=f"Could not resolve the cached upstream commit: {detail}",
                head=head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                configured_remote=remote,
                configured_upstream_ref=target_ref,
            )

        # Compare immutable object IDs so ahead/behind counts and the approval
        # token refer to exactly the same local and cached-remote snapshot.
        try:
            counts_result = self.runner.run(
                ["rev-list", "--left-right", "--count", f"{head}...{upstream_head}"],
                cwd=worktree.path,
                check=False,
            )
        except (GitError, OSError) as exc:
            return WorktreeStatus(
                worktree, dirty, upstream, None, None, error=str(exc),
                head=head, upstream_head=upstream_head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                configured_remote=remote, configured_upstream_ref=target_ref,
            )

        if counts_result.returncode != 0:
            return WorktreeStatus(
                worktree, dirty, upstream, None, None,
                error=_git_diagnostic(counts_result.stderr, counts_result.stdout, counts_result.returncode),
                head=head, upstream_head=upstream_head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                configured_remote=remote, configured_upstream_ref=target_ref,
            )
        counts = counts_result.stdout.split()
        if len(counts) != 2 or not all(part.isdecimal() for part in counts):
            return WorktreeStatus(
                worktree, dirty, upstream, None, None,
                error=f"Git returned unexpected ahead/behind counts: {counts_result.stdout.strip()!r}",
                head=head, upstream_head=upstream_head,
                conflicted=conflicted,
                upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                configured_remote=remote, configured_upstream_ref=target_ref,
            )
        ahead, behind = (int(part) for part in counts)

        fast_forward_safe: bool | None = None
        if ahead == 0 and behind > 0:
            try:
                ancestry_result = self.runner.run(
                    ["merge-base", "--is-ancestor", head, upstream_head],
                    cwd=worktree.path,
                    check=False,
                )
            except (GitError, OSError) as exc:
                return WorktreeStatus(
                    worktree, dirty, upstream, ahead, behind, error=str(exc),
                    head=head, upstream_head=upstream_head,
                    conflicted=conflicted,
                    upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                    configured_remote=remote, configured_upstream_ref=target_ref,
                )
            if ancestry_result.returncode == 0:
                fast_forward_safe = True
            elif ancestry_result.returncode == 1:
                fast_forward_safe = False
            else:
                return WorktreeStatus(
                    worktree, dirty, upstream, ahead, behind,
                    error=_git_diagnostic(ancestry_result.stderr, ancestry_result.stdout, ancestry_result.returncode),
                    head=head, upstream_head=upstream_head,
                    conflicted=conflicted,
                    upstream_availability=UpstreamAvailability.RESOLUTION_ERROR,
                    configured_remote=remote, configured_upstream_ref=target_ref,
                )

        return WorktreeStatus(
            worktree, dirty, upstream, ahead, behind, fast_forward_safe,
            head=head, upstream_head=upstream_head,
            conflicted=conflicted,
            upstream_availability=UpstreamAvailability.AVAILABLE,
            configured_remote=remote,
            configured_upstream_ref=target_ref,
        )


class SyncPlanner:
    """Build a safe preview from a status snapshot; never execute the plan."""

    def build(self, repositories: Iterable[RepositoryStatus]) -> SyncPlan:
        items: list[SyncPlanItem] = []
        ordered_repositories = sorted(
            repositories,
            key=lambda item: (item.repository.name.casefold(), str(item.repository.path).casefold()),
        )
        for report in ordered_repositories:
            if report.error is not None:
                items.append(SyncPlanItem(
                    repository_id=report.repository.id,
                    repository_name=report.repository.name,
                    worktree_path=report.repository.path,
                    branch=None,
                    upstream=None,
                    dirty=None,
                    ahead=None,
                    behind=None,
                    action=SyncAction.REVIEW,
                    reason=f"Repository could not be inspected: {report.error}",
                    inspection_error=report.error,
                ))
                continue

            for status in sorted(report.worktrees, key=lambda item: str(item.worktree.path).casefold()):
                items.append(self._plan_worktree(report.repository, status))

        return SyncPlan(tuple(items))

    @staticmethod
    def _plan_worktree(repository: RepositoryRecord, status: WorktreeStatus) -> SyncPlanItem:
        worktree = status.worktree
        action = SyncAction.REVIEW
        if worktree.bare:
            action, reason = SyncAction.SKIP, "Bare worktrees are not branch synchronization targets."
        elif worktree.prunable_reason:
            reason = f"Git marks this worktree as prunable: {worktree.prunable_reason}"
        elif worktree.locked_reason:
            reason = f"Worktree is locked and requires review: {worktree.locked_reason}"
        elif status.error:
            reason = f"Status could not be established: {status.error}"
        elif worktree.detached or worktree.branch is None:
            reason = "Detached HEAD has no local branch to synchronize."
        elif status.dirty is None:
            reason = "Working-tree cleanliness could not be established."
        elif status.dirty:
            action, reason = SyncAction.PAUSE, "Uncommitted or untracked changes are present; synchronization is paused."
        elif status.upstream is None:
            reason = "No available upstream is configured for this branch."
        elif status.ahead is None or status.behind is None:
            reason = "Ahead/behind counts could not be established; inspect the upstream manually."
        elif status.ahead == 0 and status.behind == 0:
            action, reason = SyncAction.IN_SYNC, "The branch matches its locally cached upstream."
        elif status.ahead > 0 and status.behind == 0:
            action, reason = SyncAction.PUSH, (
                f"Local branch has {status.ahead} unpublished commit(s); preview a normal push only."
            )
        elif status.ahead == 0 and status.behind > 0 and status.fast_forward_safe is True:
            action, reason = SyncAction.FAST_FORWARD, (
                f"Cached upstream is ahead by {status.behind} commit(s); fast-forward ancestry was verified."
            )
        elif status.ahead > 0 and status.behind > 0:
            action, reason = SyncAction.PAUSE, (
                f"Histories have diverged ({status.ahead} local-only, {status.behind} upstream-only commit(s)); "
                "manual reconciliation is required."
            )
        else:
            action, reason = SyncAction.PAUSE, "The branch relationship is not safe for automatic synchronization."

        return SyncPlanItem(
            repository_id=repository.id,
            repository_name=repository.name,
            worktree_path=worktree.path,
            branch=worktree.branch,
            upstream=status.upstream,
            dirty=status.dirty,
            ahead=status.ahead,
            behind=status.behind,
            action=action,
            reason=reason,
            head=status.head,
            upstream_head=status.upstream_head,
            fast_forward_safe=status.fast_forward_safe,
            bare=worktree.bare,
            detached=worktree.detached,
            locked_reason=worktree.locked_reason,
            prunable_reason=worktree.prunable_reason,
            inspection_error=status.error,
        )


def _is_object_id(value: str | None) -> bool:
    return (
        isinstance(value, str)
        and len(value) in {40, 64}
        and all(character in "0123456789abcdefABCDEF" for character in value)
    )


def _git_diagnostic(stderr: str, stdout: str, returncode: int | None) -> str:
    detail = (stderr or stdout).strip()
    if len(detail) > 400:
        detail = detail[:397] + "..."
    return detail or f"Git exited with status {returncode}."
