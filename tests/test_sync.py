from __future__ import annotations

import multiprocessing
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from git_branch_manager.git import GitRunner
from git_branch_manager.registry import RepositoryRegistry
from git_branch_manager.status import RepositoryStatusService, SyncAction, SyncPlanner
from git_branch_manager.sync import SyncCoordinator, SyncOperation, _BranchLock, SyncBusyError


def git(cwd: Path, *args: str) -> str:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    p = subprocess.run(["git", *args], cwd=cwd, env=env, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return p.stdout.strip()


def make_repo(path: Path) -> str:
    path.mkdir(parents=True)
    git(path, "init", "-b", "main")
    git(path, "config", "user.name", "Test User")
    git(path, "config", "user.email", "test@example.invalid")
    (path / "README.md").write_text("initial\n", encoding="utf-8")
    git(path, "add", "README.md")
    git(path, "commit", "-m", "initial")
    return git(path, "rev-parse", "HEAD")


def _hold_file_lock(path: str, ready, release) -> None:
    with _BranchLock(Path(path), timeout=5.0):
        ready.set()
        release.wait(5.0)


class SyncCoordinatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.repo = self.base / "Projects" / "Alpha"
        make_repo(self.repo)
        self.remote = self.base / "alpha-remote.git"
        git(self.base, "init", "--bare", str(self.remote))
        git(self.base, "--git-dir", str(self.remote), "symbolic-ref", "HEAD", "refs/heads/main")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        git(self.repo, "push", "--set-upstream", "origin", "main")
        self.runner = GitRunner()
        self.registry = RepositoryRegistry(self.base / "state" / "registry.sqlite3", runner=self.runner)
        self.record = self.registry.register(self.repo).repository
        self.coordinator = SyncCoordinator(
            self.registry, runner=self.runner, lock_directory=self.base / "locks", lock_timeout=0.05
        )
        self.status = RepositoryStatusService(self.registry, runner=self.runner)
        self.planner = SyncPlanner()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def local_commit(self, name="local.txt", body="local\n") -> str:
        (self.repo / name).write_text(body, encoding="utf-8")
        git(self.repo, "add", name)
        git(self.repo, "commit", "-m", "local change")
        return git(self.repo, "rev-parse", "HEAD")

    def peer_commit(self, name="remote.txt", body="remote\n") -> tuple[Path, str]:
        peer = self.base / "peer"
        git(self.base, "clone", str(self.remote), str(peer))
        git(peer, "config", "user.name", "Peer")
        git(peer, "config", "user.email", "peer@example.invalid")
        (peer / name).write_text(body, encoding="utf-8")
        git(peer, "add", name)
        git(peer, "commit", "-m", "remote change")
        git(peer, "push", "origin", "main")
        return peer, git(peer, "rev-parse", "HEAD")

    def current_action(self) -> SyncAction:
        from git_branch_manager.status import RepositoryStatus
        from git_branch_manager.worktrees import WorktreeManager
        manager = WorktreeManager(self.repo, runner=self.runner)
        worktree = manager.list()[0]
        status = self.status.inspect_worktree(manager, worktree)
        return self.planner.build((RepositoryStatus(self.record, (status,)),)).items[0].action

    def preview_item(self):
        plan = self.planner.build(self.status.collect())
        selected = [item for item in plan.items if item.worktree_path.samefile(self.repo)]
        self.assertEqual(len(selected), 1)
        return selected[0]

    def execute_previewed(
        self, item=None, *, action=None, coordinator=None, **overrides,
    ):
        approved = item or self.preview_item()
        expectations = {
            "expected_repository_id": approved.repository_id,
            "expected_branch": approved.branch,
            "expected_upstream": approved.upstream,
            "expected_head": approved.head,
            "expected_upstream_head": approved.upstream_head,
        }
        expectations.update(overrides)
        executor = coordinator or self.coordinator
        return executor.execute(
            self.repo,
            action or approved.action,
            **expectations,
        )

    def test_bulk_fetch_only_preserves_dirty_files_and_does_not_move_head(self) -> None:
        from git_branch_manager.bulk import BulkSyncCoordinator

        self.peer_commit()
        marker = self.repo / "keep-me.txt"
        marker.write_text("uncommitted work", encoding="utf-8")
        original_head = git(self.repo, "rev-parse", "HEAD")

        bulk = BulkSyncCoordinator(
            self.registry,
            runner=self.runner,
            sync_coordinator=self.coordinator,
        )
        preview = bulk.preview()
        # Git may report a Windows 8.3 short path; select by filesystem identity.
        selected = tuple(item for item in preview.items if item.worktree_path.samefile(self.repo))
        self.assertEqual(len(selected), 1)

        result = bulk.fetch_only(preview, selected)

        self.assertTrue(result.results[0].success, result.results[0].message)
        self.assertEqual(result.results[0].operation, SyncOperation.REFRESH_UPSTREAM)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), original_head)
        self.assertEqual(marker.read_text(encoding="utf-8"), "uncommitted work")
        self.assertFalse((self.repo / "remote.txt").exists())
        self.assertEqual(result.results[0].after.behind, 1)
        batch = bulk.journal.get_batch(result.operation_id)
        self.assertEqual(batch.operation, "bulk-fetch")
        self.assertEqual(batch.items[0].status.value, "succeeded")

    def test_bulk_all_eligible_sync_pushes_and_fast_forwards_across_repositories(self) -> None:
        from git_branch_manager.bulk import BulkItemDisposition, BulkSyncCoordinator

        alpha_head = self.local_commit("alpha-local.txt", "alpha local\n")
        beta = self.base / "Projects" / "Beta"
        make_repo(beta)
        beta_remote = self.base / "beta-remote.git"
        git(self.base, "init", "--bare", str(beta_remote))
        git(self.base, "--git-dir", str(beta_remote), "symbolic-ref", "HEAD", "refs/heads/main")
        git(beta, "remote", "add", "origin", str(beta_remote))
        git(beta, "push", "--set-upstream", "origin", "main")

        beta_peer = self.base / "beta-peer"
        git(self.base, "clone", str(beta_remote), str(beta_peer))
        git(beta_peer, "config", "user.name", "Peer")
        git(beta_peer, "config", "user.email", "peer@example.invalid")
        (beta_peer / "remote.txt").write_text("beta remote\n", encoding="utf-8")
        git(beta_peer, "add", "remote.txt")
        git(beta_peer, "commit", "-m", "beta remote change")
        beta_remote_head = git(beta_peer, "rev-parse", "HEAD")
        git(beta_peer, "push", "origin", "main")
        git(beta, "fetch", "origin")
        self.registry.register(beta)

        bulk = BulkSyncCoordinator(
            self.registry, runner=self.runner, sync_coordinator=self.coordinator,
        )
        preview = bulk.preview()
        self.assertEqual(
            {item.action for item in preview.items},
            {SyncAction.PUSH, SyncAction.FAST_FORWARD},
        )

        result = bulk.execute_all_eligible(preview)

        self.assertEqual(result.attempted, 2)
        self.assertEqual(result.succeeded, 2)
        self.assertEqual(result.failed, 0)
        self.assertEqual(
            [item.disposition for item in result.item_results],
            [BulkItemDisposition.SUCCEEDED, BulkItemDisposition.SUCCEEDED],
        )
        self.assertEqual(
            git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main"),
            alpha_head,
        )
        self.assertEqual(git(beta, "rev-parse", "HEAD"), beta_remote_head)
        self.assertEqual((beta / "remote.txt").read_text(encoding="utf-8"), "beta remote\n")
        batch = bulk.journal.get_batch(result.operation_id)
        self.assertEqual(
            [item.status.value for item in batch.items],
            ["succeeded", "succeeded"],
        )

    def test_bulk_fetch_all_eligible_fetches_dirty_worktree_and_skips_missing_upstream(self) -> None:
        from git_branch_manager.bulk import BulkItemDisposition, BulkSyncCoordinator

        _, remote_head = self.peer_commit()
        marker = self.repo / "uncommitted.txt"
        marker.write_text("keep this work\n", encoding="utf-8")
        original_head = git(self.repo, "rev-parse", "HEAD")

        beta = self.base / "Projects" / "Beta"
        make_repo(beta)
        self.registry.register(beta)

        bulk = BulkSyncCoordinator(
            self.registry, runner=self.runner, sync_coordinator=self.coordinator,
        )
        preview = bulk.preview()
        result = bulk.fetch_all_eligible(preview)

        self.assertEqual(result.attempted, 1)
        self.assertEqual(result.succeeded, 1)
        self.assertEqual(result.skipped, 1)
        self.assertEqual(
            {item.disposition for item in result.item_results},
            {BulkItemDisposition.SUCCEEDED, BulkItemDisposition.SKIPPED},
        )
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), original_head)
        self.assertEqual(marker.read_text(encoding="utf-8"), "keep this work\n")
        self.assertFalse((self.repo / "remote.txt").exists())
        self.assertEqual(git(self.repo, "rev-parse", "refs/remotes/origin/main"), remote_head)
        batch = bulk.journal.get_batch(result.operation_id)
        self.assertEqual(len(batch.items), 2)
        self.assertEqual(
            {item.status.value for item in batch.items},
            {"succeeded", "skipped"},
        )

    def test_refresh_fetches_upstream_without_changing_worktree(self) -> None:
        self.peer_commit()
        head = git(self.repo, "rev-parse", "HEAD")
        result = self.coordinator.refresh_upstream(self.repo)
        self.assertTrue(result.success, result.message)
        self.assertEqual(result.operation, SyncOperation.REFRESH_UPSTREAM)
        self.assertEqual((result.after.ahead, result.after.behind), (0, 1))
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertFalse((self.repo / "remote.txt").exists())

    def test_refresh_start_callback_runs_under_branch_lock(self) -> None:
        self.peer_commit()
        callbacks = []

        def started() -> None:
            callbacks.append(True)
            with self.assertRaises(SyncBusyError):
                with self.coordinator._lock(self.record, "main"):
                    self.fail("callback should run while branch lock is held")

        result = self.coordinator.refresh_upstream(
            self.repo,
            expected_branch="main",
            expected_upstream="origin/main",
            on_started=started,
        )
        self.assertTrue(result.success, result.message)
        self.assertEqual(callbacks, [True])

    def test_refresh_rejects_stale_branch_before_callback(self) -> None:
        callbacks = []
        result = self.coordinator.refresh_upstream(
            self.repo,
            expected_branch="not-main",
            expected_upstream="origin/main",
            on_started=lambda: callbacks.append(True),
        )
        self.assertFalse(result.success)
        self.assertIn("Previewed branch", result.message)
        self.assertEqual(callbacks, [])

    def test_fast_forward_executes_only_after_preview_and_refresh(self) -> None:
        self.peer_commit()
        refreshed = self.coordinator.refresh_upstream(self.repo)
        self.assertTrue(refreshed.success, refreshed.message)
        self.assertEqual(self.current_action(), SyncAction.FAST_FORWARD)
        approved = self.preview_item()
        self.assertEqual(approved.action, SyncAction.FAST_FORWARD)
        result = self.execute_previewed(approved)
        self.assertTrue(result.success, result.message)
        self.assertEqual(result.operation, SyncOperation.FAST_FORWARD)
        self.assertTrue((self.repo / "remote.txt").is_file())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main"))
        self.assertEqual(result.after.ahead, 0)
        self.assertEqual(result.after.behind, 0)

    def test_push_sends_only_reviewed_commit_and_refreshes_tracking_ref(self) -> None:
        head = self.local_commit()
        self.assertEqual(self.current_action(), SyncAction.PUSH)
        approved = self.preview_item()
        self.assertEqual(approved.action, SyncAction.PUSH)
        result = self.execute_previewed(approved)
        self.assertTrue(result.success, result.message)
        remote_head = git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main")
        self.assertEqual(remote_head, head)
        self.assertEqual(result.after.ahead, 0)
        self.assertEqual(result.after.behind, 0)

    def test_dirty_worktree_blocks_sync_and_preserves_untracked_file(self) -> None:
        self.peer_commit()
        marker = self.repo / "keep-untracked.txt"
        marker.write_text("preserve this", encoding="utf-8")
        head = git(self.repo, "rev-parse", "HEAD")
        approved = self.preview_item()
        result = self.execute_previewed(approved, action=SyncAction.FAST_FORWARD)
        self.assertFalse(result.success)
        self.assertIn("Uncommitted or untracked", result.message)
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve this")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    def test_refresh_is_safe_with_dirty_worktree(self) -> None:
        self.peer_commit()
        marker = self.repo / "keep-dirty.txt"
        marker.write_text("leave it untouched", encoding="utf-8")
        head = git(self.repo, "rev-parse", "HEAD")
        result = self.coordinator.refresh_upstream(self.repo)
        self.assertTrue(result.success, result.message)
        self.assertEqual(marker.read_text(encoding="utf-8"), "leave it untouched")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertEqual((result.after.ahead, result.after.behind), (0, 1))

    def test_sync_rejects_repository_registration_recreated_after_preview(self) -> None:
        self.local_commit()
        approved = self.preview_item()
        original_id = approved.repository_id
        original_head = approved.head
        self.assertTrue(self.registry.unregister(original_id))
        replacement = self.registry.register(self.repo).repository
        self.assertNotEqual(replacement.id, original_id)
        started = []

        result = self.execute_previewed(
            approved,
            on_started=lambda: started.append(True),
        )

        self.assertFalse(result.success)
        self.assertIn("repository registration changed since the preview", result.message)
        self.assertEqual(started, [])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), original_head)

    def test_refresh_rejects_repository_registration_recreated_after_preview(self) -> None:
        approved = self.preview_item()
        original_id = approved.repository_id
        cached_upstream = git(self.repo, "rev-parse", "refs/remotes/origin/main")
        self.assertTrue(self.registry.unregister(original_id))
        replacement = self.registry.register(self.repo).repository
        self.assertNotEqual(replacement.id, original_id)
        started = []

        result = self.coordinator.refresh_upstream(
            self.repo,
            expected_repository_id=original_id,
            expected_branch=approved.branch,
            expected_upstream=approved.upstream,
            on_started=lambda: started.append(True),
        )

        self.assertFalse(result.success)
        self.assertIn("repository registration changed since the preview", result.message)
        self.assertEqual(started, [])
        self.assertEqual(git(self.repo, "rev-parse", "refs/remotes/origin/main"), cached_upstream)

    def test_stale_push_preview_is_rejected_after_remote_advance(self) -> None:
        local_head = self.local_commit()
        approved = self.preview_item()
        self.assertEqual(approved.action, SyncAction.PUSH)
        _, peer_head = self.peer_commit()
        result = self.execute_previewed(approved)
        self.assertFalse(result.success)
        self.assertIn("upstream commit changed after the preview", result.message)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), local_head)
        self.assertEqual(git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main"), peer_head)

    def test_local_head_change_after_preview_is_rejected_before_fetch(self) -> None:
        first_head = self.local_commit("first-local.txt", "first\n")
        approved = self.preview_item()
        self.assertEqual(approved.head, first_head)
        remote_before = git(self.repo, "rev-parse", "refs/remotes/origin/main")
        second_head = self.local_commit("second-local.txt", "second\n")
        started = []

        result = self.execute_previewed(
            approved,
            on_started=lambda: started.append(True),
        )

        self.assertFalse(result.success)
        self.assertIn("local HEAD commit changed since the preview", result.message)
        self.assertEqual(started, [])
        self.assertEqual(git(self.repo, "rev-parse", "refs/remotes/origin/main"), remote_before)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), second_head)

    def test_upstream_rewind_is_rejected_even_if_push_action_remains(self) -> None:
        original_head = git(self.repo, "rev-parse", "HEAD")
        _peer, advertised_head = self.peer_commit("remote-step.txt", "remote step\n")
        git(self.repo, "fetch", "origin")
        git(self.repo, "merge", "--ff-only", "origin/main")
        local_head = self.local_commit("local-step.txt", "local step\n")
        approved = self.preview_item()
        self.assertEqual(approved.action, SyncAction.PUSH)
        self.assertEqual(approved.upstream_head, advertised_head)

        # Simulate the remote branch being rewound after preview. The local
        # branch still classifies as PUSH, but the approved remote commit changed.
        git(self.base, "--git-dir", str(self.remote), "update-ref", "refs/heads/main", original_head)
        result = self.execute_previewed(approved)

        self.assertFalse(result.success)
        self.assertIn("upstream commit changed after the preview", result.message)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), local_head)
        self.assertEqual(git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main"), original_head)

    def test_divergence_never_gets_merged_or_force_pushed(self) -> None:
        self.local_commit()
        approved = self.preview_item()
        self.peer_commit()
        result = self.execute_previewed(approved)
        self.assertFalse(result.success)
        self.assertIn("upstream commit changed after the preview", result.message)
        self.assertEqual(git(self.repo, "rev-list", "--left-right", "--count", "HEAD...origin/main").split(), ["1", "1"])

    def test_push_race_is_rejected_by_normal_non_force_push(self) -> None:
        local_head = self.local_commit()
        peer = self.base / "peer"
        git(self.base, "clone", str(self.remote), str(peer))
        git(peer, "config", "user.name", "Peer")
        git(peer, "config", "user.email", "peer@example.invalid")
        (peer / "raced.txt").write_text("raced\n", encoding="utf-8")
        git(peer, "add", "raced.txt")
        git(peer, "commit", "-m", "concurrent remote update")
        raced_head = git(peer, "rev-parse", "HEAD")

        class RacingRunner(GitRunner):
            injected = False

            def run(inner_self, args, *, cwd=None, check=True, timeout=None):
                if args and args[0] == "push" and not inner_self.injected:
                    git(peer, "push", "origin", "HEAD:refs/heads/main")
                    inner_self.injected = True
                return super(RacingRunner, inner_self).run(args, cwd=cwd, check=check, timeout=timeout)

        racing_runner = RacingRunner()
        coordinator = SyncCoordinator(
            self.registry, runner=racing_runner, lock_directory=self.base / "race-locks", lock_timeout=0.05
        )
        approved = self.preview_item()
        result = self.execute_previewed(approved, coordinator=coordinator)
        self.assertFalse(result.success)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), local_head)
        self.assertEqual(git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main"), raced_head)
        self.assertNotEqual(raced_head, local_head)

    def test_unregistered_repository_cannot_be_synchronized(self) -> None:
        other = self.base / "not-registered"
        make_repo(other)
        result = self.coordinator.refresh_upstream(other)
        self.assertFalse(result.success)
        self.assertIn("not registered", result.message)

    def test_branch_without_remote_upstream_requires_manual_review(self) -> None:
        git(self.repo, "checkout", "-b", "local-only")
        approved = self.preview_item()
        result = self.execute_previewed(approved, action=SyncAction.PUSH)
        self.assertFalse(result.success)
        self.assertIn("no configured upstream", result.message)

    def test_unavailable_remote_leaves_local_branch_unchanged(self) -> None:
        head = git(self.repo, "rev-parse", "HEAD")
        moved = self.base / "offline-remote.git"
        self.remote.rename(moved)
        result = self.coordinator.refresh_upstream(self.repo)
        self.assertFalse(result.success)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    def test_same_branch_lock_prevents_overlapping_thread_operation(self) -> None:
        with self.coordinator._lock(self.record, "main"):
            result = self.coordinator.refresh_upstream(self.repo)
        self.assertFalse(result.success)
        self.assertIn("already running", result.message)

    def test_file_lock_prevents_another_process_from_entering(self) -> None:
        lock_path = self.base / "cross-process.lock"
        context = multiprocessing.get_context("spawn")
        ready = context.Event()
        release = context.Event()
        process = context.Process(target=_hold_file_lock, args=(str(lock_path), ready, release))
        process.start()
        try:
            self.assertTrue(ready.wait(5.0), "child process did not acquire its lock")
            with self.assertRaises(SyncBusyError):
                with _BranchLock(lock_path, timeout=0.1):
                    self.fail("second process unexpectedly acquired an existing lock")
        finally:
            release.set()
            process.join(5.0)
            if process.is_alive():
                process.terminate()
                process.join(2.0)
        self.assertEqual(process.exitcode, 0)

    def test_plain_string_action_is_rejected_before_git_mutation(self) -> None:
        head = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaises(ValueError):
            self.coordinator.execute(self.repo, "push")  # type: ignore[arg-type]
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    def test_invalid_expected_action_is_rejected_before_git_mutation(self) -> None:
        head = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaises(ValueError):
            self.coordinator.execute(self.repo, SyncAction.IN_SYNC)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)


    def test_previewed_branch_identity_mismatch_is_rejected(self) -> None:
        initial_remote_head = git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main")
        self.local_commit()
        local_head = git(self.repo, "rev-parse", "HEAD")
        approved = self.preview_item()
        result = self.execute_previewed(
            approved, action=SyncAction.PUSH, expected_branch="not-main",
        )
        self.assertFalse(result.success)
        self.assertIn("Previewed branch", result.message)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), local_head)
        self.assertEqual(
            git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main"),
            initial_remote_head,
        )

    def test_previewed_upstream_identity_mismatch_is_rejected(self) -> None:
        self.local_commit()
        local_head = git(self.repo, "rev-parse", "HEAD")
        approved = self.preview_item()
        result = self.execute_previewed(
            approved, action=SyncAction.PUSH, expected_upstream="origin/not-main",
        )
        self.assertFalse(result.success)
        self.assertIn("Previewed upstream", result.message)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), local_head)

if __name__ == "__main__":
    unittest.main()
