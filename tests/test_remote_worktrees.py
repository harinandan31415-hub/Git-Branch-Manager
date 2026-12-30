from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from git_branch_manager import (
    GitRunner,
    RemoteWorktreeCoordinator,
    RemoteWorktreeCreationError,
    WorktreeManager,
)
from tests.helpers import git, make_repository


class RemoteWorktreeCoordinatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.repository = self.base / "source repo"
        self.initial = make_repository(self.repository)
        self.bare = self.base / "origin.git"
        git(self.base, "init", "--bare", str(self.bare))
        git(self.repository, "remote", "add", "origin", str(self.bare))
        git(self.repository, "push", "-u", "origin", "main")
        self.remote_commit = git(self.repository, "rev-parse", "HEAD")
        self.parent = self.base / "worktrees"
        self.parent.mkdir()
        self.runner = GitRunner(timeout=10)
        self.worktrees = WorktreeManager(self.repository, runner=self.runner)
        self.coordinator = RemoteWorktreeCoordinator(self.worktrees)

        git(self.repository, "branch", "remote/feature", self.initial)
        git(self.repository, "push", "origin", "remote/feature")
        git(self.repository, "fetch", "origin")
        self.expected = git(self.repository, "rev-parse", "refs/remotes/origin/remote/feature")

    def preview(self, *, local_branch: str = "local/feature", destination: Path | None = None):
        return self.coordinator.preview(
            "origin", "remote/feature", local_branch,
            destination or self.parent / "feature checkout",
        )

    def test_preview_is_immutable_and_does_not_change_repository_state(self) -> None:
        before_head = git(self.repository, "rev-parse", "HEAD")
        before_refs = git(self.repository, "for-each-ref", "--format=%(refname)%00%(objectname)")
        before_status = git(self.repository, "status", "--porcelain=v1", "--untracked-files=all")
        plan = self.preview()
        self.assertEqual(plan.expected_commit, self.expected)
        self.assertEqual(plan.remote_tracking_ref, "refs/remotes/origin/remote/feature")
        self.assertEqual(plan.repository, self.repository.resolve())
                # The coordinator resolves the existing parent before storing the
        # destination, which also normalizes Windows 8.3 path aliases.
        self.assertEqual(plan.destination, self.parent.resolve() / "feature checkout")
        self.assertEqual(before_head, git(self.repository, "rev-parse", "HEAD"))
        self.assertEqual(before_refs, git(self.repository, "for-each-ref", "--format=%(refname)%00%(objectname)"))
        self.assertEqual(before_status, git(self.repository, "status", "--porcelain=v1", "--untracked-files=all"))
        self.assertFalse(plan.destination.exists())

    def test_execute_creates_exact_commit_worktree_and_upstream(self) -> None:
        dirty_file = self.repository / "uncommitted-source.txt"
        dirty_file.write_text("keep this source work\n", encoding="utf-8")
        plan = self.preview()
        result = self.coordinator.execute(plan)
        self.assertEqual(dirty_file.read_text(encoding="utf-8"), "keep this source work\n")
        self.assertEqual(result.worktree.branch, "local/feature")
        self.assertEqual(result.worktree.head, self.expected)
        self.assertEqual(result.worktree.path.resolve(), plan.destination)
        self.assertEqual(result.upstream_ref, "refs/remotes/origin/remote/feature")
        self.assertEqual(
            git(self.repository, "for-each-ref", "--format=%(upstream)", "refs/heads/local/feature"),
            "refs/remotes/origin/remote/feature",
        )
        self.assertEqual(git(plan.destination, "rev-parse", "HEAD"), self.expected)

    def test_rejects_unknown_remote(self) -> None:
        with self.assertRaises(RemoteWorktreeCreationError):
            self.coordinator.preview("unknown", "remote/feature", "local/feature", self.parent / "x")

    def test_rejects_missing_cached_remote_branch(self) -> None:
        with self.assertRaises(RemoteWorktreeCreationError):
            self.coordinator.preview("origin", "not-cached", "local/feature", self.parent / "x")

    def test_rejects_invalid_remote_or_local_branch_name(self) -> None:
        with self.assertRaises(RemoteWorktreeCreationError):
            self.coordinator.preview("origin", "bad..remote", "local/feature", self.parent / "x")
        with self.assertRaises(RemoteWorktreeCreationError):
            self.coordinator.preview("origin", "remote/feature", "bad..local", self.parent / "y")

    def test_rejects_existing_local_branch_without_overwriting_it(self) -> None:
        git(self.repository, "branch", "local/feature", self.initial)
        with self.assertRaises(RemoteWorktreeCreationError):
            self.preview()
        self.assertEqual(git(self.repository, "rev-parse", "refs/heads/local/feature"), self.initial)
        self.assertFalse((self.parent / "feature checkout").exists())

    def test_rejects_destination_that_already_exists_and_preserves_contents(self) -> None:
        destination = self.parent / "occupied"
        destination.mkdir()
        marker = destination / "keep.txt"
        marker.write_text("preserve", encoding="utf-8")
        with self.assertRaises(RemoteWorktreeCreationError):
            self.preview(destination=destination)
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve")

    def test_rejects_destination_nested_inside_an_existing_worktree(self) -> None:
        with self.assertRaises(RemoteWorktreeCreationError):
            self.preview(destination=self.repository / "nested")
        self.assertFalse((self.repository / "nested").exists())

    def test_stale_cached_ref_invalidates_preview_before_mutation(self) -> None:
        plan = self.preview()
        (self.repository / "README.md").write_text("advance\n", encoding="utf-8")
        git(self.repository, "commit", "-am", "advance")
        newer = git(self.repository, "rev-parse", "HEAD")
        git(self.repository, "update-ref", "refs/remotes/origin/remote/feature", newer)
        with self.assertRaises(RemoteWorktreeCreationError):
            self.coordinator.execute(plan)
        self.assertFalse(plan.destination.exists())
        exists = self.runner.run(
            ["show-ref", "--verify", "--quiet", "refs/heads/local/feature"],
            cwd=self.repository, check=False,
        )
        self.assertEqual(exists.returncode, 1)

    def test_destination_created_after_preview_is_preserved_and_rejected(self) -> None:
        plan = self.preview()
        plan.destination.mkdir()
        marker = plan.destination / "keep.txt"
        marker.write_text("do not overwrite", encoding="utf-8")
        with self.assertRaises(RemoteWorktreeCreationError):
            self.coordinator.execute(plan)
        self.assertEqual(marker.read_text(encoding="utf-8"), "do not overwrite")
        exists = self.runner.run(
            ["show-ref", "--verify", "--quiet", "refs/heads/local/feature"],
            cwd=self.repository, check=False,
        )
        self.assertEqual(exists.returncode, 1)

    def test_upstream_setup_failure_preserves_created_branch_and_worktree(self) -> None:
        plan = self.preview()
        original = self.runner.run

        def fail_upstream(args, **kwargs):
            if args and args[0] == "branch" and any(str(arg).startswith("--set-upstream-to=") for arg in args):
                from git_branch_manager import GitCommandError, GitResult
                result = GitResult(tuple(args), Path(kwargs["cwd"]), 1, "", "simulated upstream failure")
                raise GitCommandError(result)
            return original(args, **kwargs)

        with patch.object(self.runner, "run", side_effect=fail_upstream):
            with self.assertRaises(RemoteWorktreeCreationError) as caught:
                self.coordinator.execute(plan)
        self.assertTrue(caught.exception.branch_exists)
        self.assertIsNotNone(caught.exception.worktree)
        self.assertEqual(caught.exception.worktree.branch, "local/feature")
        self.assertTrue(plan.destination.is_dir())
        self.assertEqual(git(plan.destination, "rev-parse", "HEAD"), self.expected)

    def test_execution_never_fetches_or_prunes(self) -> None:
        plan = self.preview()
        with patch.object(self.runner, "run", wraps=self.runner.run) as run:
            self.coordinator.execute(plan)
        calls = [call.args[0] for call in run.call_args_list]
        self.assertFalse(any(args and args[0] in {"fetch", "remote-prune"} for args in calls))


if __name__ == "__main__":
    unittest.main()
