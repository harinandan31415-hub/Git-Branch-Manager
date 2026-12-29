"""Conservative Git worktree discovery and creation."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .git import GitCommandError, GitError, GitRunner


class WorktreeSafetyError(GitError):
    """Raised when a worktree operation could risk existing user data."""


@dataclass(frozen=True, slots=True)
class WorktreeInfo:
    path: Path
    head: str | None
    branch: str | None
    detached: bool = False
    bare: bool = False
    locked_reason: str | None = None
    prunable_reason: str | None = None


@dataclass(frozen=True, slots=True)
class WorktreeAddResult:
    worktree: WorktreeInfo
    created_branch: bool
    start_commit: str | None = None


class WorktreeManager:
    """Manage worktrees without deleting, resetting or overwriting anything."""

    def __init__(self, repository: str | os.PathLike[str], runner: GitRunner | None = None) -> None:
        self.runner = runner or GitRunner()
        self.repository = self.runner.repository_root(repository)

    def list(self) -> list[WorktreeInfo]:
        """List registered worktrees, including detached, locked and prunable ones."""
        output = self.runner.run(["worktree", "list", "--porcelain"], cwd=self.repository).stdout
        records: list[WorktreeInfo] = []
        current: dict[str, str | bool | None] = {}

        def finish() -> None:
            if not current:
                return
            raw_path = current.get("worktree")
            if isinstance(raw_path, str):
                branch_value = current.get("branch")
                branch = branch_value if isinstance(branch_value, str) else None
                if branch and branch.startswith("refs/heads/"):
                    branch = branch.removeprefix("refs/heads/")
                locked = current.get("locked")
                prunable = current.get("prunable")
                records.append(WorktreeInfo(
                    path=Path(raw_path),
                    head=current.get("HEAD") if isinstance(current.get("HEAD"), str) else None,
                    branch=branch,
                    detached=bool(current.get("detached", False)),
                    bare=bool(current.get("bare", False)),
                    locked_reason=locked if isinstance(locked, str) else None,
                    prunable_reason=prunable if isinstance(prunable, str) else None,
                ))
            current.clear()

        for line in output.splitlines():
            if not line:
                finish()
                continue
            key, _, value = line.partition(" ")
            if key in {"detached", "bare"}:
                current[key] = True
            elif key in {"locked", "prunable"}:
                current[key] = value or "(no reason supplied)"
            elif key in {"worktree", "HEAD", "branch"}:
                current[key] = value
        finish()
        return records

    def add_existing_branch(
        self,
        branch: str,
        destination: str | os.PathLike[str],
    ) -> WorktreeAddResult:
        """Check out an existing local branch into a new, previously absent path."""
        return self._add(branch, destination, start_point=None, create_branch=False)

    def create_branch(
        self,
        branch: str,
        destination: str | os.PathLike[str],
        start_point: str,
    ) -> WorktreeAddResult:
        """Create a new branch from a verified commit and add its worktree."""
        if not isinstance(start_point, str) or not start_point or "\x00" in start_point:
            raise ValueError("start_point must be a non-empty Git revision string")
        verified = self.runner.run(
            ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{start_point}^{{commit}}"],
            cwd=self.repository,
            check=False,
        )
        if verified.returncode != 0:
            raise WorktreeSafetyError("The requested start point does not resolve to a commit")
        commit = verified.stdout.strip()
        if not commit:
            raise WorktreeSafetyError("Git returned no commit ID for the requested start point")
        return self._add(branch, destination, start_point=commit, create_branch=True)

    def _add(
        self,
        branch: str,
        destination: str | os.PathLike[str],
        *,
        start_point: str | None,
        create_branch: bool,
    ) -> WorktreeAddResult:
        if not isinstance(branch, str) or not branch or "\x00" in branch:
            raise ValueError("branch must be a non-empty branch name")
        if branch.startswith("refs/"):
            raise WorktreeSafetyError("Pass a short branch name, not a fully qualified ref")
        ref = f"refs/heads/{branch}"
        valid = self.runner.run(["check-ref-format", ref], cwd=self.repository, check=False)
        if valid.returncode != 0:
            raise WorktreeSafetyError(f"Invalid branch name: {branch!r}")

        candidate = Path(destination).expanduser().absolute()
        if not candidate.parent.is_dir():
            raise WorktreeSafetyError(f"Destination parent directory does not exist: {candidate.parent}")
        # Resolve an existing parent (including symlinks) but do not resolve the
        # not-yet-created leaf. This keeps containment checks meaningful.
        target = candidate.parent.resolve() / candidate.name
        if os.path.lexists(target):
            raise WorktreeSafetyError(f"Destination already exists; refusing to use it: {target}")

        existing_worktrees = self.list()
        for item in existing_worktrees:
            registered_path = item.path.resolve()
            if (target == registered_path or registered_path in target.parents
                    or target in registered_path.parents):
                raise WorktreeSafetyError(
                    "Worktree destination must not be inside, contain, or replace a registered worktree"
                )
        if any(item.branch == branch for item in existing_worktrees):
            raise WorktreeSafetyError(f"Branch {branch!r} is already checked out in a registered worktree")

        branch_exists = self.runner.run(
            ["show-ref", "--verify", "--quiet", ref], cwd=self.repository, check=False
        )
        if create_branch:
            if branch_exists.returncode == 0:
                raise WorktreeSafetyError(f"Branch {branch!r} already exists; refusing to recreate it")
            if branch_exists.returncode != 1:
                raise GitCommandError(branch_exists)
            args = ["worktree", "add", "-b", branch, "--", str(target), str(start_point)]
        else:
            if branch_exists.returncode != 0:
                if branch_exists.returncode != 1:
                    raise GitCommandError(branch_exists)
                raise WorktreeSafetyError(f"Local branch {branch!r} does not exist")
            args = ["worktree", "add", "--", str(target), branch]

        try:
            self.runner.run(args, cwd=self.repository)
        except GitCommandError as exc:
            # Do not attempt automatic cleanup here: preserve evidence and any path
            # Git may have created, and let the caller inspect the failure.
            raise WorktreeSafetyError(str(exc)) from exc

        registered = next((item for item in self.list() if item.path.resolve() == target.resolve()), None)
        if registered is None:
            raise WorktreeSafetyError(
                f"Git reported success but the worktree was not found in its registry: {target}"
            )
        return WorktreeAddResult(worktree=registered, created_branch=create_branch, start_commit=start_point)
