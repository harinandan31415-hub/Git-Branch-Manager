from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from git_branch_manager import RegistryError, RepositoryRegistry, WorktreeManager
from tests.helpers import git, make_repository


class RepositoryRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.database = self.base / "state" / "registry.sqlite3"
        self.registry = RepositoryRegistry(self.database)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_registers_existing_repository_and_persists_it(self) -> None:
        repository = self.base / "Projects" / "Alpha"
        start = make_repository(repository)
        result = self.registry.register(repository)
        self.assertTrue(result.created)
        self.assertEqual(result.repository.path, repository.resolve())
        self.assertTrue(result.repository.common_git_dir.is_dir())
        reopened = RepositoryRegistry(self.database)
        self.assertEqual(reopened.get(result.repository.id), result.repository)
        self.assertEqual(git(repository, "rev-parse", "HEAD"), start)

    def test_registration_rejects_non_repository_directory(self) -> None:
        folder = self.base / "not a repository"
        folder.mkdir()
        with self.assertRaises(RegistryError):
            self.registry.register(folder)
        self.assertEqual(self.registry.list(), [])

    def test_registration_rejects_missing_path(self) -> None:
        with self.assertRaises(RegistryError):
            self.registry.register(self.base / "missing")

    def test_linked_worktrees_deduplicate_by_common_git_directory(self) -> None:
        main = self.base / "Projects" / "Alpha" / "main"
        make_repository(main)
        git(main, "branch", "feature")
        linked = main.parent / "feature"
        WorktreeManager(main).add_existing_branch("feature", linked)

        first = self.registry.register(main, name="Alpha")
        duplicate = self.registry.register(linked, name="A different label")
        self.assertTrue(first.created)
        self.assertFalse(duplicate.created)
        self.assertEqual(first.repository.id, duplicate.repository.id)
        self.assertEqual(duplicate.repository.name, "Alpha")
        self.assertEqual(len(self.registry.list()), 1)

    def test_registering_a_nested_path_uses_repository_root(self) -> None:
        repository = self.base / "Project"
        make_repository(repository)
        nested = repository / "docs"
        nested.mkdir()
        result = self.registry.register(nested)
        self.assertEqual(result.repository.path, repository.resolve())

    def test_unregister_removes_only_metadata(self) -> None:
        repository = self.base / "Project"
        make_repository(repository)
        result = self.registry.register(repository)
        self.assertTrue(self.registry.unregister(result.repository.id))
        self.assertFalse(self.registry.unregister(result.repository.id))
        self.assertTrue((repository / ".git").is_dir())
        self.assertTrue((repository / "README.md").is_file())
        self.assertEqual(self.registry.list(), [])

    def test_rejects_invalid_display_names(self) -> None:
        repository = self.base / "Project"
        make_repository(repository)
        for name in ("", "  ", "x" * 129, "invalid\nname"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    self.registry.register(repository, name=name)

    def test_discovery_finds_multiple_projects(self) -> None:
        root = self.base / "Projects"
        alpha = root / "Alpha"
        beta = root / "Nested" / "Beta"
        make_repository(alpha)
        make_repository(beta)
        result = self.registry.discover(root)
        self.assertEqual({repo.name for repo in result.repositories}, {"Alpha", "Beta"})
        self.assertEqual(len(result.repositories), 2)
        self.assertEqual(result.issues, ())
        self.assertFalse(result.incomplete)

    def test_discovery_collapses_multiple_linked_worktrees(self) -> None:
        root = self.base / "Projects"
        main = root / "Alpha" / "main"
        make_repository(main)
        git(main, "branch", "feature")
        linked = main.parent / "feature"
        WorktreeManager(main).add_existing_branch("feature", linked)

        result = self.registry.discover(root)
        self.assertEqual(len(result.repositories), 1)
        self.assertEqual(len(result.repositories[0].worktree_paths), 2)
        self.assertEqual(
            set(result.repositories[0].worktree_paths),
            {main.resolve(), linked.resolve()},
        )
        self.assertEqual(result.repositories[0].common_git_dir, self.registry.register(main).repository.common_git_dir)

    def test_discovery_does_not_follow_directory_symlinks(self) -> None:
        root = self.base / "Projects"
        root.mkdir()
        external = self.base / "ExternalRepo"
        make_repository(external)
        link = root / "external-link"
        try:
            os.symlink(external, link, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Directory symlinks are unavailable: {exc}")
        result = self.registry.discover(root)
        self.assertEqual(result.repositories, ())

    def test_discovery_honors_explicit_empty_ignored_directory_set(self) -> None:
        root = self.base / "Projects"
        repository = root / "node_modules" / "Alpha"
        make_repository(repository)
        result = self.registry.discover(root, ignored_directories=set())
        self.assertEqual([repo.name for repo in result.repositories], ["Alpha"])

    def test_discovery_depth_limit_is_respected(self) -> None:
        root = self.base / "Projects"
        repository = root / "Nested" / "Alpha"
        make_repository(repository)
        result = self.registry.discover(root, max_depth=1)
        self.assertEqual(result.repositories, ())
        self.assertFalse(result.incomplete)

    def test_discovery_directory_limit_is_reported(self) -> None:
        root = self.base / "Projects"
        root.mkdir(parents=True)
        for name in ("A", "B", "C"):
            (root / name).mkdir()
        result = self.registry.discover(root, max_directories=2)
        self.assertTrue(result.incomplete)
        self.assertTrue(result.issues)

    def test_discovery_rejects_invalid_root(self) -> None:
        with self.assertRaises(RegistryError):
            self.registry.discover(self.base / "missing")


if __name__ == "__main__":
    unittest.main()
