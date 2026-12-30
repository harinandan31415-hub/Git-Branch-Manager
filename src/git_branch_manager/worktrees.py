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


@dataclass(frozen=True, slots=True)
class LocalBranchInfo:
    """One local branch ref and the worktree(s) currently checking it out."""

    name: str
    ref: str
    commit: str
    upstream: str | None
    worktree_paths: tuple[Path, ...]
    configured_remote: str | None = None
    configured_merge_ref: str | None = None
    expected_upstream_ref: str | None = None

    @property
    def checked_out(self) -> bool:
        """Whether a registered Git worktree currently checks out this branch."""
        return bool(self.worktree_paths)


@dataclass(frozen=True, slots=True)
class RemoteBranchInfo:
    """One cached remote-tracking branch; this is not a live remote query."""

    remote: str
    name: str
    ref: str
    commit: str


@dataclass(frozen=True, slots=True)
class SymbolicRemoteHead:
    """A remote's symbolic default-branch pointer, not a selectable branch."""

    remote: str
    ref: str
    target: str
    commit: str


@dataclass(frozen=True, slots=True)
class BranchInventory:
    """Read-only inventory of local refs, cached remote refs and worktrees."""

    local_branches: tuple[LocalBranchInfo, ...]
    remote_branches: tuple[RemoteBranchInfo, ...]
    symbolic_remote_heads: tuple[SymbolicRemoteHead, ...]
    worktrees: tuple[WorktreeInfo, ...]
    configured_remotes: tuple[str, ...] = ()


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

    def inventory_branches(self) -> BranchInventory:
        """Return local and cached remote branch refs joined to current worktrees.

        This operation is strictly read-only and offline: it does not fetch,
        contact remotes, prune refs, check out branches or change worktrees.
        Symbolic remote HEAD refs are reported separately from branch choices.
        """
        output = self.runner.run(
            [
                "for-each-ref",
                "--format=%(refname)%00%(objectname)%00%(upstream)%00%(symref)",
                "refs/heads",
                "refs/remotes",
            ],
            cwd=self.repository,
        ).stdout
        configured_remotes = self.runner.run(
            ["remote"],
            cwd=self.repository,
        ).stdout.splitlines()
        configured_remotes = tuple(sorted(
            {name.strip() for name in configured_remotes if name.strip()},
            key=lambda name: (name.casefold(), name),
        ))
        remote_names = sorted(
            configured_remotes,
            key=lambda name: (-len(name), name.casefold(), name),
        )
        fetch_refspecs: dict[str, tuple[str, ...]] = {}
        for remote_name in remote_names:
            result = self.runner.run(
                ["config", "--get-all", self._subsection_key("remote", remote_name, "fetch")],
                cwd=self.repository,
                check=False,
            )
            if result.returncode not in (0, 1):
                raise GitCommandError(result)
            fetch_refspecs[remote_name] = tuple(
                line.strip() for line in result.stdout.splitlines() if line.strip()
            )

        worktrees = tuple(sorted(self.list(), key=lambda item: str(item.path).casefold()))
        paths_by_branch: dict[str, list[Path]] = {}
        for worktree in worktrees:
            if worktree.branch is not None:
                paths_by_branch.setdefault(worktree.branch, []).append(worktree.path)

        local_branches: list[LocalBranchInfo] = []
        remote_branches: list[RemoteBranchInfo] = []
        symbolic_heads: list[SymbolicRemoteHead] = []

        def remote_identity(ref: str) -> tuple[str, str]:
            prefix = "refs/remotes/"
            if not ref.startswith(prefix):
                raise GitError(f"Unexpected remote-tracking ref: {ref!r}")
            remainder = ref.removeprefix(prefix)
            remote = next(
                (name for name in remote_names if remainder.startswith(name + "/")),
                None,
            )
            if remote is None:
                # Keep stale refs visible even if their remote configuration was
                # removed. In that case the first path segment is the best
                # available remote identity; the full ref remains authoritative.
                remote, separator, branch_name = remainder.partition("/")
                if not separator or not remote or not branch_name:
                    raise GitError(f"Could not identify remote branch name from ref: {ref!r}")
                return remote, branch_name
            branch_name = remainder[len(remote) + 1:]
            if not branch_name:
                raise GitError(f"Could not identify remote branch name from ref: {ref!r}")
            return remote, branch_name

        for line in output.splitlines():
            if not line:
                continue
            fields = line.split("\x00")
            if len(fields) != 4:
                raise GitError("Git returned a malformed branch reference inventory")
            ref, commit, upstream, symref = fields
            if not ref or not commit:
                raise GitError("Git returned a branch reference without its ref name or commit")

            if ref.startswith("refs/heads/"):
                if symref:
                    raise GitError(f"Unexpected symbolic local branch ref: {ref!r}")
                name = ref.removeprefix("refs/heads/")
                configured_remote = self._config_value(self._subsection_key("branch", name, "remote"))
                configured_merge_ref = self._config_value(self._subsection_key("branch", name, "merge"))
                expected_upstream_ref = self._map_fetch_ref(
                    configured_remote,
                    configured_merge_ref,
                    fetch_refspecs.get(configured_remote or "", ()),
                )
                local_branches.append(LocalBranchInfo(
                    name=name,
                    ref=ref,
                    commit=commit,
                    upstream=upstream or None,
                    worktree_paths=tuple(sorted(
                        paths_by_branch.get(name, ()),
                        key=lambda item: str(item).casefold(),
                    )),
                    configured_remote=configured_remote,
                    configured_merge_ref=configured_merge_ref,
                    expected_upstream_ref=expected_upstream_ref,
                ))
                continue

            if not ref.startswith("refs/remotes/"):
                raise GitError(f"Git returned an out-of-scope ref: {ref!r}")
            remote, name = remote_identity(ref)
            if symref:
                if not symref.startswith("refs/remotes/"):
                    raise GitError(f"Unexpected symbolic remote HEAD target: {symref!r}")
                symbolic_heads.append(SymbolicRemoteHead(
                    remote=remote,
                    ref=ref,
                    target=symref,
                    commit=commit,
                ))
            else:
                remote_branches.append(RemoteBranchInfo(
                    remote=remote,
                    name=name,
                    ref=ref,
                    commit=commit,
                ))

        local_branches.sort(key=lambda item: (item.name.casefold(), item.name))
        remote_branches.sort(key=lambda item: (
            item.remote.casefold(), item.name.casefold(), item.remote, item.name
        ))
        symbolic_heads.sort(key=lambda item: (item.remote.casefold(), item.ref))
        return BranchInventory(
            local_branches=tuple(local_branches),
            remote_branches=tuple(remote_branches),
            symbolic_remote_heads=tuple(symbolic_heads),
            worktrees=worktrees,
            configured_remotes=configured_remotes,
        )

    @staticmethod
    def _subsection_key(section: str, subsection: str, key: str) -> str:
        """Build a Git config key, quoting only subsections that contain dots."""
        rendered = f'"{subsection}"' if "." in subsection else subsection
        return f"{section}.{rendered}.{key}"

    def _config_value(self, key: str) -> str | None:
        """Read one local config value without treating absence as an error."""
        result = self.runner.run(
            ["config", "--get", key],
            cwd=self.repository,
            check=False,
        )
        if result.returncode == 1:
            return None
        if result.returncode != 0:
            raise GitCommandError(result)
        value = result.stdout.strip()
        return value or None

    @staticmethod
    def _map_fetch_ref(
        remote: str | None,
        merge_ref: str | None,
        refspecs: tuple[str, ...],
    ) -> str | None:
        """Map branch.<name>.merge through one unambiguous positive fetch refspec."""
        if not remote or not merge_ref:
            return None
        if remote == ".":
            return merge_ref
        mapped: set[str] = set()
        for raw in refspecs:
            spec = raw.removeprefix("+")
            if spec.startswith("^") or ":" not in spec:
                continue
            source, destination = spec.split(":", 1)
            if not source or not destination:
                continue
            if source.count("*") == 1 and destination.count("*") == 1:
                prefix, suffix = source.split("*", 1)
                if merge_ref.startswith(prefix) and merge_ref.endswith(suffix):
                    middle = merge_ref[len(prefix):len(merge_ref) - len(suffix) if suffix else None]
                    mapped.add(destination.replace("*", middle, 1))
            elif "*" not in source and source == merge_ref and "*" not in destination:
                mapped.add(destination)
        return next(iter(mapped)) if len(mapped) == 1 else None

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
