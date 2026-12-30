from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from git_branch_manager import (
    DiagnosticCode,
    DiagnosticSeverity,
    GitRunner,
    RemoteBranchInspector,
    RepositoryDiagnosticsService,
    RepositoryHealth,
    RepositoryRegistry,
    WorktreeManager,
)
from tests.helpers import git, make_repository


class RepositoryDiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.repository = self.base / "Projects" / "Alpha"
        make_repository(self.repository)
        self.remote = self.base / "alpha-remote.git"
        git(self.base, "init", "--bare", str(self.remote))
        git(self.base, "--git-dir", str(self.remote), "symbolic-ref", "HEAD", "refs/heads/main")
        git(self.repository, "remote", "add", "origin", str(self.remote))
        git(self.repository, "push", "--set-upstream", "origin", "main")
        self.registry = RepositoryRegistry(self.base / "state" / "registry.sqlite3")
        self.record = self.registry.register(self.repository).repository
        self.runner = GitRunner()
        self.service = RepositoryDiagnosticsService(self.registry, runner=self.runner)

    def report(self, **kwargs):
        reports = self.service.collect(**kwargs)
        self.assertEqual(len(reports), 1)
        return reports[0]

    @staticmethod
    def codes(report) -> set[DiagnosticCode]:
        return {item.code for item in report.diagnostics}

    def test_clean_repository_is_healthy_and_uses_one_inventory(self) -> None:
        original = WorktreeManager.inventory_branches
        calls: list[Path] = []

        def counted(manager):
            calls.append(manager.repository)
            return original(manager)

        with patch.object(WorktreeManager, "inventory_branches", counted):
            report = self.report()

        self.assertEqual(report.health, RepositoryHealth.HEALTHY)
        self.assertEqual(report.diagnostics, ())
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].samefile(self.repository))
        self.assertEqual(report.status.inventory.configured_remotes, ("origin",))

    def test_dirty_worktree_requires_attention_without_mutation(self) -> None:
        marker = self.repository / "keep-me.txt"
        marker.write_text("preserve this\n", encoding="utf-8")
        before_head = git(self.repository, "rev-parse", "HEAD")
        before_refs = git(self.repository, "for-each-ref", "--format=%(refname)%00%(objectname)")
        before_index = git(self.repository, "ls-files", "--stage")

        report = self.report()

        self.assertEqual(report.health, RepositoryHealth.NEEDS_ATTENTION)
        finding = next(item for item in report.diagnostics if item.code is DiagnosticCode.WORKTREE_DIRTY)
        self.assertEqual(finding.severity, DiagnosticSeverity.WARNING)
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve this\n")
        self.assertEqual(git(self.repository, "rev-parse", "HEAD"), before_head)
        self.assertEqual(git(self.repository, "for-each-ref", "--format=%(refname)%00%(objectname)"), before_refs)
        self.assertEqual(git(self.repository, "ls-files", "--stage"), before_index)

    def test_unconfigured_upstream_is_distinct_from_missing_remote(self) -> None:
        git(self.repository, "checkout", "-b", "local-only")
        report = self.report()
        self.assertIn(DiagnosticCode.UPSTREAM_NOT_CONFIGURED, self.codes(report))
        self.assertNotIn(DiagnosticCode.UPSTREAM_REMOTE_MISSING, self.codes(report))

    def test_removed_remote_configuration_is_reported_from_branch_config(self) -> None:
        git(self.repository, "config", "--remove-section", "remote.origin")
        report = self.report()
        self.assertIn(DiagnosticCode.UPSTREAM_REMOTE_MISSING, self.codes(report))
        finding = next(item for item in report.diagnostics
                       if item.code is DiagnosticCode.UPSTREAM_REMOTE_MISSING)
        self.assertEqual(finding.remote, "origin")

    def test_missing_cached_tracking_ref_is_not_reported_as_unconfigured(self) -> None:
        git(self.repository, "update-ref", "-d", "refs/remotes/origin/main")
        report = self.report()
        self.assertIn(DiagnosticCode.UPSTREAM_TRACKING_REF_MISSING, self.codes(report))
        self.assertNotIn(DiagnosticCode.UPSTREAM_NOT_CONFIGURED, self.codes(report))
        finding = next(item for item in report.diagnostics
                       if item.code is DiagnosticCode.UPSTREAM_TRACKING_REF_MISSING)
        self.assertEqual(finding.upstream, "refs/remotes/origin/main")

    def test_local_ahead_is_informational_but_divergence_needs_attention(self) -> None:
        (self.repository / "local.txt").write_text("local\n", encoding="utf-8")
        git(self.repository, "add", "local.txt")
        git(self.repository, "commit", "-m", "local commit")
        report = self.report()
        self.assertIn(DiagnosticCode.LOCAL_AHEAD, self.codes(report))
        self.assertEqual(report.health, RepositoryHealth.HEALTHY)

        peer = self.base / "peer"
        git(self.base, "clone", str(self.remote), str(peer))
        git(peer, "config", "user.name", "Peer")
        git(peer, "config", "user.email", "peer@example.invalid")
        (peer / "remote.txt").write_text("remote\n", encoding="utf-8")
        git(peer, "add", "remote.txt")
        git(peer, "commit", "-m", "remote commit")
        git(peer, "push", "origin", "main")
        git(self.repository, "fetch", "origin")
        report = self.report()
        self.assertIn(DiagnosticCode.DIVERGED_HISTORY, self.codes(report))
        self.assertNotIn(DiagnosticCode.UPSTREAM_AHEAD_FAST_FORWARD, self.codes(report))
        self.assertEqual(report.health, RepositoryHealth.NEEDS_ATTENTION)
        finding = next(item for item in report.diagnostics
                       if item.code is DiagnosticCode.DIVERGED_HISTORY)
        self.assertNotIn("conflict", finding.message.casefold())

    def test_unmerged_index_conflict_is_distinct_from_divergence(self) -> None:
        # Create independent commits which both modify the same tracked file.
        (self.repository / "README.md").write_text("local version\n", encoding="utf-8")
        git(self.repository, "add", "README.md")
        git(self.repository, "commit", "-m", "local conflicting change")
        local_head = git(self.repository, "rev-parse", "HEAD")

        peer = self.base / "peer-conflict"
        git(self.base, "clone", str(self.remote), str(peer))
        git(peer, "config", "user.name", "Peer")
        git(peer, "config", "user.email", "peer@example.invalid")
        (peer / "README.md").write_text("remote version\n", encoding="utf-8")
        git(peer, "add", "README.md")
        git(peer, "commit", "-m", "remote conflicting change")
        git(peer, "push", "origin", "main")
        git(self.repository, "fetch", "origin")

        merge = subprocess.run(
            ["git", "merge", "--no-edit", "origin/main"],
            cwd=self.repository,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertNotEqual(merge.returncode, 0, "the fixture must produce a real merge conflict")
        self.assertIn("<<<<<<<", (self.repository / "README.md").read_text(encoding="utf-8"))
        before = {
            "head": git(self.repository, "rev-parse", "HEAD"),
            "refs": git(self.repository, "for-each-ref", "--format=%(refname)%00%(objectname)"),
            "unmerged": git(self.repository, "ls-files", "-u"),
            "status": git(self.repository, "status", "--porcelain=v1", "--untracked-files=all"),
        }
        self.assertEqual(before["head"], local_head)
        self.assertTrue(before["unmerged"])

        report = self.report()

        self.assertIn(DiagnosticCode.WORKTREE_CONFLICTED, self.codes(report))
        self.assertIn(DiagnosticCode.DIVERGED_HISTORY, self.codes(report))
        self.assertEqual(report.health, RepositoryHealth.BLOCKED)
        conflict = next(item for item in report.diagnostics
                        if item.code is DiagnosticCode.WORKTREE_CONFLICTED)
        self.assertEqual(conflict.severity, DiagnosticSeverity.ERROR)
        self.assertIn("unresolved merge-conflict", conflict.message)
        divergence = next(item for item in report.diagnostics
                          if item.code is DiagnosticCode.DIVERGED_HISTORY)
        self.assertNotIn("merge conflict", divergence.message.casefold())

        after = {
            "head": git(self.repository, "rev-parse", "HEAD"),
            "refs": git(self.repository, "for-each-ref", "--format=%(refname)%00%(objectname)"),
            "unmerged": git(self.repository, "ls-files", "-u"),
            "status": git(self.repository, "status", "--porcelain=v1", "--untracked-files=all"),
        }
        self.assertEqual(before, after, "diagnostics must not alter an existing merge conflict")

    def test_unattached_branch_is_informational(self) -> None:
        git(self.repository, "branch", "feature/unattached")
        report = self.report()
        finding = next(item for item in report.diagnostics
                       if item.code is DiagnosticCode.LOCAL_BRANCH_UNATTACHED)
        self.assertEqual(finding.branch, "feature/unattached")
        self.assertEqual(finding.severity, DiagnosticSeverity.INFO)

    def test_missing_worktree_path_and_prunable_state_are_preserved(self) -> None:
        git(self.repository, "branch", "feature/stale")
        stale_path = self.base / "stale checkout"
        WorktreeManager(self.repository, runner=self.runner).add_existing_branch(
            "feature/stale", stale_path
        )
        shutil.rmtree(stale_path)

        report = self.report()
        self.assertIn(DiagnosticCode.WORKTREE_MISSING, self.codes(report))
        self.assertIn(DiagnosticCode.WORKTREE_PRUNABLE, self.codes(report))
        missing = next(item for item in report.diagnostics
                       if item.code is DiagnosticCode.WORKTREE_MISSING)
        expected_path = stale_path.parent.resolve() / stale_path.name
        self.assertEqual(missing.worktree_path, expected_path)
        self.assertEqual(report.health, RepositoryHealth.BLOCKED if any(
            item.severity is DiagnosticSeverity.ERROR for item in report.diagnostics
        ) else RepositoryHealth.NEEDS_ATTENTION)

    def test_default_collection_never_runs_fetch_or_live_remote_query(self) -> None:
        calls = []
        original = self.runner.run

        def recording(args, **kwargs):
            calls.append(tuple(args))
            return original(args, **kwargs)

        with patch.object(self.runner, "run", side_effect=recording):
            self.report()

        self.assertFalse(any(args and args[0] in {"fetch", "ls-remote", "push", "pull", "prune"}
                             for args in calls))

    def test_explicit_remote_inspection_can_be_projected_without_requery(self) -> None:
        head = git(self.repository, "rev-parse", "HEAD")
        # Add the remote head without updating this clone's remote-tracking refs.
        git(self.base, "--git-dir", str(self.remote), "update-ref", "refs/heads/feature/new", head)
        inspection = RemoteBranchInspector(
            WorktreeManager(self.repository, runner=self.runner)
        ).inspect("origin")
        self.assertIn(
            "feature/new",
            {item.branch for item in inspection.changes
             if item.classification.value == "new_remote_branch"},
            msg=f"remote inspection changes were: {inspection.changes!r}",
        )
        self.assertEqual(self.record.id, self.registry.list()[0].id)
        calls = []
        original = self.runner.run

        def recording(args, **kwargs):
            calls.append(tuple(args))
            return original(args, **kwargs)

        with patch.object(self.runner, "run", side_effect=recording):
            report = self.report(remote_inspections={self.record.id: (inspection,)})

        self.assertIn(
            DiagnosticCode.REMOTE_BRANCH_NEW,
            self.codes(report),
            msg=f"repository id={self.record.id!r}, report id={report.status.repository.id!r}, "
                f"supplied changes={inspection.changes!r}, diagnostics={report.diagnostics!r}",
        )
        self.assertFalse(any(args and args[0] == "ls-remote" for args in calls))


if __name__ == "__main__":
    unittest.main()
