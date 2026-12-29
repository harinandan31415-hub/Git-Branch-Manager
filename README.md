# Git Branch Manager

A Windows-first application for safely managing multiple repositories and branch worktrees. Python is the core application language; PowerShell handles Windows integration; GitHub Desktop remains the user's normal Git interface.

## Current development slice

The first core slice provides a non-interactive Git process adapter and conservative worktree discovery/creation. It never invokes a shell, prompts for credentials in a terminal, resets a worktree, force-pushes, or removes user data.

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

This is a core library foundation, not yet the finished desktop application or synchronization engine. Worktree creation requires an existing parent directory and never uses an existing destination path. Remote synchronization, repository registration, UI, installation and background event handling are future milestones.
