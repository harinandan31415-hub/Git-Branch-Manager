"""Persistent repository registration and bounded, opt-in discovery.

Discovery is explicit (never a background scan), never follows symlinks, and
stops descending as soon as it reaches a working tree. Linked worktrees are
grouped by their shared Git common directory.
"""
from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .git import GitError, GitRunner


class RegistryError(RuntimeError):
    """Raised when repository metadata cannot be safely read or changed."""


@dataclass(frozen=True, slots=True)
class RepositoryRecord:
    id: str
    name: str
    path: Path
    common_git_dir: Path
    registered_at: str


@dataclass(frozen=True, slots=True)
class RegisterResult:
    repository: RepositoryRecord
    created: bool


@dataclass(frozen=True, slots=True)
class DiscoveredRepository:
    name: str
    common_git_dir: Path
    worktree_paths: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class DiscoveryIssue:
    path: Path
    message: str


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    repositories: tuple[DiscoveredRepository, ...]
    issues: tuple[DiscoveryIssue, ...]
    incomplete: bool = False


class RepositoryRegistry:
    """SQLite-backed registry that never modifies registered repositories."""

    SCHEMA_VERSION = 1
    DEFAULT_IGNORED_DIRECTORIES = frozenset({
        ".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", ".cache",
    })

    def __init__(
        self,
        database: str | os.PathLike[str],
        *,
        runner: GitRunner | None = None,
    ) -> None:
        self.database = Path(database).expanduser().absolute()
        if self.database.exists() and self.database.is_dir():
            raise RegistryError(f"Registry database path is a directory: {self.database}")
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.runner = runner or GitRunner()
        self._initialize()

    @contextmanager
    def _connection(self):
        """Open one SQLite connection and guarantee that it is closed."""
        connection = sqlite3.connect(self.database, timeout=10.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 10000")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        try:
            with self._connection() as connection:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version > self.SCHEMA_VERSION:
                    raise RegistryError(
                        f"Registry schema version {version} is newer than supported version {self.SCHEMA_VERSION}"
                    )
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS repositories (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        path TEXT NOT NULL,
                        common_git_dir TEXT NOT NULL,
                        common_git_dir_key TEXT NOT NULL UNIQUE,
                        registered_at TEXT NOT NULL
                    )
                """)
                connection.execute("CREATE INDEX IF NOT EXISTS repositories_name_idx ON repositories(name COLLATE NOCASE)")
                connection.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
        except sqlite3.Error as exc:
            raise RegistryError(f"Could not initialize repository registry: {exc}") from exc

    def register(
        self,
        path: str | os.PathLike[str],
        *,
        name: str | None = None,
    ) -> RegisterResult:
        """Register an existing repository/worktree; duplicate worktrees collapse."""
        worktree_path, common_dir = self._inspect_worktree(path)
        label = self._validate_name(name if name is not None else worktree_path.name)
        key = os.path.normcase(str(common_dir))

        try:
            with self._connection() as connection:
                existing = connection.execute(
                    "SELECT * FROM repositories WHERE common_git_dir_key = ?", (key,)
                ).fetchone()
                if existing is not None:
                    return RegisterResult(self._record(existing), created=False)

                repository_id = uuid.uuid4().hex
                registered_at = datetime.now(timezone.utc).isoformat()
                connection.execute(
                    """INSERT INTO repositories
                       (id, name, path, common_git_dir, common_git_dir_key, registered_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (repository_id, label, str(worktree_path), str(common_dir), key, registered_at),
                )
                row = connection.execute(
                    "SELECT * FROM repositories WHERE id = ?", (repository_id,)
                ).fetchone()
                if row is None:
                    raise RegistryError("Repository registration completed without a readable record")
                return RegisterResult(self._record(row), created=True)
        except sqlite3.IntegrityError:
            # Another process may have registered the same common Git directory.
            existing = self._find_by_key(key)
            if existing is not None:
                return RegisterResult(existing, created=False)
            raise RegistryError("Repository registry rejected a duplicate or invalid registration")
        except sqlite3.Error as exc:
            raise RegistryError(f"Could not register repository: {exc}") from exc

    def list(self) -> list[RepositoryRecord]:
        """Return all registered repositories without scanning the filesystem."""
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    "SELECT * FROM repositories ORDER BY name COLLATE NOCASE, id"
                ).fetchall()
            return [self._record(row) for row in rows]
        except sqlite3.Error as exc:
            raise RegistryError(f"Could not list registered repositories: {exc}") from exc

    def get(self, repository_id: str) -> RepositoryRecord | None:
        """Look up one registration by its stable ID."""
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT * FROM repositories WHERE id = ?", (repository_id,)
                ).fetchone()
            return self._record(row) if row is not None else None
        except sqlite3.Error as exc:
            raise RegistryError(f"Could not read repository registration: {exc}") from exc

    def unregister(self, repository_id: str) -> bool:
        """Remove only the registry row; never delete repository or worktree files."""
        try:
            with self._connection() as connection:
                cursor = connection.execute("DELETE FROM repositories WHERE id = ?", (repository_id,))
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise RegistryError(f"Could not remove repository registration: {exc}") from exc

    def discover(
        self,
        projects_root: str | os.PathLike[str],
        *,
        max_depth: int = 8,
        max_directories: int = 10_000,
        ignored_directories: frozenset[str] | set[str] | None = None,
    ) -> DiscoveryResult:
        """Explicitly search a Projects root without following symlinks.

        Each repository is a traversal boundary: its source tree is not scanned.
        Multiple linked worktrees are returned as one discovered repository.
        Errors and scan limits are reported rather than silently treated as an
        empty or complete result.
        """
        if max_depth < 0:
            raise ValueError("max_depth cannot be negative")
        if max_directories < 1:
            raise ValueError("max_directories must be at least one")
        root = Path(projects_root).expanduser()
        try:
            root = root.resolve(strict=True)
        except OSError as exc:
            raise RegistryError(f"Projects root does not exist or cannot be resolved: {root}") from exc
        if not root.is_dir():
            raise RegistryError(f"Projects root is not a directory: {root}")

        directories_to_ignore = self.DEFAULT_IGNORED_DIRECTORIES if ignored_directories is None else ignored_directories
        ignored = {name.casefold() for name in directories_to_ignore}
        pending: list[tuple[Path, int]] = [(root, 0)]
        grouped: dict[str, tuple[Path, list[Path]]] = {}
        issues: list[DiscoveryIssue] = []
        visited = 0
        incomplete = False

        while pending:
            current, depth = pending.pop()
            visited += 1
            if visited > max_directories:
                issues.append(DiscoveryIssue(current, f"Discovery limit reached ({max_directories} directories)"))
                incomplete = True
                break

            try:
                entries = list(os.scandir(current))
            except OSError as exc:
                issues.append(DiscoveryIssue(current, f"Could not inspect directory: {exc}"))
                continue

            git_marker = next((entry for entry in entries if entry.name == ".git" and not entry.is_symlink()
                               and (entry.is_dir(follow_symlinks=False) or entry.is_file(follow_symlinks=False))), None)
            if git_marker is not None:
                try:
                    worktree_path, common_dir = self._inspect_worktree(current)
                    key = os.path.normcase(str(common_dir))
                    if key not in grouped:
                        grouped[key] = (common_dir, [worktree_path])
                    elif worktree_path not in grouped[key][1]:
                        grouped[key][1].append(worktree_path)
                except RegistryError as exc:
                    issues.append(DiscoveryIssue(current, str(exc)))
                # Do not traverse source files or nested repositories implicitly.
                continue

            if depth >= max_depth:
                continue
            directories: list[Path] = []
            for entry in entries:
                if entry.name.casefold() in ignored or entry.is_symlink():
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        directories.append(Path(entry.path))
                except OSError as exc:
                    issues.append(DiscoveryIssue(Path(entry.path), f"Could not inspect entry: {exc}"))
            # Reverse push gives a stable ascending traversal order with a stack.
            pending.extend((path, depth + 1) for path in sorted(directories, key=lambda item: item.name.casefold(), reverse=True))

        discovered = []
        for common_dir, worktree_paths in grouped.values():
            ordered_paths = tuple(sorted(worktree_paths, key=lambda item: str(item).casefold()))
            discovered.append(DiscoveredRepository(
                name=ordered_paths[0].name,
                common_git_dir=common_dir,
                worktree_paths=ordered_paths,
            ))
        discovered.sort(key=lambda item: item.name.casefold())
        return DiscoveryResult(tuple(discovered), tuple(issues), incomplete)

    def _inspect_worktree(self, path: str | os.PathLike[str]) -> tuple[Path, Path]:
        candidate = Path(path).expanduser()
        try:
            candidate = candidate.resolve(strict=True)
            if not candidate.is_dir():
                raise RegistryError(f"Repository path is not a directory: {candidate}")
            worktree = self.runner.repository_root(candidate)
            common_output = self.runner.run(["rev-parse", "--git-common-dir"], cwd=worktree).stdout.strip()
            if not common_output:
                raise RegistryError(f"Git returned no common directory for {worktree}")
            common_candidate = Path(common_output)
            if not common_candidate.is_absolute():
                common_candidate = worktree / common_candidate
            common_dir = common_candidate.resolve(strict=True)
            if not common_dir.is_dir():
                raise RegistryError(f"Git common directory is not a directory: {common_dir}")
            return worktree, common_dir
        except RegistryError:
            raise
        except (OSError, GitError) as exc:
            raise RegistryError(f"Not a readable Git working tree: {candidate} ({exc})") from exc

    def _find_by_key(self, key: str) -> RepositoryRecord | None:
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT * FROM repositories WHERE common_git_dir_key = ?", (key,)
                ).fetchone()
            return self._record(row) if row is not None else None
        except sqlite3.Error as exc:
            raise RegistryError(f"Could not resolve duplicate repository registration: {exc}") from exc

    @staticmethod
    def _validate_name(name: str) -> str:
        if not isinstance(name, str):
            raise TypeError("repository name must be a string")
        label = name.strip()
        if not label or len(label) > 128 or any(ord(character) < 32 for character in label):
            raise ValueError("repository name must contain 1–128 printable characters")
        return label

    @staticmethod
    def _record(row: sqlite3.Row) -> RepositoryRecord:
        return RepositoryRecord(
            id=row["id"],
            name=row["name"],
            path=Path(row["path"]),
            common_git_dir=Path(row["common_git_dir"]),
            registered_at=row["registered_at"],
        )