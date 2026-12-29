"""Git Branch Manager core primitives."""

from .git import (
    GitCommandError,
    GitError,
    GitResult,
    GitRunner,
    GitTimeoutError,
    GitUnavailableError,
)
from .worktrees import WorktreeAddResult, WorktreeInfo, WorktreeManager, WorktreeSafetyError
from .registry import (
    DiscoveredRepository, DiscoveryIssue, DiscoveryResult, RegisterResult,
    RegistryError, RepositoryRecord, RepositoryRegistry,
)

__all__ = [
    "GitCommandError",
    "GitError",
    "GitResult",
    "GitRunner",
    "GitTimeoutError",
    "GitUnavailableError",
    "WorktreeAddResult",
    "WorktreeInfo",
    "WorktreeManager",
    "WorktreeSafetyError",
    "DiscoveredRepository",
    "DiscoveryIssue",
    "DiscoveryResult",
    "RegisterResult",
    "RegistryError",
    "RepositoryRecord",
    "RepositoryRegistry",
]
