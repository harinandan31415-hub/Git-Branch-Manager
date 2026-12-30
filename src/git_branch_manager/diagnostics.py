"""Unified, read-only repository and worktree diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Mapping, Sequence

from .git import GitRunner
from .lifecycle_review import (
    WorktreeLifecycleReview,
    WorktreeLifecycleReviewError,
    WorktreeReviewKind,
    review_branch_inventory,
)
from .registry import RepositoryRecord, RepositoryRegistry
from .remote_branches import (
    RemoteBranchClassification,
    RemoteBranchInspection,
    RemoteBranchInspectionError,
)
from .status import (
    RepositoryStatus,
    RepositoryStatusService,
    UpstreamAvailability,
    WorktreeStatus,
)
from .worktrees import WorktreeInfo


class DiagnosticSeverity(str, Enum):
    """Importance of a finding; INFO does not degrade repository health."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class DiagnosticCode(str, Enum):
    """Stable machine-readable repository health and synchronization findings."""

    REPOSITORY_UNAVAILABLE = "repository_unavailable"
    WORKTREE_STATUS_FAILED = "worktree_status_failed"
    WORKTREE_PATH_INSPECTION_FAILED = "worktree_path_inspection_failed"
    WORKTREE_MISSING = "worktree_missing"
    WORKTREE_NOT_DIRECTORY = "worktree_not_directory"
    WORKTREE_PRUNABLE = "worktree_prunable"
    WORKTREE_LOCKED = "worktree_locked"
    WORKTREE_DETACHED = "worktree_detached"
    WORKTREE_BARE = "worktree_bare"
    WORKTREE_DIRTY = "worktree_dirty"
    WORKTREE_CONFLICTED = "worktree_conflicted"
    UPSTREAM_NOT_CONFIGURED = "upstream_not_configured"
    UPSTREAM_REMOTE_MISSING = "upstream_remote_missing"
    UPSTREAM_TRACKING_REF_MISSING = "upstream_tracking_ref_missing"
    UPSTREAM_TRACKING_REF_UNMAPPED = "upstream_tracking_ref_unmapped"
    UPSTREAM_RESOLUTION_FAILED = "upstream_resolution_failed"
    LOCAL_AHEAD = "local_ahead"
    UPSTREAM_AHEAD_FAST_FORWARD = "upstream_ahead_fast_forward"
    UPSTREAM_AHEAD_UNSAFE = "upstream_ahead_unsafe"
    DIVERGED_HISTORY = "diverged_history"
    LOCAL_BRANCH_UNATTACHED = "local_branch_unattached"
    REMOTE_INSPECTION_FAILED = "remote_inspection_failed"
    REMOTE_BRANCH_NEW = "remote_branch_new"
    REMOTE_BRANCH_UPDATED = "remote_branch_updated"
    REMOTE_BRANCH_NO_LONGER_ADVERTISED = "remote_branch_no_longer_advertised"
    REMOTE_BRANCH_POSSIBLE_RENAME = "remote_branch_possible_rename"


class RepositoryHealth(str, Enum):
    """Aggregate status. Errors block work; a missing repository is unavailable."""

    HEALTHY = "healthy"
    NEEDS_ATTENTION = "needs_attention"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class RepositoryDiagnostic:
    """One stable, actionable finding derived from typed Git/filesystem facts."""

    code: DiagnosticCode
    severity: DiagnosticSeverity
    message: str
    next_step: str
    repository_id: str
    repository_name: str
    repository_path: Path
    worktree_path: Path | None = None
    branch: str | None = None
    upstream: str | None = None
    remote: str | None = None
    head: str | None = None
    upstream_head: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class RepositoryDiagnosticReport:
    """One repository's status, lifecycle observations and ordered diagnostics."""

    status: RepositoryStatus
    health: RepositoryHealth
    diagnostics: tuple[RepositoryDiagnostic, ...]
    lifecycle_review: WorktreeLifecycleReview | None

    @property
    def severity_counts(self) -> dict[str, int]:
        return {
            severity.value: sum(item.severity is severity for item in self.diagnostics)
            for severity in DiagnosticSeverity
        }

    @property
    def code_counts(self) -> dict[str, int]:
        return {
            code.value: sum(item.code is code for item in self.diagnostics)
            for code in DiagnosticCode
        }


RemoteInspectionInput = RemoteBranchInspection | RemoteBranchInspectionError


