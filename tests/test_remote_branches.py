from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

from git_branch_manager import (
    GitCommandError,
    GitResult,
    GitRunner,
    RemoteBranchClassification,
    RemoteBranchInspectionError,
    RemoteBranchInspector,
    WorktreeManager,
)
from tests.helpers import git, make_repository


def snapshot(repository: Path) -> tuple:
    head = git(repository, "rev-parse", "HEAD")
    refs = git(repository, "for-each-ref", "--format=%(refname)%00%(objectname)")
    status = git(repository, "status", "--porcelain=v1", "--untracked-files=all")
    index_path = Path(git(repository, "rev-parse", "--git-path", "index"))
    if not index_path.is_absolute():
        index_path = repository / index_path
    index = index_path.read_bytes() if index_path.exists() else b""
    files = tuple(sorted(
        (path.relative_to(repository).as_posix(), path.read_bytes())
        for path in repository.rglob("*")
        if path.is_file() and ".git" not in path.parts
    ))
    return head, refs, status, index, files


class RemoteBranchInspectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.repository = self.base / "source repo"
        self.initial = make_repository(self.repository)
        self.runner = GitRunner(timeout=10)
        self.worktrees = WorktreeManager(self.repository, runner=self.runner)
        self.inspector = RemoteBranchInspector(self.worktrees)

    def add_remote(self, name: str, *, with_branch: bool = False) -> Path:
        bare = self.base / f"{name}.git"
        git(self.base, "init", "--bare", str(bare))
        git(self.repository, "remote", "add", name, str(bare))
        if with_branch:
            git(self.repository, "push", name, "main")
        return bare

    def test_classifies_all_states_and_emits_only_unique_rename_hint(self) -> None:
        self.add_remote("origin")
        (self.repository / "README.md").write_text("updated\n", encoding="utf-8")
        git(self.repository, "commit", "-am", "updated")
        updated = git(self.repository, "rev-parse", "HEAD")
        (self.repository / "README.md").write_text("third\n", encoding="utf-8")
        git(self.repository, "commit", "-am", "third")
        third = git(self.repository, "rev-parse", "HEAD")

        git(self.repository, "push", "origin", f"{self.initial}:refs/heads/stable")
        git(self.repository, "push", "origin", f"{updated}:refs/heads/changed")
        git(self.repository, "push", "origin", f"{updated}:refs/heads/feature/new")
        git(self.repository, "push", "origin", f"{self.initial}:refs/heads/new-name")
        git(self.repository, "update-ref", "refs/remotes/origin/stable", self.initial)
        git(self.repository, "update-ref", "refs/remotes/origin/changed", self.initial)
        git(self.repository, "update-ref", "refs/remotes/origin/old-name", self.initial)
        git(self.repository, "update-ref", "refs/remotes/origin/gone", third)
        git(self.repository, "update-ref", "-d", "refs/remotes/origin/feature/new")
        git(self.repository, "update-ref", "-d", "refs/remotes/origin/new-name")

        result = self.inspector.inspect("origin")
        states = {item.branch: item.classification for item in result.changes}
        self.assertEqual(states["stable"], RemoteBranchClassification.UNCHANGED)
        self.assertEqual(states["changed"], RemoteBranchClassification.UPDATED_REMOTE_BRANCH)
        self.assertEqual(states["feature/new"], RemoteBranchClassification.NEW_REMOTE_BRANCH)
        self.assertEqual(states["new-name"], RemoteBranchClassification.NEW_REMOTE_BRANCH)
        self.assertEqual(states["old-name"], RemoteBranchClassification.NO_LONGER_ADVERTISED)
        self.assertEqual(states["gone"], RemoteBranchClassification.NO_LONGER_ADVERTISED)
        self.assertEqual(len(result.possible_renames), 1)
        self.assertEqual(result.possible_renames[0].previous_name, "old-name")
        self.assertEqual(result.possible_renames[0].new_name, "new-name")
        self.assertEqual(result.possible_renames[0].classification,
                         RemoteBranchClassification.POSSIBLE_RENAME)
        self.assertEqual(result.remote, "origin")
        self.assertEqual({item.name for item in result.advertised_branches},
                         {"stable", "changed", "feature/new", "new-name"})

    def test_ambiguous_same_tip_candidates_do_not_get_paired(self) -> None:
        self.add_remote("origin")
        git(self.repository, "push", "origin", f"{self.initial}:refs/heads/new-a")
        git(self.repository, "push", "origin", f"{self.initial}:refs/heads/new-b")
        git(self.repository, "update-ref", "refs/remotes/origin/old-a", self.initial)
        git(self.repository, "update-ref", "refs/remotes/origin/old-b", self.initial)
        result = self.inspector.inspect("origin")
        self.assertEqual(result.possible_renames, ())

    def test_empty_remote_is_successful_and_reports_cached_only_branches(self) -> None:
        self.add_remote("empty")
        git(self.repository, "update-ref", "refs/remotes/empty/previous", self.initial)
        result = self.inspector.inspect("empty")
        self.assertEqual(result.advertised_branches, ())
        self.assertEqual(len(result.changes), 1)
        self.assertEqual(result.changes[0].branch, "previous")
        self.assertEqual(result.changes[0].classification,
                         RemoteBranchClassification.NO_LONGER_ADVERTISED)
        self.assertEqual(result.possible_renames, ())

    def test_multiple_remotes_with_shared_prefix_are_isolated(self) -> None:
        self.add_remote("origin")
        self.add_remote("origin-backup")
        git(self.repository, "push", "origin", f"{self.initial}:refs/heads/one/branch")
        git(self.repository, "push", "origin-backup", f"{self.initial}:refs/heads/two/branch")
        git(self.repository, "update-ref", "refs/remotes/origin/one/branch", self.initial)
        git(self.repository, "update-ref", "refs/remotes/origin-backup/two/branch", self.initial)
        result = self.inspector.inspect("origin")
        self.assertEqual([item.name for item in result.advertised_branches], ["one/branch"])
        self.assertEqual([(item.remote, item.name) for item in result.cached_branches],
                         [("origin", "one/branch")])

    def test_unknown_remote_is_rejected_before_ls_remote(self) -> None:
        with patch.object(self.runner, "run", wraps=self.runner.run) as run:
            with self.assertRaises(RemoteBranchInspectionError) as caught:
                self.inspector.inspect("not-configured")
        self.assertEqual(caught.exception.remote, "not-configured")
        self.assertNotIn(call(["ls-remote", "--heads", "--", "not-configured"],
                              cwd=self.repository), run.call_args_list)

    def test_successful_inspection_does_not_change_refs_head_index_or_files(self) -> None:
        self.add_remote("origin", with_branch=True)
        (self.repository / "uncommitted.txt").write_text("preserve me\n", encoding="utf-8")
        before = snapshot(self.repository)
        result = self.inspector.inspect("origin")
        after = snapshot(self.repository)
        self.assertEqual(before, after)
        self.assertEqual(len(result.advertised_branches), 1)

    def test_command_failure_is_an_error_not_a_disappearance_result(self) -> None:
        self.add_remote("origin")
        git(self.repository, "update-ref", "refs/remotes/origin/cached-only", self.initial)
        before = snapshot(self.repository)
        original_run = self.runner.run

        def failing_run(args, *, cwd=None, check=True, timeout=None):
            if tuple(args[:1]) == ("ls-remote",):
                result = GitResult(tuple(args), Path(cwd), 128, "", "simulated transport failure")
                raise GitCommandError(result)
            return original_run(args, cwd=cwd, check=check, timeout=timeout)

        with patch.object(self.runner, "run", side_effect=failing_run):
            with self.assertRaises(RemoteBranchInspectionError) as caught:
                self.inspector.inspect("origin")
        self.assertIn("simulated transport failure", str(caught.exception))
        self.assertEqual(before, snapshot(self.repository))

    def test_malformed_duplicate_invalid_oid_and_out_of_scope_records_are_rejected(self) -> None:
        self.add_remote("origin")
        cases = [
            "missing-tab",
            f"{'a' * 39}\trefs/heads/short",
            f"{'a' * 40}\trefs/tags/not-a-head",
            f"{'a' * 40}\trefs/heads/good\n{'b' * 40}\trefs/heads/good",
            f"{'a' * 40}\trefs/heads/bad..name",
        ]
        original_run = self.runner.run
        for output in cases:
            with self.subTest(output=output):
                def scripted_run(args, *, cwd=None, check=True, timeout=None):
                    if tuple(args[:1]) == ("ls-remote",):
                        return GitResult(tuple(args), Path(cwd), 0, output, "")
                    return original_run(args, cwd=cwd, check=check, timeout=timeout)

                with patch.object(self.runner, "run", side_effect=scripted_run):
                    with self.assertRaises(RemoteBranchInspectionError):
                        self.inspector.inspect("origin")

    def test_accepts_sha256_object_ids(self) -> None:
        self.add_remote("origin")
        oid = "a" * 64
        original_run = self.runner.run

        def sha256_run(args, *, cwd=None, check=True, timeout=None):
            if tuple(args[:1]) == ("ls-remote",):
                return GitResult(tuple(args), Path(cwd), 0,
                                 f"{oid}\trefs/heads/sha256-branch\n", "")
            return original_run(args, cwd=cwd, check=check, timeout=timeout)

        with patch.object(self.runner, "run", side_effect=sha256_run):
            result = self.inspector.inspect("origin")
        self.assertEqual(result.advertised_branches[0].commit, oid)
        self.assertEqual(result.advertised_branches[0].name, "sha256-branch")

    def test_remote_query_uses_option_separator_and_never_fetches(self) -> None:
        self.add_remote("origin")
        with patch.object(self.runner, "run", wraps=self.runner.run) as run:
            self.inspector.inspect("origin")
        calls = [item.args[0] for item in run.call_args_list]
        self.assertIn(["ls-remote", "--heads", "--", "origin"], calls)
        self.assertFalse(any(args and args[0] == "fetch" for args in calls))


if __name__ == "__main__":
    unittest.main()
