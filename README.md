# Git Branch Manager

A Windows-first application for safely managing multiple repositories and branch worktrees. Python is the core application language; PowerShell handles Windows integration; GitHub Desktop remains the user's normal Git interface.

## Current development slice

The core foundation now includes:

- A non-interactive Git process adapter with argument-vector execution, timeouts, typed errors and terminal-prompt suppression.
- Conservative worktree listing and creation, including checks for existing destinations, overlapping worktree paths, invalid branches and duplicate branch checkouts.
- Read-only local and cached remote-tracking branch inventory, including full refs and commit IDs, upstream tracking, checked-out worktree paths, detached/locked/prunable worktree metadata, and separate symbolic remote `HEAD` pointers. Inventory does not fetch, contact remotes or prune.
- A SQLite-backed repository registry with explicit registration, bounded Projects-root discovery, linked-worktree deduplication and metadata-only unregistering.
- Read-only repository/worktree status with dirty-state, upstream, ahead/behind and fast-forward-ancestry inspection.
- A deterministic synchronization preview that labels branches in-sync, push candidates, verified fast-forward candidates, paused states, review-required states or skips.
- A guarded single-worktree synchronization coordinator with explicit upstream refresh, normal non-force push, fast-forward-only update and per-branch cross-process locks.
- A SQLite-backed bulk-operation journal that persists selected batch items, preview snapshots and per-item outcomes before and after Git work.
- Selected bulk push/fast-forward execution with stable ordering, isolated results, cooperative cancellation and preview identity checks.
- A separate selected bulk-fetch-only path that refreshes configured remote-tracking refs without pushing or changing checked-out files; dirty worktrees are allowed.
- Conservative restart recovery that waits for the matching branch lock to become free, then marks unfinished work as interrupted for manual review rather than replaying it.

Registration and discovery do not rewrite repository contents. Discovery is user-invoked, bounded, skips symlinks and stops descending when it finds a repository. Status reads only locally cached upstream refs. Synchronization is a separate explicit operation: it refreshes only the selected branch's configured upstream, then revalidates the worktree and preview while holding a branch lock. A normal push sends the reviewed commit without force; a remote race is rejected by Git. A remote update uses fast-forward-only semantics. Dirty, diverged, detached, locked, missing-upstream and stale-preview states are refused or require review. Bulk batches are persisted in a separate SQLite journal beside the registry database. If a process stops after an item enters the running state, recovery will not retry it automatically; it waits until the branch lock is available and marks the item for review.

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

This is a core library foundation, not yet the finished desktop application. Worktree creation requires an existing parent directory and never uses an existing destination path. Bulk sync and fetch-only orchestration now exist in the core, but the complete safe-bulk milestone remains open pending exact-checkout and Windows validation. Branch inventory v1 is read-only and local/cached-ref based; it is not live remote discovery. Event-driven background sync, live remote-branch change inspection, reviewed creation of local worktrees from remote-tracking refs, the remaining branch/worktree lifecycle workflow, desktop UI and Windows installation remain future milestones.