class RepositoryDiagnosticsService:
    """Combine existing read-only snapshots without fetching or polling."""

    def __init__(
        self,
        registry: RepositoryRegistry,
        *,
        runner: GitRunner | None = None,
    ) -> None:
        self.registry = registry
        self.runner = runner or GitRunner()
        self.status_service = RepositoryStatusService(registry, runner=self.runner)

    def collect(
        self,
        *,
        remote_inspections: Mapping[str, Sequence[RemoteInspectionInput]] | None = None,
    ) -> tuple[RepositoryDiagnosticReport, ...]:
        """Collect local diagnostics; optionally project already-completed remote queries.

        `remote_inspections` is keyed by repository ID. Supplying an inspection
        result never causes this service to contact the remote itself.
        """
        supplied = remote_inspections or {}
        reports: list[RepositoryDiagnosticReport] = []
        for status in self.status_service.collect():
            records: list[RepositoryDiagnostic] = []
            lifecycle: WorktreeLifecycleReview | None = None
            repository = status.repository

            if status.error is not None:
                records.append(self._record(
                    repository,
                    DiagnosticCode.REPOSITORY_UNAVAILABLE,
                    DiagnosticSeverity.ERROR,
                    f"Repository could not be inspected: {status.error}",
                    "Check that the registered repository path still exists and is accessible.",
                    detail=status.error,
                ))
            elif status.inventory is not None:
                try:
                    lifecycle = review_branch_inventory(status.inventory)
                except WorktreeLifecycleReviewError as exc:
                    records.append(self._record(
                        repository,
                        DiagnosticCode.WORKTREE_PATH_INSPECTION_FAILED,
                        DiagnosticSeverity.ERROR,
                        f"A registered worktree path could not be inspected: {exc.detail}",
                        "Check the path and its permissions; no cleanup or deletion was attempted.",
                        worktree_path=exc.path,
                        detail=exc.detail,
                    ))
                records.extend(self._status_diagnostics(repository, status))
                if lifecycle is not None:
                    records.extend(self._lifecycle_diagnostics(repository, lifecycle))

            for inspection in supplied.get(repository.id, ()):
                records.extend(self._remote_diagnostics(repository, inspection))

            records.sort(key=lambda item: (
                item.worktree_path.as_posix().casefold() if item.worktree_path else "",
                item.code.value,
                item.branch.casefold() if item.branch else "",
                item.branch or "",
                item.remote or "",
                item.message,
            ))
            health = self._health(status, records)
            reports.append(RepositoryDiagnosticReport(
                status=status,
                health=health,
                diagnostics=tuple(records),
                lifecycle_review=lifecycle,
            ))
        return tuple(reports)

    def _status_diagnostics(
        self,
        repository: RepositoryRecord,
        status: RepositoryStatus,
    ) -> list[RepositoryDiagnostic]:
        records: list[RepositoryDiagnostic] = []
        for item in status.worktrees:
            worktree = item.worktree
            common = {
                "worktree_path": worktree.path,
                "branch": worktree.branch,
                "upstream": item.configured_upstream_ref or item.upstream,
                "remote": item.configured_remote,
                "head": item.head,
                "upstream_head": item.upstream_head,
            }
            if item.error is not None:
                code = (
                    DiagnosticCode.UPSTREAM_RESOLUTION_FAILED
                    if item.upstream_availability is UpstreamAvailability.RESOLUTION_ERROR
                    else DiagnosticCode.WORKTREE_STATUS_FAILED
                )
                records.append(self._record(
                    repository, code, DiagnosticSeverity.ERROR,
                    f"Status could not be established: {item.error}",
                    "Inspect the repository and worktree state before attempting synchronization.",
                    detail=item.error, **common,
                ))
            if worktree.bare:
                records.append(self._record(
                    repository, DiagnosticCode.WORKTREE_BARE, DiagnosticSeverity.INFO,
                    "This is a bare worktree and is not a checked-out branch directory.",
                    "No action is needed unless this repository layout was unexpected.",
                    **common,
                ))
                continue
            if item.dirty is True:
                records.append(self._record(
                    repository, DiagnosticCode.WORKTREE_DIRTY, DiagnosticSeverity.WARNING,
                    "Uncommitted or untracked changes are present; automatic synchronization must remain paused.",
                    "Review and commit or otherwise handle the changes using your normal Git workflow.",
                    **common,
                ))
            if item.conflicted:
                records.append(self._record(
                    repository, DiagnosticCode.WORKTREE_CONFLICTED, DiagnosticSeverity.ERROR,
                    "Git reports unresolved merge-conflict entries in the index.",
                    "Resolve the conflicts manually in GitHub Desktop or your normal Git workflow; Git Branch Manager will not merge or resolve them automatically.",
                    **common,
                ))

            if item.error is None:
                availability = item.upstream_availability
                if availability is UpstreamAvailability.NOT_CONFIGURED:
                    records.append(self._record(
                        repository, DiagnosticCode.UPSTREAM_NOT_CONFIGURED, DiagnosticSeverity.WARNING,
                        "This local branch has no configured upstream.",
                        "Review the intended remote and upstream branch before configuring tracking.",
                        **common,
                    ))
                elif availability is UpstreamAvailability.REMOTE_MISSING:
                    records.append(self._record(
                        repository, DiagnosticCode.UPSTREAM_REMOTE_MISSING, DiagnosticSeverity.WARNING,
                        f"The branch is configured to use remote {item.configured_remote!r}, but that remote is not configured.",
                        "Review the repository's remote configuration; no remote was added automatically.",
                        **common,
                    ))
                elif availability is UpstreamAvailability.TRACKING_REF_MISSING:
                    records.append(self._record(
                        repository, DiagnosticCode.UPSTREAM_TRACKING_REF_MISSING, DiagnosticSeverity.WARNING,
                        f"The configured upstream tracking ref {item.configured_upstream_ref!r} is absent from the local cache.",
                        "Review the remote and perform an explicit fetch when you are ready; diagnostics did not fetch.",
                        **common,
                    ))
                elif availability is UpstreamAvailability.TRACKING_REF_UNMAPPED:
                    records.append(self._record(
                        repository, DiagnosticCode.UPSTREAM_TRACKING_REF_UNMAPPED, DiagnosticSeverity.WARNING,
                        "The configured upstream could not be mapped through the remote's fetch refspec.",
                        "Review branch tracking and remote fetch refspec configuration.",
                        **common,
                    ))

            if item.error is None and item.ahead is not None and item.behind is not None:
                if item.ahead > 0 and item.behind > 0:
                    records.append(self._record(
                        repository, DiagnosticCode.DIVERGED_HISTORY, DiagnosticSeverity.WARNING,
                        f"Local and upstream histories have diverged ({item.ahead} local-only and {item.behind} upstream-only commit(s)).",
                        "Reconcile the histories manually after reviewing both sides. No merge or conflict resolution was attempted.",
                        **common,
                    ))
                elif item.ahead > 0:
                    records.append(self._record(
                        repository, DiagnosticCode.LOCAL_AHEAD, DiagnosticSeverity.INFO,
                        f"The local branch is ahead of its cached upstream by {item.ahead} commit(s).",
                        "Review the commits; a normal non-force push may be previewed separately.",
                        **common,
                    ))
                elif item.behind > 0 and item.fast_forward_safe is True:
                    records.append(self._record(
                        repository, DiagnosticCode.UPSTREAM_AHEAD_FAST_FORWARD, DiagnosticSeverity.INFO,
                        f"The cached upstream is ahead by {item.behind} commit(s), and fast-forward ancestry is verified.",
                        "A separate synchronization preview may offer a fast-forward.",
                        **common,
                    ))
                elif item.behind > 0:
                    records.append(self._record(
                        repository, DiagnosticCode.UPSTREAM_AHEAD_UNSAFE, DiagnosticSeverity.WARNING,
                        f"The cached upstream is ahead by {item.behind} commit(s), but safe fast-forward ancestry is not verified.",
                        "Review the history manually before updating this worktree.",
                        **common,
                    ))
        return records

    def _lifecycle_diagnostics(
        self,
        repository: RepositoryRecord,
        review: WorktreeLifecycleReview,
    ) -> list[RepositoryDiagnostic]:
        records: list[RepositoryDiagnostic] = []
        mapping = {
            WorktreeReviewKind.PRUNABLE: (
                DiagnosticCode.WORKTREE_PRUNABLE, DiagnosticSeverity.WARNING,
                "Git marks this worktree as prunable.",
                "Review the registration and path. Do not prune or remove it automatically.",
            ),
            WorktreeReviewKind.MISSING_PATH: (
                DiagnosticCode.WORKTREE_MISSING, DiagnosticSeverity.WARNING,
                "The registered worktree path does not exist.",
                "Locate or restore the worktree before considering any separate cleanup action.",
            ),
            WorktreeReviewKind.PATH_NOT_DIRECTORY: (
                DiagnosticCode.WORKTREE_NOT_DIRECTORY, DiagnosticSeverity.WARNING,
                "The registered worktree path is not a directory.",
                "Review the path and its contents; do not overwrite it.",
            ),
            WorktreeReviewKind.DETACHED: (
                DiagnosticCode.WORKTREE_DETACHED, DiagnosticSeverity.WARNING,
                "This worktree has a detached HEAD.",
                "Review the recorded commit and choose a branch only through an explicit workflow.",
            ),
            WorktreeReviewKind.LOCKED: (
                DiagnosticCode.WORKTREE_LOCKED, DiagnosticSeverity.WARNING,
                "This worktree is locked.",
                "Review the lock reason; diagnostics will not unlock the worktree.",
            ),
        }
        for warning in review.worktree_warnings:
            worktree = warning.worktree
            for finding in warning.findings:
                code, severity, message, next_step = mapping[finding.kind]
                records.append(self._record(
                    repository, code, severity, message, next_step,
                    worktree_path=worktree.path, branch=worktree.branch,
                    head=worktree.head, detail=finding.reason,
                ))
        for candidate in review.attachable_branches:
            branch = candidate.branch
            records.append(self._record(
                repository, DiagnosticCode.LOCAL_BRANCH_UNATTACHED, DiagnosticSeverity.INFO,
                f"Local branch {branch.name!r} has no registered worktree.",
                "Create a worktree only through an explicit, reviewed operation.",
                branch=branch.name, upstream=branch.upstream,
                head=branch.commit,
            ))
        return records

    def _remote_diagnostics(
        self,
        repository: RepositoryRecord,
        inspection: RemoteInspectionInput,
    ) -> list[RepositoryDiagnostic]:
        if isinstance(inspection, RemoteBranchInspectionError):
            return [self._record(
                repository, DiagnosticCode.REMOTE_INSPECTION_FAILED, DiagnosticSeverity.ERROR,
                str(inspection),
                "Check the configured remote and network/authentication state, then explicitly retry inspection.",
                remote=inspection.remote, detail=str(inspection),
            )]
        records: list[RepositoryDiagnostic] = []
        mapping = {
            RemoteBranchClassification.NEW_REMOTE_BRANCH: (
                DiagnosticCode.REMOTE_BRANCH_NEW, DiagnosticSeverity.INFO,
                "A branch is advertised by the remote but is not present in the cached comparison.",
                "Review the branch; creating local state requires a separate explicit operation.",
            ),
            RemoteBranchClassification.UPDATED_REMOTE_BRANCH: (
                DiagnosticCode.REMOTE_BRANCH_UPDATED, DiagnosticSeverity.WARNING,
                "The advertised remote branch differs from its cached tracking ref.",
                "Review the remote update and explicitly fetch before using cached synchronization previews.",
            ),
            RemoteBranchClassification.NO_LONGER_ADVERTISED: (
                DiagnosticCode.REMOTE_BRANCH_NO_LONGER_ADVERTISED, DiagnosticSeverity.WARNING,
                "A cached remote-tracking branch is no longer advertised by the remote.",
                "Review the branch and any associated worktrees; nothing was deleted or pruned.",
            ),
            RemoteBranchClassification.UNCHANGED: None,
            RemoteBranchClassification.POSSIBLE_RENAME: None,
        }
        for change in inspection.changes:
            mapped = mapping[change.classification]
            if mapped is None:
                continue
            code, severity, message, next_step = mapped
            records.append(self._record(
                repository, code, severity, message, next_step,
                branch=change.branch, remote=inspection.remote,
                head=change.advertised_commit or change.cached_commit,
                detail=change.classification.value,
            ))
        for rename in inspection.possible_renames:
            records.append(self._record(
                repository, DiagnosticCode.REMOTE_BRANCH_POSSIBLE_RENAME, DiagnosticSeverity.INFO,
                f"Remote branches {rename.previous_name!r} and {rename.new_name!r} share the same tip; this may indicate a rename.",
                "Treat this as a hypothesis and review both names; no local branch was retargeted.",
                remote=rename.remote, branch=rename.new_name,
                head=rename.commit, detail=rename.previous_name,
            ))
        return records

    @staticmethod
    def _record(
        repository: RepositoryRecord,
        code: DiagnosticCode,
        severity: DiagnosticSeverity,
        message: str,
        next_step: str,
        *,
        worktree_path: Path | None = None,
        branch: str | None = None,
        upstream: str | None = None,
        remote: str | None = None,
        head: str | None = None,
        upstream_head: str | None = None,
        detail: str | None = None,
    ) -> RepositoryDiagnostic:
        return RepositoryDiagnostic(
            code=code, severity=severity, message=message, next_step=next_step,
            repository_id=repository.id, repository_name=repository.name,
            repository_path=repository.path, worktree_path=worktree_path,
            branch=branch, upstream=upstream, remote=remote,
            head=head, upstream_head=upstream_head, detail=detail,
        )

    @staticmethod
    def _health(
        status: RepositoryStatus,
        records: Sequence[RepositoryDiagnostic],
    ) -> RepositoryHealth:
        if status.error is not None:
            return RepositoryHealth.UNAVAILABLE
        if any(item.severity is DiagnosticSeverity.ERROR for item in records):
            return RepositoryHealth.BLOCKED
        if any(item.severity is DiagnosticSeverity.WARNING for item in records):
            return RepositoryHealth.NEEDS_ATTENTION
        return RepositoryHealth.HEALTHY
