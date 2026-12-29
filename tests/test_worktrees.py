from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from git_branch_manager import GitRunner, WorktreeManager, WorktreeSafetyError
from tests.helpers import git, make_repository


class WorktreeManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.repository = self.base / "source repo"
        self.start_commit = make_repository(self.repository)
        git(self.repository, "branch", "feature/one")
        self.manager = WorktreeManager(self.repository)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_lists_primary_worktree_and_branch(self) -> None:
        worktrees = self.manager.list()
        self.assertEqual(len(worktrees), 1)
        self.assertEqual(worktrees[0].branch, "main")
        self.assertEqual(worktrees[0].head, self.start_commit)
        self.assertEqual(worktrees[0].path.resolve(), self.repository.resolve())

    def test_adds_existing_branch_to_path_with_spaces(self) -> None:
        destination = self.base / "feature checkout"
        result = self.manager.add_existing_branch("feature/one", destination)
        self.assertFalse(result.created_branch)
        self.assertEqual(result.worktree.branch, "feature/one")
        self.assertTrue((destination / "README.md").is_file())
        self.assertEqual(len(self.manager.list()), 2)

    def test_refuses_existing_destination_directory_without_changing_it(self) -> None:
        destination = self.base / "already here"
        destination.mkdir()
        marker = destination / "keep.txt"
        marker.write_text("preserve", encoding="utf-8")
        with self.assertRaises(WorktreeSafetyError):
            self.manager.add_existing_branch("feature/one", destination)
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve")

    def test_refuses_existing_destination_file(self) -> None:
        destination = self.base / "existing-file"
        destination.write_text("keep", encoding="utf-8")
        with self.assertRaises(WorktreeSafetyError):
            self.manager.add_existing_branch("feature/one", destination)
        self.assertEqual(destination.read_text(encoding="utf-8"), "keep")

    def test_addition_preserves_uncommitted_source_work(self) -> None:
        dirty_file = self.repository / "uncommitted.txt"
        dirty_file.write_text("keep this local change\n", encoding="utf-8")
        destination = self.base / "feature checkout"
        self.manager.add_existing_branch("feature/one", destination)
        self.assertEqual(dirty_file.read_text(encoding="utf-8"), "keep this local change\n")

    def test_refuses_missing_local_branch(self) -> None:
        destination = self.base / "missing branch"
        with self.assertRaises(WorktreeSafetyError):
            self.manager.add_existing_branch("not-here", destination)
        self.assertFalse(destination.exists())

    def test_refuses_branch_already_checked_out(self) -> None:
        destination = self.base / "feature checkout"
        self.manager.add_existing_branch("feature/one", destination)
        another = self.base / "feature checkout duplicate"
        with self.assertRaises(WorktreeSafetyError):
            self.manager.add_existing_branch("feature/one", another)
        self.assertFalse(another.exists())

    def test_refuses_fully_qualified_branch_ref(self) -> None:
        with self.assertRaises(WorktreeSafetyError):
            self.manager.add_existing_branch("refs/heads/feature/one", self.base / "bad ref")

    def test_refuses_invalid_branch_name(self) -> None:
        with self.assertRaises(WorktreeSafetyError):
            self.manager.add_existing_branch("bad..branch", self.base / "bad")

    def test_refuses_destination_inside_source_worktree(self) -> None:
        with self.assertRaises(WorktreeSafetyError):
            self.manager.add_existing_branch("feature/one", self.repository / "nested")

    def test_refuses_destination_when_parent_missing(self) -> None:
        with self.assertRaises(WorktreeSafetyError):
            self.manager.add_existing_branch("feature/one", self.base / "missing" / "child")

    def test_creates_new_branch_from_verified_commit(self) -> None:
        destination = self.base / "new branch checkout"
        result = self.manager.create_branch("feature/new", destination, self.start_commit)
        self.assertTrue(result.created_branch)
        self.assertEqual(result.worktree.branch, "feature/new")
        self.assertEqual(result.worktree.head, self.start_commit)

    def test_refuses_invalid_start_point_without_creating_path(self) -> None:
        destination = self.base / "invalid start"
        with self.assertRaises(WorktreeSafetyError):
            self.manager.create_branch("feature/new", destination, "missing-revision")
        self.assertFalse(destination.exists())

    def test_refuses_invalid_new_branch_name(self) -> None:
        with self.assertRaises(WorktreeSafetyError):
            self.manager.create_branch("bad..branch", self.base / "invalid", self.start_commit)

    def test_refuses_to_recreate_existing_local_branch(self) -> None:
        with self.assertRaises(WorktreeSafetyError):
            self.manager.create_branch("feature/one", self.base / "duplicate", self.start_commit)
        self.assertFalse((self.base / "duplicate").exists())

    def test_refuses_destination_nested_in_another_registered_worktree(self) -> None:
        linked = self.base / "linked worktree"
        self.manager.add_existing_branch("feature/one", linked)
        with self.assertRaises(WorktreeSafetyError):
            self.manager.create_branch("feature/two", linked / "nested", self.start_commit)
        self.assertFalse((linked / "nested").exists())

    def test_manager_can_start_from_a_linked_worktree(self) -> None:
        linked = self.base / "linked"
        self.manager.add_existing_branch("feature/one", linked)
        linked_manager = WorktreeManager(linked)
        self.assertEqual(len(linked_manager.list()), 2)

    def test_can_add_another_worktree_from_a_linked_worktree(self) -> None:
        linked = self.base / "linked"
        self.manager.add_existing_branch("feature/one", linked)
        linked_manager = WorktreeManager(linked)
        destination = self.base / "second linked"
        result = linked_manager.create_branch("feature/two", destination, self.start_commit)
        self.assertEqual(result.worktree.branch, "feature/two")
        self.assertEqual(len(self.manager.list()), 3)


if __name__ == "__main__":
    unittest.main()
