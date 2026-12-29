# Git Branch Manager

A Windows-first application for safely managing multiple repositories and branch worktrees. Python is the core application language; PowerShell handles Windows integration; GitHub Desktop remains the user's normal Git interface.

## Current development slice

The core foundation now includes:

- A non-interactive Git process adapter with argument-vector execution, timeouts, typed errors and terminal-prompt suppression.
- Conservative worktree listing and creation, including checks for existing destinations, overlapping worktree paths, invalid branches and duplicate branch checkouts.
- A SQLite-backed repository registry with explicit registration, bounded Projects-root discovery, linked-worktree deduplication and metadata-only unregistering.

Registration and discovery do not rewrite repository contents. Discovery is user-invoked, bounded, skips symlinks and stops descending when it finds a repository. The code does not yet synchronize, commit, push, fetch automatically, or delete worktrees.

## Development

Requires Python 3.11+ and an installed Git distribution. The minimum supported Git for Windows version will be established through the Windows compatibility matrix before release.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -e .
py -m unittest discover -v
```

The package invokes Git internally. You do not need to use the Git CLI for normal application use.

## Scope and limitations

This is a core library foundation, not yet the finished desktop application or synchronization engine. Worktree creation requires an existing parent directory and never uses an existing destination path. Automatic remote/local synchronization, bulk operations, background event handling, desktop UI and Windows installation are future milestones.
