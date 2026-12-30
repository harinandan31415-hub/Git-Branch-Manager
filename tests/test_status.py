from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from git_branch_manager import (
    GitRunner, RepositoryRegistry, RepositoryStatus, RepositoryStatusService,
    SyncAction, SyncPlanner, WorktreeInfo, WorktreeStatus,
)
from tests.helpers import git, make_repository


class RepositoryStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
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
        self.service = RepositoryStatusService(self.registry, runner=self.runner)
        self.planner = SyncPlanner()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _commit_local(self, filename: str = "local.txt", content: str = "local\n") -> None:
        (self.repository / filename).write_text(content, encoding="utf-8")
        git(self.repository, "add", filename)
        git(self.repository, "commit", "-m", "local change")

    def _push_peer_commit(self, filename: str = "remote.txt", content: str = "remote\n") -> None:
        peer = self.base / "peer"
        git(self.base, "clone", str(self.remote), str(peer))
        git(peer, "config", "user.name", "Peer")
        git(peer, "config", "user.email", "peer@example.invalid")
        (peer / filename).write_text(content, encoding="utf-8")
        git(peer, "add", filename)
        git(peer, "commit", "-m", "remote change")
        git(peer, "push", "origin", "main")
        git(self.repository, "fetch", "origin")

    def _single(self):
        reports = self.service.collect()
        self.assertEqual(len(reports), 1)
        self.assertIsNone(reports[0].error)
        self.assertEqual(len(reports[0].worktrees), 1)
        return reports[0].worktrees[0]

    def _plan_action(self) -> SyncAction:
        plan = self.planner.build(self.service.collect())
        self.assertEqual(len(plan.items), 1)
        return plan.items[0].action

    def test_status_and_sync_preview_capture_exact_commit_ids(self) -> None:
        status = self._single()
        local_head = git(self.repository, "rev-parse", "HEAD")
        upstream_head = git(self.repository, "rev-parse", "refs/remotes/origin/main")

        self.assertEqual(status.head, local_head)
        self.assertEqual(status.upstream_head, upstream_head)

        plan = self.planner.build(self.service.collect())
        self.assertEqual(len(plan.items), 1)
        self.assertEqual(plan.items[0].head, local_head)
        self.assertEqual(plan.items[0].upstream_head, upstream_head)

    def test_reports_clean_up_to_date_branch(self) -> None:
        status = self._single()
        self.assertEqual(status.worktree.branch, "main")
        self.assertFalse(status.dirty)
        self.assertEqual(status.upstream, "origin/main")
        self.assertEqual((status.ahead, status.behind), (0, 0))
        self.assertEqual(self._plan_action(), SyncAction.IN_SYNC)

    def test_previews_push_for_local_only_commits_without_pushing(self) -> None:
        self._commit_local()
        head_before = git(self.repository, "rev-parse", "HEAD")
        remote_before = git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main")
        status = self._single()
        self.assertEqual((status.ahead, status.behind), (1, 0))
        self.assertEqual(self._plan_action(), SyncAction.PUSH)
        self.assertEqual(git(self.repository, "rev-parse", "HEAD"), head_before)
        self.assertEqual(git(self.base, "--git-dir", str(self.remote), "rev-parse", "refs/heads/main"), remote_before)

    def test_previews_fast_forward_for_upstream_only_commits_without_updating(self) -> None:
        self._push_peer_commit()
        head_before = git(self.repository, "rev-parse", "HEAD")
        status = self._single()
        self.assertEqual((status.ahead, status.behind), (0, 1))
        self.assertTrue(status.fast_forward_safe)
        self.assertEqual(self._plan_action(), SyncAction.FAST_FORWARD)
        self.assertEqual(git(self.repository, "rev-parse", "HEAD"), head_before)
        self.assertFalse((self.repository / "remote.txt").exists())

    def test_diverged_histories_are_paused(self) -> None:
        self._commit_local()
        self._push_peer_commit()
        status = self._single()
        self.assertEqual((status.ahead, status.behind), (1, 1))
        self.assertEqual(self._plan_action(), SyncAction.PAUSE)

    def test_dirty_worktree_blocks_remote_fast_forward(self) -> None:
        self._push_peer_commit()
        marker = self.repository / "keep-me.txt"
        marker.write_text("uncommitted", encoding="utf-8")
        head_before = git(self.repository, "rev-parse", "HEAD")
        self.assertEqual(self._plan_action(), SyncAction.PAUSE)
        self.assertEqual(marker.read_text(encoding="utf-8"), "uncommitted")
        self.assertEqual(git(self.repository, "rev-parse", "HEAD"), head_before)

    def test_dirty_worktree_blocks_push_preview(self) -> None:
        self._commit_local()
        (self.repository / "untracked.txt").write_text("keep", encoding="utf-8")
        self.assertEqual(self._plan_action(), SyncAction.PAUSE)

    def test_branch_without_upstream_requires_review(self) -> None:
        git(self.repository, "checkout", "-b", "local-only")
        status = self._single()
        self.assertIsNone(status.upstream)
        self.assertEqual(self._plan_action(), SyncAction.REVIEW)

    def test_detached_head_requires_review(self) -> None:
        git(self.repository, "checkout", "--detach", "HEAD")
        status = self._single()
        self.assertTrue(status.worktree.detached)
        self.assertEqual(self._plan_action(), SyncAction.REVIEW)

    def test_locked_worktree_requires_review(self) -> None:
        git(self.repository, "branch", "locked-branch")
        linked = self.repository.parent / "locked-worktree"
        git(self.repository, "worktree", "add", str(linked), "locked-branch")
        git(self.repository, "worktree", "lock", str(linked))
        reports = self.service.collect()
        self.assertEqual(len(reports[0].worktrees), 2)
        plan = self.planner.build(reports)
        # Git may report a Windows 8.3 short path; compare filesystem identity, not spelling.
        linked_item = next(item for item in plan.items if item.worktree_path.samefile(linked))
        self.assertEqual(linked_item.action, SyncAction.REVIEW)

    def test_stale_registration_is_reported_for_review(self) -> None:
        self.repository.rename(self.base / "removed-project")
        reports = self.service.collect()
        self.assertEqual(len(reports), 1)
        self.assertIsNotNone(reports[0].error)
        plan = self.planner.build(reports)
        self.assertEqual(plan.items[0].action, SyncAction.REVIEW)

    def test_preview_preserves_typed_worktree_safety_facts(self) -> None:
        worktree = WorktreeInfo(path=self.repository, head="a"*40, branch="main",
                                locked_reason="operator lock", prunable_reason="stale")
        status = WorktreeStatus(worktree=worktree, dirty=False, upstream="origin/main",
                                ahead=0, behind=0, fast_forward_safe=True,
                                error="inspection incomplete", head="a"*40, upstream_head="b"*40)
        plan = self.planner.build((RepositoryStatus(self.record,(status,)),))
        item=plan.items[0]
        self.assertTrue(item.fast_forward_safe)
        self.assertEqual(item.locked_reason,"operator lock")
        self.assertEqual(item.prunable_reason,"stale")
        self.assertEqual(item.inspection_error,"inspection incomplete")


    def test_scan_uses_cached_tracking_ref_when_remote_is_unreachable(self) -> None:
        # Make the remote unavailable after the tracking ref was established.
        unavailable = self.base / "offline-remote.git"
        self.remote.rename(unavailable)
        status = self._single()
        self.assertEqual((status.ahead, status.behind), (0, 0))
        self.assertEqual(self._plan_action(), SyncAction.IN_SYNC)

    def test_registered_repositories_and_worktrees_are_ordered_deterministically(self) -> None:
        beta = self.base / "Projects" / "Beta"
        make_repository(beta)
        self.registry.register(beta)
        reports = self.service.collect()
        self.assertEqual([item.repository.name for item in reports], ["Alpha", "Beta"])
        plan = self.planner.build(reversed(reports))
        self.assertEqual([item.repository_name for item in plan.items], ["Alpha", "Beta"])


if __name__ == "__main__":
    unittest.main()
