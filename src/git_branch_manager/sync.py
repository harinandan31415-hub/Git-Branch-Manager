"""Guarded, one-worktree synchronization with cross-process branch locks.

The coordinator refreshes only the configured upstream tracking ref, then
re-checks the worktree and ancestry before performing a normal push or a
fast-forward-only update. It never force-pushes, stashes, resets, cleans or
attempts conflict resolution.
"""
from __future__ import annotations

import errno
import hashlib
import os
import time
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Iterator

from .git import GitCommandError, GitError, GitRunner
from .registry import RegistryError, RepositoryRecord, RepositoryRegistry
from .status import (
    RepositoryStatus,
    RepositoryStatusService,
    SyncAction,
    SyncPlanner,
    WorktreeStatus,
)
from .worktrees import WorktreeInfo, WorktreeManager


class SyncOperation(str, Enum):
    REFRESH_UPSTREAM = "refresh-upstream"
    PUSH = "push"
    FAST_FORWARD = "fast-forward"


class SyncBusyError(RuntimeError):
    """Raised when another process or thread owns the branch operation lock."""


class SyncSafetyError(RuntimeError):
    """Raised when the requested operation cannot be proven safe."""


@dataclass(frozen=True, slots=True)
class SyncOperationResult:
    """Outcome of one explicitly requested operation."""

    operation: SyncOperation
    success: bool
    worktree_path: Path
    branch: str | None
    before: WorktreeStatus | None
    after: WorktreeStatus | None
    message: str


_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


