from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from git_branch_manager import (
    GitCommandError, GitError, GitRunner, GitTimeoutError, GitUnavailableError,
)
from tests.helpers import make_repository


class GitRunnerTests(unittest.TestCase):
    def test_discovers_git_and_parses_version(self) -> None:
        runner = GitRunner()
        version = runner.version()
        self.assertEqual(len(version), 3)
        self.assertGreaterEqual(version[0], 2)

    def test_returns_structured_success_result(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary) / "repo"
            make_repository(repo)
            result = GitRunner().run(["status", "--short"], cwd=repo)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.cwd, repo)
            self.assertEqual(result.args, ("status", "--short"))

    def test_checked_failure_contains_result(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            repo = Path(temporary)
            with self.assertRaises(GitCommandError) as caught:
                GitRunner().run(["not-a-real-git-command"], cwd=repo)
            self.assertNotEqual(caught.exception.result.returncode, 0)
            self.assertIn("exit code", str(caught.exception))

    def test_unchecked_failure_is_returned(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            result = GitRunner().run(["not-a-real-git-command"], cwd=temporary, check=False)
            self.assertNotEqual(result.returncode, 0)

    def test_rejects_command_string(self) -> None:
        with self.assertRaises(TypeError):
            GitRunner().run("status")  # type: ignore[arg-type]

    def test_rejects_non_string_argument(self) -> None:
        with self.assertRaises(TypeError):
            GitRunner().run(["status", 1])  # type: ignore[list-item]

    def test_rejects_nul_argument(self) -> None:
        with self.assertRaises(ValueError):
            GitRunner().run(["status\x00--porcelain"])

    def test_rejects_empty_arguments(self) -> None:
        with self.assertRaises(ValueError):
            GitRunner().run([])

    def test_rejects_missing_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "missing"
            with self.assertRaises(GitError):
                GitRunner().run(["--version"], cwd=missing)

    def test_reports_missing_git_executable(self) -> None:
        with self.assertRaises(GitUnavailableError):
            GitRunner("git-executable-that-does-not-exist-987654")

    def test_shell_metacharacters_are_passed_as_literal_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "should-not-exist.txt"
            argument = f"--version & echo injected > {marker}"
            result = GitRunner().run([argument], cwd=temporary, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(marker.exists())

    def test_timeout_is_structured(self) -> None:
        runner = GitRunner(sys.executable, timeout=0.05)
        with self.assertRaises(GitTimeoutError) as caught:
            runner.run(["-c", "import time; time.sleep(0.3)"])
        self.assertIsNone(caught.exception.result.returncode)
        self.assertEqual(caught.exception.timeout, 0.05)

    def test_nonpositive_timeout_rejected(self) -> None:
        with self.assertRaises(ValueError):
            GitRunner(timeout=0)


if __name__ == "__main__":
    unittest.main()
