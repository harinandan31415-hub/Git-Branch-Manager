"""Read-only inspection of branch heads advertised by a configured remote."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from .git import GitError

if TYPE_CHECKING:
    from .worktrees import WorktreeManager, RemoteBranchInfo


_OBJECT_ID_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_HEADS_PREFIX = "refs/heads/"


class RemoteBranchInspectionError(GitError):
    """A remote could not be inspected completely and safely."""

    def __init__(self, remote: str, message: str) -> None:
        self.remote = remote
        super().__init__(f"Remote branch inspection for {remote!r} failed: {message}")


class RemoteBranchClassification(str, Enum):
    """Relationship between one advertised head and the cached remote ref."""

    UNCHANGED = "unchanged"
    NEW_REMOTE_BRANCH = "new_remote_branch"
    UPDATED_REMOTE_BRANCH = "updated_remote_branch"
    NO_LONGER_ADVERTISED = "no_longer_advertised"
    POSSIBLE_RENAME = "possible_rename"


@dataclass(frozen=True, slots=True)
class AdvertisedRemoteBranch:
    """One branch head returned by a successful ls-remote query."""

    name: str
    ref: str
    commit: str


@dataclass(frozen=True, slots=True)
class RemoteBranchChange:
    """Reviewable comparison record; it never authorizes a Git mutation."""

    branch: str
    classification: RemoteBranchClassification
    advertised_commit: str | None
    cached_commit: str | None
    advertised_ref: str | None
    cached_ref: str | None


@dataclass(frozen=True, slots=True)
class RemoteBranchRenameHint:
    """A unique same-tip rename hypothesis, not a confirmed rename."""

    remote: str
    previous_name: str
    new_name: str
    commit: str

    @property
    def classification(self) -> RemoteBranchClassification:
        return RemoteBranchClassification.POSSIBLE_RENAME


@dataclass(frozen=True, slots=True)
class RemoteBranchInspection:
    """Complete advertised and cached branch snapshots plus review records."""

    remote: str
    advertised_branches: tuple[AdvertisedRemoteBranch, ...]
    cached_branches: tuple[RemoteBranchInfo, ...]
    changes: tuple[RemoteBranchChange, ...]
    possible_renames: tuple[RemoteBranchRenameHint, ...]


class RemoteBranchInspector:
    """Inspect one configured remote without fetching or mutating local refs."""

    def __init__(self, worktrees: WorktreeManager) -> None:
        self.worktrees = worktrees
        self.runner = worktrees.runner
        self.repository = worktrees.repository

    def inspect(self, remote: str) -> RemoteBranchInspection:
        """Compare live advertised heads with cached refs for exactly one remote.

        This method performs only read operations: listing configured remotes,
        ls-remote, check-ref-format and cached branch inventory. It never fetches,
        prunes, checks out, creates or deletes refs, branches or worktrees.
        """
        if not isinstance(remote, str) or not remote or "\x00" in remote:
            raise RemoteBranchInspectionError(str(remote), "remote name must be a non-empty string")

        try:
            configured = self.runner.run(["remote"], cwd=self.repository).stdout.splitlines()
            if remote not in configured:
                raise RemoteBranchInspectionError(remote, "remote name is not configured in this repository")

            # The -- separator ensures a configured remote name cannot be
            # interpreted as another ls-remote option.
            output = self.runner.run(
                ["ls-remote", "--heads", "--", remote],
                cwd=self.repository,
            ).stdout
            advertised = self._parse_advertised(remote, output)
            inventory = self.worktrees.inventory_branches()
            cached = tuple(
                sorted(
                    (item for item in inventory.remote_branches if item.remote == remote),
                    key=lambda item: (item.name.casefold(), item.name),
                )
            )
            changes = self._classify(advertised, cached)
            renames = self._rename_hints(remote, changes)
            return RemoteBranchInspection(
                remote=remote,
                advertised_branches=advertised,
                cached_branches=cached,
                changes=changes,
                possible_renames=renames,
            )
        except RemoteBranchInspectionError:
            raise
        except GitError as exc:
            # A failed query is an error, never an empty advertisement or a
            # collection of NO_LONGER_ADVERTISED records.
            raise RemoteBranchInspectionError(remote, str(exc)) from exc

    def _parse_advertised(
        self,
        remote: str,
        output: str,
    ) -> tuple[AdvertisedRemoteBranch, ...]:
        records: list[AdvertisedRemoteBranch] = []
        seen: set[str] = set()
        for line_number, line in enumerate(output.splitlines(), start=1):
            if not line:
                raise RemoteBranchInspectionError(remote, f"blank record at line {line_number}")
            fields = line.split("\t")
            if len(fields) != 2:
                raise RemoteBranchInspectionError(remote, f"malformed record at line {line_number}")
            commit, ref = fields
            if not _OBJECT_ID_RE.fullmatch(commit):
                raise RemoteBranchInspectionError(remote, f"invalid object ID at line {line_number}")
            if not ref.startswith(_HEADS_PREFIX):
                raise RemoteBranchInspectionError(remote, f"out-of-scope ref at line {line_number}")
            name = ref[len(_HEADS_PREFIX):]
            if not name:
                raise RemoteBranchInspectionError(remote, f"empty branch name at line {line_number}")
            if ref in seen:
                raise RemoteBranchInspectionError(remote, f"duplicate branch ref at line {line_number}")
            valid = self.runner.run(["check-ref-format", ref], cwd=self.repository, check=False)
            if valid.returncode != 0:
                raise RemoteBranchInspectionError(remote, f"invalid branch ref at line {line_number}")
            seen.add(ref)
            records.append(AdvertisedRemoteBranch(name=name, ref=ref, commit=commit))

        records.sort(key=lambda item: (item.name.casefold(), item.name))
        return tuple(records)

    @staticmethod
    def _classify(
        advertised: tuple[AdvertisedRemoteBranch, ...],
        cached: tuple[RemoteBranchInfo, ...],
    ) -> tuple[RemoteBranchChange, ...]:
        advertised_by_name = {item.name: item for item in advertised}
        cached_by_name = {item.name: item for item in cached}
        changes: list[RemoteBranchChange] = []

        for name in sorted(set(advertised_by_name) | set(cached_by_name), key=lambda x: (x.casefold(), x)):
            live = advertised_by_name.get(name)
            local = cached_by_name.get(name)
            if live is not None and local is not None:
                classification = (
                    RemoteBranchClassification.UNCHANGED
                    if live.commit == local.commit
                    else RemoteBranchClassification.UPDATED_REMOTE_BRANCH
                )
            elif live is not None:
                classification = RemoteBranchClassification.NEW_REMOTE_BRANCH
            else:
                classification = RemoteBranchClassification.NO_LONGER_ADVERTISED

            changes.append(RemoteBranchChange(
                branch=name,
                classification=classification,
                advertised_commit=live.commit if live else None,
                cached_commit=local.commit if local else None,
                advertised_ref=live.ref if live else None,
                cached_ref=local.ref if local else None,
            ))
        return tuple(changes)

    @staticmethod
    def _rename_hints(
        remote: str,
        changes: tuple[RemoteBranchChange, ...],
    ) -> tuple[RemoteBranchRenameHint, ...]:
        added_by_commit: dict[str, list[str]] = defaultdict(list)
        removed_by_commit: dict[str, list[str]] = defaultdict(list)
        for change in changes:
            if change.classification is RemoteBranchClassification.NEW_REMOTE_BRANCH:
                assert change.advertised_commit is not None
                added_by_commit[change.advertised_commit].append(change.branch)
            elif change.classification is RemoteBranchClassification.NO_LONGER_ADVERTISED:
                assert change.cached_commit is not None
                removed_by_commit[change.cached_commit].append(change.branch)

        hints: list[RemoteBranchRenameHint] = []
        for commit in sorted(set(added_by_commit) & set(removed_by_commit)):
            added = added_by_commit[commit]
            removed = removed_by_commit[commit]
            if len(added) == 1 and len(removed) == 1:
                hints.append(RemoteBranchRenameHint(
                    remote=remote,
                    previous_name=removed[0],
                    new_name=added[0],
                    commit=commit,
                ))
        hints.sort(key=lambda item: (item.previous_name.casefold(), item.previous_name))
        return tuple(hints)
