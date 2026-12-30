"""Read-only review projection for Git branch/worktree lifecycle state."""
from __future__ import annotations

import stat
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from .git import GitError
from .worktrees import BranchInventory, LocalBranchInfo, WorktreeInfo, WorktreeManager


class WorktreeLifecycleReviewError(GitError):
    """A worktree path could not be inspected without ambiguity."""

    def __init__(self, path: Path, message: str) -> None:
        self.path = Path(path)
        self.detail = message
        super().__init__(f"Could not inspect registered worktree path {self.path}: {message}")


class WorktreeReviewKind(str, Enum):
    """Non-executing findings that require attention or explanation."""

    PRUNABLE = "prunable"
    MISSING_PATH = "missing_path"
    PATH_NOT_DIRECTORY = "path_not_directory"
    DETACHED = "detached"
    LOCKED = "locked"


@dataclass(frozen=True, slots=True)
class WorktreeReviewFinding:
    """One typed finding attached to the original worktree record."""

    kind: WorktreeReviewKind
    reason: str


@dataclass(frozen=True, slots=True)
class WorktreeReviewRecord:
    """A worktree with one or more findings; never an instruction to clean it up."""

    worktree: WorktreeInfo
    findings: tuple[WorktreeReviewFinding, ...]


@dataclass(frozen=True, slots=True)
class AttachableBranchCandidate:
    """An informational local branch that has no registered worktree path."""

    branch: LocalBranchInfo


@dataclass(frozen=True, slots=True)
class WorktreeLifecycleReview:
    """Warnings and informational branch candidates from one inventory snapshot."""

    worktree_warnings: tuple[WorktreeReviewRecord, ...]
    attachable_branches: tuple[AttachableBranchCandidate, ...]


def review_branch_inventory(inventory: BranchInventory) -> WorktreeLifecycleReview:
    """Project one completed inventory into warnings and attachable candidates.

    This function does not invoke Git or mutate the filesystem. It reads only
    path metadata needed to distinguish missing/non-directory worktrees from
    existing directories. Existing branch-to-worktree associations are
    authoritative for this snapshot, even when their path is no longer present.
    """
    warnings: list[WorktreeReviewRecord] = []
    ordered_worktrees = sorted(
        inventory.worktrees,
        key=lambda item: (str(item.path).casefold(), str(item.path)),
    )

    for worktree in ordered_worktrees:
        findings: list[WorktreeReviewFinding] = []
        if worktree.prunable_reason is not None:
            findings.append(WorktreeReviewFinding(
                WorktreeReviewKind.PRUNABLE,
                worktree.prunable_reason,
            ))

        try:
            metadata = worktree.path.stat()
        except FileNotFoundError:
            findings.append(WorktreeReviewFinding(
                WorktreeReviewKind.MISSING_PATH,
                "The registered worktree path does not exist.",
            ))
        except NotADirectoryError:
            findings.append(WorktreeReviewFinding(
                WorktreeReviewKind.PATH_NOT_DIRECTORY,
                "A component of the registered worktree path is not a directory.",
            ))
        except OSError as exc:
            raise WorktreeLifecycleReviewError(worktree.path, str(exc)) from exc
        else:
            if not stat.S_ISDIR(metadata.st_mode):
                findings.append(WorktreeReviewFinding(
                    WorktreeReviewKind.PATH_NOT_DIRECTORY,
                    "The registered worktree path exists but is not a directory.",
                ))

        if worktree.detached:
            findings.append(WorktreeReviewFinding(
                WorktreeReviewKind.DETACHED,
                "The worktree is detached; its recorded HEAD is preserved for review.",
            ))
        if worktree.locked_reason is not None:
            findings.append(WorktreeReviewFinding(
                WorktreeReviewKind.LOCKED,
                worktree.locked_reason,
            ))

        if findings:
            warnings.append(WorktreeReviewRecord(worktree, tuple(findings)))

    candidates = tuple(
        AttachableBranchCandidate(branch)
        for branch in sorted(
            (item for item in inventory.local_branches if not item.worktree_paths),
            key=lambda item: (item.name.casefold(), item.name, item.ref),
        )
    )
    return WorktreeLifecycleReview(tuple(warnings), candidates)


class WorktreeLifecycleReviewer:
    """Create a review from exactly one read-only inventory snapshot."""

    def __init__(self, worktrees: WorktreeManager) -> None:
        self.worktrees = worktrees

    def review(self) -> WorktreeLifecycleReview:
        """Read inventory once, then classify it without Git mutations."""
        inventory = self.worktrees.inventory_branches()
        return review_branch_inventory(inventory)
