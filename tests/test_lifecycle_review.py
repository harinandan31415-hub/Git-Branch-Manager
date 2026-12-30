from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from git_branch_manager.lifecycle_review import (
    WorktreeLifecycleReviewer,
    WorktreeLifecycleReviewError,
    WorktreeReviewKind,
)
from git_branch_manager.worktrees import WorktreeManager


def git(cwd: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if completed.returncode:
        raise AssertionError(f"git {args!r} failed: {completed.stderr}")
    return completed.stdout.strip()


class LifecycleReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.repository = self.base / "repository"
        self.repository.mkdir()
        git(self.repository, "init", "-b", "main")
        git(self.repository, "config", "user.name", "Lifecycle Test")
        git(self.repository, "config", "user.email", "lifecycle@example.invalid")
        (self.repository / "tracked.txt").write_text("stable content\n", encoding="utf-8")
        git(self.repository, "add", "tracked.txt")
        git(self.repository, "commit", "-m", "initial")
        self.manager = WorktreeManager(self.repository)
        self.reviewer = WorktreeLifecycleReviewer(self.manager)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_normal_worktree_and_unattached_branch_are_distinct(self) -> None:
        git(self.repository, "branch", "feature/unattached")
        inventory = self.manager.inventory_branches()
        result = self.reviewer.review()

        self.assertEqual(result.worktree_warnings, ())
        self.assertEqual(len(result.attachable_branches), 1)
        candidate = result.attachable_branches[0]
        self.assertEqual(candidate.branch.name, "feature/unattached")
        self.assertEqual(candidate.branch.ref, "refs/heads/feature/unattached")
        self.assertEqual(candidate.branch.commit, git(self.repository, "rev-parse", "feature/unattached"))
        self.assertIsNone(candidate.branch.upstream)
        self.assertEqual(candidate.branch.worktree_paths, ())
        local_by_name = {item.name: item for item in inventory.local_branches}
        self.assertEqual(local_by_name["main"].ref, "refs/heads/main")

    def test_missing_prunable_worktree_keeps_branch_association(self) -> None:
        git(self.repository, "branch", "feature/stale")
        stale_path = self.base / "stale checkout"
        self.manager.add_existing_branch("feature/stale", stale_path)
        shutil.rmtree(stale_path)

        inventory = self.manager.inventory_branches()
        stale_info = next(item for item in inventory.worktrees if item.branch == "feature/stale")
        self.assertIsNotNone(stale_info.prunable_reason)
        result = self.reviewer.review()

        record = next(item for item in result.worktree_warnings if item.worktree.branch == "feature/stale")
        kinds = {finding.kind for finding in record.findings}
        self.assertIn(WorktreeReviewKind.PRUNABLE, kinds)
        self.assertIn(WorktreeReviewKind.MISSING_PATH, kinds)
        prunable = next(finding for finding in record.findings if finding.kind is WorktreeReviewKind.PRUNABLE)
        self.assertEqual(prunable.reason, stale_info.prunable_reason)
        # Git may report the long path spelling while tempfile returned an 8.3 alias.
        self.assertEqual(record.worktree.path, stale_path.parent.resolve() / stale_path.name)
        self.assertEqual(record.worktree.head, stale_info.head)
        self.assertNotIn("feature/stale", {item.branch.name for item in result.attachable_branches})

    def test_detached_and_locked_worktrees_preserve_exact_metadata(self) -> None:
        git(self.repository, "branch", "feature/locked")
        locked_path = self.base / "locked checkout"
        self.manager.add_existing_branch("feature/locked", locked_path)
        git(self.repository, "worktree", "lock", "--reason", "hold for review", str(locked_path))

        detached_path = self.base / "detached checkout"
        git(self.repository, "worktree", "add", "--detach", str(detached_path), "HEAD")

        result = self.reviewer.review()
        # Compare filesystem identity: Windows can expose both long and 8.3 path spellings.
        locked = next(item for item in result.worktree_warnings if item.worktree.path.samefile(locked_path))
        detached = next(item for item in result.worktree_warnings if item.worktree.path.samefile(detached_path))

        self.assertIn(WorktreeReviewKind.LOCKED, {finding.kind for finding in locked.findings})
        locked_finding = next(f for f in locked.findings if f.kind is WorktreeReviewKind.LOCKED)
        self.assertEqual(locked_finding.reason, "hold for review")
        self.assertIn(WorktreeReviewKind.DETACHED, {finding.kind for finding in detached.findings})
        self.assertEqual(detached.worktree.head, git(self.repository, "rev-parse", "HEAD"))
        self.assertIsNone(detached.worktree.branch)
        self.assertNotIn(detached_path, {
            path for candidate in result.attachable_branches for path in candidate.branch.worktree_paths
        })

    def test_existing_non_directory_path_is_not_mislabeled_missing(self) -> None:
        git(self.repository, "branch", "feature/replaced")
        replaced_path = self.base / "replaced checkout"
        self.manager.add_existing_branch("feature/replaced", replaced_path)
        shutil.rmtree(replaced_path)
        replaced_path.write_text("not a directory", encoding="utf-8")

        result = self.reviewer.review()
        record = next(item for item in result.worktree_warnings if item.worktree.branch == "feature/replaced")
        kinds = {finding.kind for finding in record.findings}
        self.assertIn(WorktreeReviewKind.PRUNABLE, kinds)
        self.assertIn(WorktreeReviewKind.PATH_NOT_DIRECTORY, kinds)
        self.assertNotIn(WorktreeReviewKind.MISSING_PATH, kinds)

    def test_permission_failure_is_an_explicit_error_not_missing(self) -> None:
        target = self.repository
        original_stat = Path.stat
        inventory = self.manager.inventory_branches()
        self.manager.inventory_branches = lambda: inventory

        # Resolve filesystem identity before patching Path.stat; samefile calls stat itself.
        target_path_keys = {
            os.path.normcase(os.path.abspath(os.fspath(worktree.path)))
            for worktree in inventory.worktrees
            if worktree.path.samefile(target)
        }
        self.assertTrue(target_path_keys)

        def guarded_stat(path: Path, *args, **kwargs):
            path_key = os.path.normcase(os.path.abspath(os.fspath(path)))
            if path_key in target_path_keys:
                raise PermissionError("access denied by test")
            return original_stat(path, *args, **kwargs)
        with patch.object(Path, "stat", guarded_stat):
            with self.assertRaises(WorktreeLifecycleReviewError) as raised:
                self.reviewer.review()
        self.assertTrue(raised.exception.path.samefile(target))
        self.assertIn("access denied", raised.exception.detail)

    def test_review_uses_one_inventory_and_does_not_mutate_git_or_files(self) -> None:
        git(self.repository, "branch", "feature/unattached")
        tracked = self.repository / "tracked.txt"
        before = {
            "refs": git(self.repository, "show-ref"),
            "head": git(self.repository, "rev-parse", "HEAD"),
            "index": git(self.repository, "ls-files", "--stage"),
            "status": git(self.repository, "status", "--porcelain=v1", "--untracked-files=all"),
            "worktrees": git(self.repository, "worktree", "list", "--porcelain"),
            "file": tracked.read_bytes(),
        }
        calls = []
        original_run = self.manager.runner.run

        def recording_run(args, **kwargs):
            calls.append(tuple(args))
            return original_run(args, **kwargs)

        original_inventory = self.manager.inventory_branches
        inventory_calls = []

        def recording_inventory():
            inventory_calls.append(True)
            return original_inventory()

        self.manager.runner.run = recording_run
        self.manager.inventory_branches = recording_inventory
        result = self.reviewer.review()
        after = {
            "refs": git(self.repository, "show-ref"),
            "head": git(self.repository, "rev-parse", "HEAD"),
            "index": git(self.repository, "ls-files", "--stage"),
            "status": git(self.repository, "status", "--porcelain=v1", "--untracked-files=all"),
            "worktrees": git(self.repository, "worktree", "list", "--porcelain"),
            "file": tracked.read_bytes(),
        }

        self.assertEqual(inventory_calls, [True])
        self.assertEqual(calls[:3], [
            ("for-each-ref", "--format=%(refname)%00%(objectname)%00%(upstream)%00%(symref)", "refs/heads", "refs/remotes"),
            ("remote",),
            ("worktree", "list", "--porcelain"),
        ])
        self.assertIn(("config", "--get", "branch.main.remote"), calls)
        self.assertIn(("config", "--get", "branch.main.merge"), calls)
        self.assertFalse(any(args and args[0] in {"fetch", "ls-remote", "push", "pull", "prune"}
                             for args in calls))
        self.assertEqual(before, after)
        self.assertTrue(result.attachable_branches)


if __name__ == "__main__":
    unittest.main()
