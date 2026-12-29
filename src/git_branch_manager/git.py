"""Safe, non-interactive Git process boundary.

Every invocation uses an argument vector (never a shell), a finite timeout,
closed stdin, and explicit non-interactive Git environment settings.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


@dataclass(frozen=True, slots=True)
class GitResult:
    """Structured result from one Git process invocation."""

    args: tuple[str, ...]
    cwd: Path | None
    returncode: int | None
    stdout: str
    stderr: str


class GitError(RuntimeError):
    """Base exception for Git discovery and execution failures."""


class GitUnavailableError(GitError):
    """Raised when a Git executable cannot be discovered or started."""


class GitTimeoutError(GitError):
    """Raised when a Git process exceeds its timeout."""

    def __init__(self, result: GitResult, timeout: float) -> None:
        self.result = result
        self.timeout = timeout
        super().__init__(f"Git process exceeded the {timeout:g}s timeout")


class GitCommandError(GitError):
    """Raised when a checked Git command exits unsuccessfully."""

    def __init__(self, result: GitResult) -> None:
        self.result = result
        detail = _redact_diagnostic(result.stderr or result.stdout).strip()
        if len(detail) > 500:
            detail = detail[:497] + "..."
        suffix = f": {detail}" if detail else ""
        super().__init__(f"Git command failed with exit code {result.returncode}{suffix}")


def _redact_diagnostic(value: str) -> str:
    """Redact common credential-bearing URL forms from Git diagnostics."""
    value = re.sub(r"(https?://)[^/@\s]+@", r"\1[REDACTED]@", value, flags=re.IGNORECASE)
    value = re.sub(r"(https?://[^\s?#]+\?[^\s#]*)(token|access_token|password)=([^&\s]+)",
                   r"\1\2=[REDACTED]", value, flags=re.IGNORECASE)
    return value


class GitRunner:
    """A small Git subprocess adapter with predictable safety defaults."""

    def __init__(
        self,
        git_executable: str | os.PathLike[str] | None = None,
        *,
        timeout: float = 30.0,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if git_executable is None:
            executable = shutil.which("git")
        else:
            candidate = os.fspath(git_executable)
            has_path = os.path.dirname(candidate) != ""
            executable = os.path.abspath(candidate) if has_path else shutil.which(candidate)
        if not executable or not os.path.isfile(executable):
            raise GitUnavailableError(
                "Git was not found. Install Git for Windows (or Git) and ensure it is available on PATH."
            )
        self.executable = executable
        self.timeout = float(timeout)

    def run(
        self,
        args: Sequence[str],
        *,
        cwd: str | os.PathLike[str] | None = None,
        check: bool = True,
        timeout: float | None = None,
    ) -> GitResult:
        """Run Git with validated arguments; never invokes a command shell."""
        if isinstance(args, (str, bytes)) or not isinstance(args, Sequence):
            raise TypeError("args must be a sequence of individual strings, not a command string")
        normalized = tuple(args)
        if not normalized:
            raise ValueError("at least one Git argument is required")
        if any(not isinstance(item, str) for item in normalized):
            raise TypeError("every Git argument must be a string")
        if any("\x00" in item for item in normalized):
            raise ValueError("Git arguments cannot contain NUL characters")
        effective_timeout = self.timeout if timeout is None else float(timeout)
        if effective_timeout <= 0:
            raise ValueError("timeout must be greater than zero")

        working_directory: Path | None = None
        if cwd is not None:
            working_directory = Path(cwd).expanduser().absolute()
            if not working_directory.is_dir():
                raise GitError(f"Working directory is not an existing directory: {working_directory}")

        environment = os.environ.copy()
        environment["GIT_TERMINAL_PROMPT"] = "0"
        environment["GCM_INTERACTIVE"] = "never"

        try:
            completed = subprocess.run(
                [self.executable, *normalized],
                cwd=working_directory,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=effective_timeout,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            result = GitResult(
                args=normalized,
                cwd=working_directory,
                returncode=None,
                stdout=_as_text(exc.stdout),
                stderr=_as_text(exc.stderr),
            )
            raise GitTimeoutError(result, effective_timeout) from exc
        except OSError as exc:
            raise GitUnavailableError(f"Could not start Git: {exc}") from exc

        result = GitResult(
            args=normalized,
            cwd=working_directory,
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
        if check and completed.returncode != 0:
            raise GitCommandError(result)
        return result

    def version(self) -> tuple[int, int, int]:
        """Return Git's numeric major, minor and patch version."""
        result = self.run(["--version"])
        match = re.search(r"\bgit version (\d+)\.(\d+)(?:\.(\d+))?", result.stdout)
        if not match:
            raise GitError(f"Unrecognized Git version output: {result.stdout.strip()!r}")
        return int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)

    def repository_root(self, path: str | os.PathLike[str]) -> Path:
        """Return the top-level directory of a non-bare repository/worktree."""
        candidate = Path(path).expanduser().absolute()
        if not candidate.is_dir():
            raise GitError(f"Repository path is not an existing directory: {candidate}")
        result = self.run(["rev-parse", "--show-toplevel"], cwd=candidate)
        return Path(result.stdout.strip()).resolve()


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value