class _BranchLock:
    """Cross-process file lock plus an in-process thread lock."""

    def __init__(self, path: Path, timeout: float) -> None:
        if timeout < 0:
            raise ValueError("lock timeout cannot be negative")
        self.path = path
        self.timeout = timeout
        self._file = None
        self._thread_lock: threading.Lock | None = None

    def __enter__(self) -> "_BranchLock":
        key = str(self.path)
        with _THREAD_LOCKS_GUARD:
            self._thread_lock = _THREAD_LOCKS.setdefault(key, threading.Lock())
        if not self._thread_lock.acquire(timeout=self.timeout):
            raise SyncBusyError("Another synchronization operation is already running for this branch")

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._file = self.path.open("a+b")
            self._file.seek(0, os.SEEK_END)
            if self._file.tell() == 0:
                self._file.write(b"\0")
                self._file.flush()
            deadline = time.monotonic() + self.timeout
            while True:
                self._file.seek(0)
                try:
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return self
                except OSError as exc:
                    retryable = exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK} or getattr(exc, "winerror", None) in {33, 36}
                    if not retryable:
                        raise
                    if time.monotonic() >= deadline:
                        raise SyncBusyError(
                            "Another process is already synchronizing this repository branch"
                        ) from exc
                    time.sleep(min(0.05, max(0.001, deadline - time.monotonic())))
        except Exception:
            self._close_file()
            self._thread_lock.release()
            self._thread_lock = None
            raise

    def __exit__(self, exc_type, exc, traceback) -> None:
        try:
            if self._file is not None:
                self._file.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        finally:
            self._close_file()
            if self._thread_lock is not None:
                self._thread_lock.release()
                self._thread_lock = None

    def _close_file(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


class SyncCoordinator:
    """Execute only fresh, explicitly approved push/fast-forward operations."""

    def __init__(
        self,
        registry: RepositoryRegistry,
        *,
        runner: GitRunner | None = None,
        lock_directory: str | os.PathLike[str] | None = None,
        lock_timeout: float = 0.0,
    ) -> None:
        if lock_timeout < 0:
            raise ValueError("lock_timeout cannot be negative")
        self.registry = registry
        self.runner = runner or GitRunner()
        self.status_service = RepositoryStatusService(registry, runner=self.runner)
        self.planner = SyncPlanner()
        self.lock_directory = (
            Path(lock_directory).expanduser().absolute()
            if lock_directory is not None
            else registry.database.parent / "sync-locks"
        )
        self.lock_timeout = float(lock_timeout)

    def refresh_upstream(
        self,
        worktree_path: str | os.PathLike[str],
        *,
        expected_repository_id: str | None = None,
        expected_branch: str | None = None,
        expected_upstream: str | None = None,
        on_started: Callable[[], None] | None = None,
    ) -> SyncOperationResult:
        """Fetch one configured upstream after rechecking the preview identity.

        When supplied, the repository ID must still identify the same registry
        entry that produced the preview.

        A fetch updates only the remote-tracking ref and is safe on a dirty
        worktree. The callback is committed while holding the branch lock,
        immediately before the fetch begins.
        """
        if expected_repository_id is not None and (
            not isinstance(expected_repository_id, str) or not expected_repository_id.strip()
        ):
            raise ValueError("expected_repository_id must be a non-empty string or None")
        if on_started is not None and not callable(on_started):
            raise TypeError("on_started must be callable")
        display_path = Path(worktree_path).expanduser().absolute()
        before: WorktreeStatus | None = None
        branch: str | None = None
        try:
            record, manager, worktree = self._resolve_registered_worktree(display_path)
            if expected_repository_id is not None and record.id != expected_repository_id:
                raise SyncSafetyError(
                    "The repository registration changed since the preview; rebuild the preview before continuing."
                )
            branch = worktree.branch
            if expected_branch is not None and branch != expected_branch:
                raise SyncSafetyError(
                    f"Previewed branch '{expected_branch}' is no longer checked out; "
                    f"the current branch is '{branch or 'detached'}'."
                )
            with self._lock(record, branch or f"detached:{worktree.head or 'unknown'}"):
                current = self._current_worktree(manager, worktree.path)
                self._assert_same_branch(worktree, current)
                self._assert_refreshable(current)
                before = self.status_service.inspect_worktree(manager, current)
                if before.error:
                    raise SyncSafetyError(
                        f"Could not establish a safe worktree status before fetch: {before.error}"
                    )
                if expected_upstream is not None and before.upstream != expected_upstream:
                    raise SyncSafetyError(
                        f"Previewed upstream '{expected_upstream}' changed to "
                        f"'{before.upstream or 'none'}'; rebuild the preview before fetching."
                    )
                remote, remote_ref, upstream_ref = self._upstream_refs(manager.repository, current)
                if on_started is not None:
                    on_started()
                self._fetch_upstream(manager.repository, remote, remote_ref, upstream_ref)
                current = self._current_worktree(manager, worktree.path)
                self._assert_same_branch(worktree, current)
                if self._upstream_refs(manager.repository, current) != (remote, remote_ref, upstream_ref):
                    raise SyncSafetyError("The branch upstream changed during refresh; inspect it and retry")
                after = self.status_service.inspect_worktree(manager, current)
                if expected_upstream is not None and after.upstream != expected_upstream:
                    raise SyncSafetyError("The configured upstream changed during fetch; rebuild the preview.")
                if after.error:
                    return self._result(
                        SyncOperation.REFRESH_UPSTREAM, False, current.path, branch,
                        before, after, f"Fetched upstream, but result inspection failed: {after.error}",
                    )
                return self._result(
                    SyncOperation.REFRESH_UPSTREAM, True, current.path, branch,
                    before, after, "Fetched the configured upstream tracking ref; the worktree was not changed.",
                )
        except (GitError, RegistryError, OSError, SyncBusyError, SyncSafetyError) as exc:
            return self._result(
                SyncOperation.REFRESH_UPSTREAM, False, display_path, branch, before, None, str(exc)
            )

    def execute(
        self,
        worktree_path: str | os.PathLike[str],
        expected_action: SyncAction,
        *,
        expected_repository_id: str | None = None,
        expected_branch: str | None = None,
        expected_upstream: str | None = None,
        expected_head: str | None = None,
        expected_upstream_head: str | None = None,
        on_started: Callable[[], None] | None = None,
    ) -> SyncOperationResult:
        """Refresh and execute only the exact repository and commit pair shown in a preview.

        Repository registration ID, branch, upstream, local HEAD and cached
        upstream HEAD expectations bind the operation to one immutable preview. The upstream is fetched under
        the branch lock; if either commit ID differs afterwards, execution is
        rejected even when the proposed action still has the same label.
        """
        if expected_repository_id is not None and (
            not isinstance(expected_repository_id, str) or not expected_repository_id.strip()
        ):
            raise ValueError("expected_repository_id must be a non-empty string or None")
        if not isinstance(expected_action, SyncAction) or expected_action not in {SyncAction.PUSH, SyncAction.FAST_FORWARD}:
            raise ValueError("Only an explicitly previewed push or fast-forward may be executed")
        if not isinstance(expected_branch, str) or not expected_branch:
            raise ValueError("A previewed local branch name is required")
        if not isinstance(expected_head, str) or not expected_head:
            raise ValueError("A previewed local HEAD commit ID is required")
        if expected_upstream_head is not None and (
            not isinstance(expected_upstream_head, str) or not expected_upstream_head
        ):
            raise ValueError("expected_upstream_head must be a non-empty commit ID or None")
        if on_started is not None and not callable(on_started):
            raise TypeError("on_started must be callable")
        operation = SyncOperation.PUSH if expected_action is SyncAction.PUSH else SyncOperation.FAST_FORWARD
        display_path = Path(worktree_path).expanduser().absolute()
        before: WorktreeStatus | None = None
        branch: str | None = None
        try:
            record, manager, worktree = self._resolve_registered_worktree(display_path)
            if expected_repository_id is not None and record.id != expected_repository_id:
                raise SyncSafetyError(
                    "The repository registration changed since the preview; rebuild the preview before continuing."
                )
            branch = worktree.branch
            if expected_branch is not None and branch != expected_branch:
                raise SyncSafetyError(
                    f"Previewed branch '{expected_branch}' is no longer checked out; "
                    f"the current worktree branch is '{branch or 'detached'}'."
                )
            if branch is None:
                raise SyncSafetyError("Detached HEAD has no local branch to synchronize")
            with self._lock(record, branch):
                self._assert_executable(worktree)
                before = self.status_service.inspect_worktree(manager, worktree)
                self._assert_clean(before)
                if before.head != expected_head:
                    raise SyncSafetyError(
                        "The local HEAD commit changed since the preview; review a fresh preview before syncing."
                    )
                if before.upstream != expected_upstream:
                    raise SyncSafetyError(
                        f"Previewed upstream '{expected_upstream or 'none'}' changed to "
                        f"'{before.upstream or 'none'}'; rebuild the preview before retrying."
                    )
                remote, remote_ref, upstream_ref = self._upstream_refs(manager.repository, worktree)
                if expected_upstream_head is None:
                    raise SyncSafetyError(
                        "The preview did not capture the configured upstream commit; rebuild the preview before syncing."
                    )
                if before.upstream_head != expected_upstream_head:
                    raise SyncSafetyError(
                        "The cached upstream commit changed since the preview; review a fresh preview before syncing."
                    )
                self._assert_same_branch(worktree, self._current_worktree(manager, worktree.path))

                # Journal RUNNING while holding the lock, before Git can mutate refs.
                if on_started is not None:
                    on_started()
                self._fetch_upstream(manager.repository, remote, remote_ref, upstream_ref)

                current = self._current_worktree(manager, worktree.path)
                self._assert_same_branch(worktree, current)
                self._assert_executable(current)
                if self._upstream_refs(manager.repository, current) != (remote, remote_ref, upstream_ref):
                    raise SyncSafetyError("The branch upstream changed during fetch; review the branch configuration and retry")
                fresh_status = self.status_service.inspect_worktree(manager, current)
                self._assert_clean(fresh_status)
                if fresh_status.head != expected_head:
                    raise SyncSafetyError(
                        "The local HEAD commit changed during refresh; the approved commit was not synchronized."
                    )
                if fresh_status.upstream_head != expected_upstream_head:
                    raise SyncSafetyError(
                        "The upstream commit changed after the preview; review a fresh preview before syncing."
                    )
                if expected_upstream is not None and fresh_status.upstream != expected_upstream:
                    raise SyncSafetyError(
                        f"Previewed upstream '{expected_upstream}' changed during validation; "
                        "rebuild the preview before retrying."
                    )
                fresh_plan = self.planner.build((RepositoryStatus(record, (fresh_status,)),))
                actual_action = fresh_plan.items[0].action if fresh_plan.items else SyncAction.REVIEW
                if actual_action is not expected_action:
                    return self._result(
                        operation, False, current.path, branch, before, fresh_status,
                        f"The branch changed after the preview. Its refreshed action is '{actual_action.value}'; review the new preview.",
                    )

                current_head = self._head(manager.repository, branch)
                if current_head != expected_head or current.head != current_head:
                    raise SyncSafetyError(
                        "The checked-out branch moved during validation; the previewed commit was not synchronized."
                    )

                if expected_action is SyncAction.PUSH:
                    self._push(manager.repository, remote, remote_ref, expected_head, branch)
                    # Refresh the tracking ref after a successful push so returned status is current.
                    try:
                        self._fetch_upstream(manager.repository, remote, remote_ref, upstream_ref)
                    except (GitError, OSError) as exc:
                        after = self.status_service.inspect_worktree(manager, self._current_worktree(manager, worktree.path))
                        return self._result(operation, True, current.path, branch, before, after,
                                            f"Push was accepted by GitHub, but post-push status refresh failed: {exc}")
                    target = self._upstream_head(manager.repository, upstream_ref)
                else:
                    target = self._upstream_head(manager.repository, upstream_ref)
                    if target != expected_upstream_head:
                        raise SyncSafetyError(
                            "The upstream commit changed during final validation; review a fresh preview before fast-forwarding."
                        )
                    ancestry = self.runner.run(
                        ["merge-base", "--is-ancestor", current_head, target],
                        cwd=manager.repository,
                        check=False,
                    )
                    if ancestry.returncode != 0:
                        raise SyncSafetyError("Fast-forward ancestry could not be confirmed; no worktree update was attempted")
                    # Git itself performs the final non-destructive fast-forward check.
                    self.runner.run(["merge", "--ff-only", "--no-edit", target], cwd=manager.repository)

                after_worktree = self._current_worktree(manager, worktree.path)
                after = self.status_service.inspect_worktree(manager, after_worktree)
                if expected_action is SyncAction.FAST_FORWARD and after_worktree.head != target:
                    return self._result(operation, False, current.path, branch, before, after,
                                        "Git completed the fast-forward command, but HEAD no longer matches the validated target; inspect the branch before retrying.")
                if after.error:
                    return self._result(operation, True, current.path, branch, before, after,
                                        f"{operation.value.replace('-', ' ').capitalize()} completed, but post-operation status could not be fully read: {after.error}")
                message = "Normal push completed; the refreshed tracking ref was checked." if operation is SyncOperation.PUSH else "Verified fast-forward completed; no merge commit or conflict resolution was attempted."
                return self._result(operation, True, current.path, branch, before, after, message)
        except (GitError, RegistryError, OSError, SyncBusyError, SyncSafetyError) as exc:
            return self._result(operation, False, display_path, branch, before, None, str(exc))

    @contextmanager
    def _lock(self, record: RepositoryRecord, branch: str) -> Iterator[None]:
        identity = f"{os.path.normcase(str(record.common_git_dir.resolve()))}\0{branch}"
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        with _BranchLock(self.lock_directory / f"{digest}.lock", self.lock_timeout):
            yield

    def _resolve_registered_worktree(
        self, path: Path,
    ) -> tuple[RepositoryRecord, WorktreeManager, WorktreeInfo]:
        resolved = path.resolve(strict=True)
        root = self.runner.repository_root(resolved)
        common_output = self.runner.run(["rev-parse", "--git-common-dir"], cwd=root).stdout.strip()
        if not common_output:
            raise SyncSafetyError("Git did not report a common repository directory")
        common_path = Path(common_output)
        if not common_path.is_absolute():
            common_path = root / common_path
        common_dir = common_path.resolve(strict=True)
        key = os.path.normcase(str(common_dir))
        record = None
        for item in self.registry.list():
            try:
                registered_common = os.path.normcase(str(item.common_git_dir.resolve(strict=True)))
            except OSError:
                # A stale registration must not hide a different valid repository.
                continue
            if registered_common == key:
                record = item
                break
        if record is None:
            raise SyncSafetyError("This repository is not registered; register it before synchronizing")
        manager = WorktreeManager(root, runner=self.runner)
        worktree = next((item for item in manager.list() if item.path.resolve() == root.resolve()), None)
        if worktree is None:
            raise SyncSafetyError("The requested path is not a registered Git worktree")
        return record, manager, worktree

    def _current_worktree(self, manager: WorktreeManager, path: Path) -> WorktreeInfo:
        expected = path.resolve()
        current = next((item for item in manager.list() if item.path.resolve() == expected), None)
        if current is None:
            raise SyncSafetyError("The worktree disappeared from Git's worktree registry during synchronization")
        return current

    def _upstream_refs(self, repository: Path, worktree: WorktreeInfo) -> tuple[str, str, str]:
        if worktree.branch is None or worktree.detached:
            raise SyncSafetyError("Detached HEAD has no upstream branch")
        result = self.runner.run(
            ["for-each-ref", "--format=%(upstream:remotename)%09%(upstream:remoteref)%09%(upstream)",
             f"refs/heads/{worktree.branch}"],
            cwd=repository,
            check=False,
        )
        if result.returncode != 0:
            raise GitCommandError(result)
        line = result.stdout.strip()
        if not line:
            raise SyncSafetyError(f"Branch '{worktree.branch}' has no configured upstream")
        fields = line.split("\t")
        if len(fields) != 3:
            raise SyncSafetyError("Git returned an unexpected upstream configuration; review it manually")
        remote, remote_ref, upstream_ref = fields
        if not remote or remote == ".":
            raise SyncSafetyError("Only a configured remote branch can be synchronized automatically")
        if (not remote_ref.startswith("refs/heads/")
                or not upstream_ref.startswith(f"refs/remotes/{remote}/")):
            raise SyncSafetyError("The configured upstream is not a standard tracking ref for its configured remote")
        for ref in (remote_ref, upstream_ref):
            check = self.runner.run(["check-ref-format", ref], cwd=repository, check=False)
            if check.returncode != 0:
                raise SyncSafetyError("The configured upstream contains an invalid Git ref")
        return remote, remote_ref, upstream_ref

    def _fetch_upstream(self, repository: Path, remote: str, remote_ref: str, upstream_ref: str) -> None:
        # The leading '+' updates only the remote-tracking ref, never the local branch.
        self.runner.run(
            ["fetch", "--quiet", "--no-tags", "--no-recurse-submodules", remote,
             f"+{remote_ref}:{upstream_ref}"],
            cwd=repository,
        )

    def _push(self, repository: Path, remote: str, remote_ref: str, head: str, branch: str) -> None:
        remote_branch = remote_ref.removeprefix("refs/heads/")
        if remote_branch != branch:
            raise SyncSafetyError(
                f"Local branch '{branch}' tracks differently named remote branch '{remote_branch}'; automatic push is disabled"
            )
        # Push the exact reviewed commit, not a moving symbolic HEAD. No force option/refspec is used.
        self.runner.run(
            ["push", "--porcelain", "--no-follow-tags", remote, f"{head}:{remote_ref}"],
            cwd=repository,
        )

    def _upstream_head(self, repository: Path, upstream_ref: str) -> str:
        result = self.runner.run(
            ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{upstream_ref}^{{commit}}"],
            cwd=repository,
            check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            raise SyncSafetyError("The refreshed upstream does not resolve to a commit")
        return result.stdout.strip()

    def _head(self, repository: Path, branch: str) -> str:
        symbolic = self.runner.run(["symbolic-ref", "--quiet", "--short", "HEAD"], cwd=repository, check=False)
        if symbolic.returncode != 0 or symbolic.stdout.strip() != branch:
            raise SyncSafetyError("The checked-out branch changed during validation; no push was attempted")
        result = self.runner.run(["rev-parse", "--verify", "HEAD"], cwd=repository)
        head = result.stdout.strip()
        if not head:
            raise SyncSafetyError("The checked-out branch has no commit")
        return head

    @staticmethod
    def _assert_refreshable(worktree: WorktreeInfo) -> None:
        if worktree.bare:
            raise SyncSafetyError("Bare worktrees cannot be synchronized")
        if worktree.detached or worktree.branch is None:
            raise SyncSafetyError("Detached HEAD has no upstream branch")
        if worktree.locked_reason:
            raise SyncSafetyError(f"Worktree is locked: {worktree.locked_reason}")
        if worktree.prunable_reason:
            raise SyncSafetyError(f"Worktree is marked prunable: {worktree.prunable_reason}")

    @classmethod
    def _assert_executable(cls, worktree: WorktreeInfo) -> None:
        cls._assert_refreshable(worktree)

    @staticmethod
    def _assert_same_branch(previous: WorktreeInfo, current: WorktreeInfo) -> None:
        if current.branch != previous.branch or current.detached:
            raise SyncSafetyError("The checked-out branch changed during synchronization; no further action was taken")

    @staticmethod
    def _assert_clean(status: WorktreeStatus) -> None:
        if status.error:
            raise SyncSafetyError(f"Could not establish a safe worktree status: {status.error}")
        if status.dirty is not False:
            raise SyncSafetyError("Uncommitted or untracked changes are present; synchronization is paused")

    @staticmethod
    def _result(
        operation: SyncOperation,
        success: bool,
        path: Path,
        branch: str | None,
        before: WorktreeStatus | None,
        after: WorktreeStatus | None,
        message: str,
    ) -> SyncOperationResult:
        return SyncOperationResult(operation, success, path, branch, before, after, message)
