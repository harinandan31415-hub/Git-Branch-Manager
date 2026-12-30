"""Reviewed creation of local worktrees from cached remote-tracking refs."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .git import GitCommandError, GitError
from .worktrees import WorktreeInfo, WorktreeSafetyError

if TYPE_CHECKING:
    from .worktrees import WorktreeManager


_OBJECT_ID_RE = re.compile(r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")


class RemoteWorktreeCreationError(GitError):
    """A reviewed creation could not finish; partial Git state is preserved."""

    def __init__(
        self,
        message: str,
        *,
        plan: "RemoteWorktreePlan | None" = None,
        branch_exists: bool = False,
        worktree: WorktreeInfo | None = None,
    ) -> None:
        self.plan = plan
        self.branch_exists = branch_exists
        self.worktree = worktree
        partial = branch_exists or worktree is not None
        suffix = (
            " Partial Git state was preserved; no automatic cleanup was attempted."
            if partial else ""
        )
        super().__init__(message + suffix)


@dataclass(frozen=True, slots=True)
class RemoteWorktreePlan:
    """Immutable approval data bound to one cached remote ref and destination."""

    repository: Path
    remote: str
    remote_branch: str
    local_branch: str
    remote_tracking_ref: str
    expected_commit: str
    destination: Path


@dataclass(frozen=True, slots=True)
class RemoteWorktreeCreationResult:
    """Verified worktree creation and its configured upstream."""

    plan: RemoteWorktreePlan
    worktree: WorktreeInfo
    upstream_ref: str


class RemoteWorktreeCoordinator:
    """Preview and execute creation from one exact cached remote-tracking ref.

    This service never fetches or prunes. A preview is tied to the cached ref's
    exact object ID. Execution revalidates all preconditions, creates from that
    immutable object ID, configures the upstream, and verifies the resulting
    branch/worktree. Failures after partial creation preserve that state.
    """

    def __init__(self, worktrees: "WorktreeManager") -> None:
        self.worktrees = worktrees
        self.runner = worktrees.runner
        self.repository = worktrees.repository.resolve()

    def preview(
        self,
        remote: str,
        remote_branch: str,
        local_branch: str,
        destination: str | os.PathLike[str],
    ) -> RemoteWorktreePlan:
        """Build a read-only plan; no remote communication or local mutation."""
        remote_tracking_ref, expected_commit = self._resolve_cached_remote(remote, remote_branch)
        self._validate_local_branch(local_branch)
        target = self._validate_destination(destination)
        self._assert_local_branch_absent(local_branch)
        return RemoteWorktreePlan(
            repository=self.repository,
            remote=remote,
            remote_branch=remote_branch,
            local_branch=local_branch,
            remote_tracking_ref=remote_tracking_ref,
            expected_commit=expected_commit,
            destination=target,
        )

    def execute(self, plan: RemoteWorktreePlan) -> RemoteWorktreeCreationResult:
        """Revalidate and execute an exact reviewed plan without automatic rollback."""
        if not isinstance(plan, RemoteWorktreePlan):
            raise TypeError("plan must be a RemoteWorktreePlan created by preview()")
        try:
            plan_repository = Path(plan.repository).expanduser().resolve()
        except (TypeError, OSError, ValueError) as exc:
            raise RemoteWorktreeCreationError("The plan contains an invalid repository path", plan=plan) from exc
        if plan_repository != self.repository:
            raise RemoteWorktreeCreationError("The plan belongs to a different repository", plan=plan)
        if not isinstance(plan.expected_commit, str) or not _OBJECT_ID_RE.fullmatch(plan.expected_commit):
            raise RemoteWorktreeCreationError("The plan contains an invalid commit ID", plan=plan)

        # Revalidate immediately before the first mutating Git command.
        current_ref, current_commit = self._resolve_cached_remote(plan.remote, plan.remote_branch)
        if current_ref != plan.remote_tracking_ref or current_commit != plan.expected_commit:
            raise RemoteWorktreeCreationError(
                "The cached remote-tracking ref changed since preview; rebuild the preview before creating the worktree",
                plan=plan,
            )
        self._validate_local_branch(plan.local_branch)
        self._assert_local_branch_absent(plan.local_branch)
        target = self._validate_destination(plan.destination)
        if target != plan.destination:
            raise RemoteWorktreeCreationError("The destination path changed since preview", plan=plan)

        try:
            created = self.worktrees.create_branch(
                plan.local_branch,
                plan.destination,
                plan.expected_commit,
            )
            self.runner.run(
                [
                    "branch",
                    f"--set-upstream-to={plan.remote_tracking_ref}",
                    "--",
                    plan.local_branch,
                ],
                cwd=self.repository,
            )
            inventory = self.worktrees.list()
            registered = next(
                (
                    item for item in inventory
                    if item.path.resolve() == plan.destination
                    and item.branch == plan.local_branch
                ),
                None,
            )
            if registered is None:
                raise WorktreeSafetyError(
                    "Git reported creation, but the exact destination/branch pair is not registered"
                )
            if registered.head != plan.expected_commit:
                raise WorktreeSafetyError(
                    "The created worktree HEAD does not match the reviewed commit ID"
                )
            upstream = self.runner.run(
                [
                    "for-each-ref",
                    "--format=%(upstream)",
                    f"refs/heads/{plan.local_branch}",
                ],
                cwd=self.repository,
            ).stdout.strip()
            if upstream != plan.remote_tracking_ref:
                raise WorktreeSafetyError(
                    "The created local branch does not have the reviewed remote-tracking upstream"
                )
            if created.worktree.head != plan.expected_commit:
                raise WorktreeSafetyError(
                    "Worktree creation returned a HEAD that differs from the reviewed commit ID"
                )
            return RemoteWorktreeCreationResult(
                plan=plan,
                worktree=registered,
                upstream_ref=upstream,
            )
        except (GitError, OSError) as exc:
            branch_exists, partial_worktree = self._partial_state(plan)
            raise RemoteWorktreeCreationError(
                f"Could not complete reviewed remote worktree creation: {exc}",
                plan=plan,
                branch_exists=branch_exists,
                worktree=partial_worktree,
            ) from exc

    def _resolve_cached_remote(self, remote: str, branch: str) -> tuple[str, str]:
        if not isinstance(remote, str) or not remote or any(char in remote for char in "\x00\r\n"):
            raise RemoteWorktreeCreationError("Remote name must be a non-empty configured remote")
        if not isinstance(branch, str) or not branch or "\x00" in branch or branch.startswith("refs/"):
            raise RemoteWorktreeCreationError("Remote branch must be a short branch name")
        branch_ref = f"refs/heads/{branch}"
        valid_branch = self.runner.run(
            ["check-ref-format", branch_ref], cwd=self.repository, check=False
        )
        if valid_branch.returncode != 0:
            raise RemoteWorktreeCreationError(f"Invalid remote branch name: {branch!r}")

        configured = self.runner.run(["remote"], cwd=self.repository).stdout.splitlines()
        if remote not in configured:
            raise RemoteWorktreeCreationError(f"Remote {remote!r} is not configured in this repository")

        ref = f"refs/remotes/{remote}/{branch}"
        valid_ref = self.runner.run(["check-ref-format", ref], cwd=self.repository, check=False)
        if valid_ref.returncode != 0:
            raise RemoteWorktreeCreationError("The requested remote-tracking ref is invalid")
        inventory = self.worktrees.inventory_branches()
        matches = [
            item for item in inventory.remote_branches
            if item.remote == remote and item.name == branch and item.ref == ref
        ]
        if len(matches) != 1:
            raise RemoteWorktreeCreationError(
                f"Cached remote-tracking branch {remote}/{branch} was not found uniquely; fetch it explicitly, then preview again"
            )
        commit = matches[0].commit
        if not _OBJECT_ID_RE.fullmatch(commit):
            raise RemoteWorktreeCreationError("The cached remote-tracking branch has an invalid object ID")
        return ref, commit

    def _validate_local_branch(self, branch: str) -> None:
        if not isinstance(branch, str) or not branch or "\x00" in branch or branch.startswith("refs/"):
            raise RemoteWorktreeCreationError("Local branch must be a non-empty short branch name")
        valid = self.runner.run(
            ["check-ref-format", f"refs/heads/{branch}"],
            cwd=self.repository,
            check=False,
        )
        if valid.returncode != 0:
            raise RemoteWorktreeCreationError(f"Invalid local branch name: {branch!r}")

    def _assert_local_branch_absent(self, branch: str) -> None:
        result = self.runner.run(
            ["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
            cwd=self.repository,
            check=False,
        )
        if result.returncode == 0:
            raise RemoteWorktreeCreationError(
                f"Local branch {branch!r} already exists; it will not be overwritten"
            )
        if result.returncode != 1:
            raise GitCommandError(result)

    def _validate_destination(self, destination: str | os.PathLike[str]) -> Path:
        candidate = Path(destination).expanduser().absolute()
        if candidate.name in {".", "..", ""}:
            raise RemoteWorktreeCreationError("Destination must name a new directory, not its parent")
        if not candidate.parent.is_dir():
            raise RemoteWorktreeCreationError(
                f"Destination parent directory does not exist: {candidate.parent}"
            )
        target = candidate.parent.resolve() / candidate.name
        if os.path.lexists(target):
            raise RemoteWorktreeCreationError(
                f"Destination already exists; refusing to use or alter it: {target}"
            )
        for item in self.worktrees.list():
            registered_path = item.path.resolve()
            if (
                target == registered_path
                or registered_path in target.parents
                or target in registered_path.parents
            ):
                raise RemoteWorktreeCreationError(
                    "Destination must not be inside, contain, or replace a registered worktree"
                )
        return target

    def _partial_state(self, plan: RemoteWorktreePlan) -> tuple[bool, WorktreeInfo | None]:
        branch_exists = False
        worktree = None
        try:
            branch_exists_result = self.runner.run(
                ["show-ref", "--verify", "--quiet", f"refs/heads/{plan.local_branch}"],
                cwd=self.repository,
                check=False,
            )
            branch_exists = branch_exists_result.returncode == 0
            for item in self.worktrees.list():
                try:
                    same_path = item.path.resolve() == plan.destination
                except OSError:
                    same_path = item.path.absolute() == plan.destination
                if same_path or item.branch == plan.local_branch:
                    worktree = item
                    break
        except (GitError, OSError):
            pass
        return branch_exists, worktree
