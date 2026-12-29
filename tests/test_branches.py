from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from git_branch_manager import WorktreeManager
from tests.helpers import git, make_repository


class BranchInventoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.repository = self.base / "source repo"
        self.start_commit = make_repository(self.repository)
        self.manager = WorktreeManager(self.repository)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_lists_checked_out_and_unattached_local_branches(self) -> None:
        git(self.repository, "branch", "feature/checked-out")
        git(self.repository, "branch", "feature/unattached")
        destination = self.base / "feature checkout"
        self.manager.add_existing_branch("feature/checked-out", destination)

        inventory = self.manager.inventory_branches()
        local = {item.name: item for item in inventory.local_branches}

        self.assertEqual(set(local), {"main", "feature/checked-out", "feature/unattached"})
        self.assertEqual(local["main"].worktree_paths, (self.repository.resolve(),))
        self.assertEqual(local["feature/checked-out"].worktree_paths, (destination.resolve(),))
        self.assertTrue(local["feature/checked-out"].checked_out)
        self.assertFalse(local["feature/unattached"].checked_out)
        self.assertEqual(local["feature/unattached"].commit, self.start_commit)

    def test_lists_cached_remote_branches_and_separates_symbolic_remote_head(self) -> None:
        git(self.repository, "remote", "add", "origin", str(self.base / "origin.git"))
        git(self.repository, "remote", "add", "upstream", str(self.base / "upstream.git"))
        git(self.repository, "update-ref", "refs/remotes/origin/main", self.start_commit)
        git(self.repository, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        git(self.repository, "update-ref", "refs/remotes/upstream/topic/branch", self.start_commit)
        git(self.repository, "branch", "--set-upstream-to=origin/main", "main")

        inventory = self.manager.inventory_branches()

        remote = {(item.remote, item.name): item for item in inventory.remote_branches}
        self.assertEqual(set(remote), {("origin", "main"), ("upstream", "topic/branch")})
        self.assertEqual(remote[("upstream", "topic/branch")].ref,
                         "refs/remotes/upstream/topic/branch")
        self.assertEqual(len(inventory.symbolic_remote_heads), 1)
        symbolic = inventory.symbolic_remote_heads[0]
        self.assertEqual(symbolic.remote, "origin")
        self.assertEqual(symbolic.ref, "refs/remotes/origin/HEAD")
        self.assertEqual(symbolic.target, "refs/remotes/origin/main")
        local_main = next(item for item in inventory.local_branches if item.name == "main")
        self.assertEqual(local_main.upstream, "refs/remotes/origin/main")

    def test_inventory_is_offline_and_does_not_mutate_refs(self) -> None:
        git(self.repository, "remote", "add", "offline", str(self.base / "missing remote.git"))
        git(self.repository, "update-ref", "refs/remotes/offline/feature/one", self.start_commit)
        before = git(self.repository, "show-ref")
        inventory = self.manager.inventory_branches()
        after = git(self.repository, "show-ref")

        self.assertEqual(before, after)
        self.assertEqual([(item.remote, item.name) for item in inventory.remote_branches],
                         [("offline", "feature/one")])

    def test_detached_and_locked_worktrees_remain_visible(self) -> None:
        destination = self.base / "detached checkout"
        git(self.repository, "worktree", "add", "--detach", str(destination), self.start_commit)
        git(self.repository, "worktree", "lock", "--reason", "manual review", str(destination))

        inventory = self.manager.inventory_branches()
        detached = next(item for item in inventory.worktrees if item.path.resolve() == destination.resolve())

        self.assertTrue(detached.detached)
        self.assertEqual(detached.locked_reason, "manual review")
        self.assertNotIn(destination.resolve(), {
            path for branch in inventory.local_branches for path in branch.worktree_paths
        })


if __name__ == "__main__":
    unittest.main()
