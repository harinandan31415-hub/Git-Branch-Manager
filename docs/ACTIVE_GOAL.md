# Active Goal — Git Branch Manager

## Status

ACTIVE

## Objective

Build a reliable Windows desktop application that manages multiple GitHub repositories and branch worktrees, and safely synchronizes local and remote changes in both directions through event-driven automation while keeping GitHub Desktop as the user's primary Git interface.

## Definition of Done

- [ ] **Architecture and product contract:** Document and validate the component boundaries, supported Git/worktree model, per-branch automation modes, event-delivery model, security boundaries and failure behaviour before they become hard-to-change implementation assumptions.
- [x] **Repository onboarding core:** Register existing local repositories without replacing them, explicitly discover repositories under a configured Projects root, deduplicate linked worktrees by shared Git common directory, and remove registrations without deleting any repository/worktree files. Desktop onboarding UI and health monitoring remain part of the separate desktop milestone.
- [x] **Read-only status and sync preview:** Enumerate registered worktrees; report dirty state, upstream and local ahead/behind counts; verify fast-forward ancestry; and create a deterministic non-mutating preview. The service uses cached refs only and does not fetch, push, pull or edit worktree state.
- [x] **Single-worktree guarded sync execution:** Explicitly refresh one configured upstream, revalidate the approved action under a cross-process branch lock, push the reviewed commit normally or fast-forward with `--ff-only`, and refuse unsafe/stale states. This does not complete bulk synchronization.
- [ ] **Branch/worktree management:** Discover remote/local branches; create missing worktrees; report current branch, path and tracking state; identify new, deleted and renamed remote branches; make potentially destructive cleanup review-only.
- [ ] **Safe bulk operations:** Provide previewable fetch, status, safe update and push operations across selected/all repositories and branches, with per-branch results. Never force-push, silently overwrite uncommitted work or overwrite remote commits.
- [ ] **Useful status and diagnostics:** Report dirty/clean state, ahead/behind counts, divergence, conflicts, stale/orphaned worktrees, missing remotes and actionable error reasons.
- [ ] **Configurable synchronization modes:** Support manual mode, push-after-manual-commit mode and full-auto mode. Full-auto must batch distinct changed files using configurable quiet/debounce periods and thresholds before creating a commit and pushing; it must not commit each raw filesystem notification independently.
- [ ] **Event-driven local detection:** Use filesystem notifications and Git commit events/hooks. Normal operation must not continuously or recursively scan all project files. Exclusions, duplicate-event handling, self-event suppression and watcher-overflow recovery must be tested.
- [ ] **Event-driven remote detection:** Receive GitHub branch/commit events through a secure authenticated notification path (for example, a webhook relay), validate and deduplicate deliveries, persist/retry queued events across offline periods, and update only affected branches. No continuous GitHub polling.
- [ ] **Conflict and concurrency safety:** Use per-repository/branch operation locks; fast-forward only when preconditions are satisfied; preserve divergent/local work; pause and explain conflicts rather than resolving them automatically; provide a reliable resume path.
- [ ] **Desktop experience:** Deliver a usable dashboard for repository/worktree status, operation previews, synchronization controls, settings, activity and notifications. Keep normal Git work compatible with GitHub Desktop; the user must not need to operate the Git CLI.
- [ ] **Windows integration:** Provide a repeatable PowerShell-based install/upgrade/uninstall and startup integration, with clear prerequisites and no secrets embedded in scripts or configuration.
- [ ] **Quality and release readiness:** Add automated unit and integration tests, isolated test repositories/remotes and CI. Validate critical flows on Windows with Git for Windows and GitHub Desktop. Document installation, recovery, limitations and troubleshooting. A feature is complete only when its relevant tests and safety cases pass.

## Constraints and Non-goals

- Python is the main application language; PowerShell is the Windows integration/bootstrap layer.
- GitHub Desktop remains the primary Git interface. Git operations may run internally; the user should not need to type commands.
- Use Git worktrees where they are appropriate; do not create redundant full clones for every branch by default.
- Never lose or silently replace local work; never force-push; never auto-resolve conflicts; never auto-delete local worktrees or folders because a remote branch disappeared.
- Do not continuously scan directories or poll GitHub during normal operation. Event-driven notification is the requirement; bounded recovery reconciliation is allowed after restart, reconnect or event overflow.
- Do not store credentials in source control or plaintext configuration.
- Do not trade test coverage, security, correctness, recovery or maintainability for speed.
- Initial release is Windows-first. GitLab/other hosting providers, AI conflict resolution, a general plugin marketplace and other speculative extensions are outside the required first release unless explicitly promoted later.
- UI toolkit, webhook-relay hosting, exact batching defaults and other implementation choices remain open until validated.

## Validation

- Unit tests cover command construction/validation, parsing, path handling, batching/debounce, event deduplication, lock behaviour, state transitions and conflict decisions.
- Integration tests use temporary local repositories and bare remotes to exercise branch/worktree creation, fetch, fast-forward, push, divergence, dirty worktrees, deleted branches, interrupted operations and recovery.
- Event tests demonstrate that local edits are noticed without periodic full-tree scans; overflow/restart/reconnect recovery is bounded and does not lose pending work.
- Remote-event tests cover signature/authentication failure, duplicate and out-of-order deliveries, retry, offline queue persistence and targeted branch reconciliation without polling.
- Safety tests prove that uncommitted work and divergent remote/local commits are preserved and that no code path force-pushes, resets or automatically deletes user data.
- Windows end-to-end validation covers installation, startup, notifications and GitHub Desktop opening/recognition of managed worktrees.
- CI results must be tied to the exact commit under review. Report unrun or platform-specific checks as unverified, not passed.

## Progress

- [x] Uploaded product brief inspected and consolidated into this repository's project direction.
- [x] Existing GitHub repository inspected; initial branch and pull-request state verified.
- [x] Dedicated `development` branch established without changing `main`.
- [ ] Architecture and safety contract refined into an implementation-ready design.
- [x] First Git/worktree foundation implemented and tested locally: 31 unit/integration tests passed on Python 3.13.5 + Git 2.47.3; package wheel built.
- [x] SQLite repository registry core implemented and tested: explicit registration, persistence, linked-worktree deduplication, bounded discovery, symlink avoidance and metadata-only unregister. Total local suite at that earlier checkpoint: 45 passing tests with ResourceWarning treated as an error; package wheel rebuilt.
- [ ] Safe bulk operations — first vertical slice implemented: durable SQLite batch/item journal, selected push/fast-forward execution, a separate fetch-only batch path and conservative interruption recovery. An isolated reconstructed Linux harness ran 96 tests, but the copied file blob SHAs were not verified against the branch; treat this as diagnostic evidence, not authoritative full-suite validation. The broader milestone remains open pending exact-checkout validation, Windows validation and remaining bulk coverage.
- [ ] Branch/worktree management — first read-only inventory slice implemented in `WorktreeManager.inventory_branches()`: local and cached remote refs, upstreams, exact local worktree paths, unattached local branches and separate symbolic remote HEAD metadata. Four focused Git-backed scenarios passed in an isolated Linux harness; full-suite, exact-checkout and Windows validation remain outstanding. Live remote change detection, explicit reviewed worktree creation and cleanup review remain.

## Current Checkpoint

- Repository: **harinandan31415-hub/Git-Branch-Manager**
- Active branch: **development**; preserve **main**.
- Live code checkpoint: **940bedfc095067986d0aadbc7c3a66b38946857c7ee45f52295758c47188dafa** (`feat: add read-only local and remote branch inventory [skip ci]`).
- Previous documentation checkpoint: **9b585c82935e53f6e8f7e3da7685b972197526989b93877d35decb7e63161edf**. The implementation commit is a direct child of that checkpoint.
- Added `WorktreeManager.inventory_branches()` and exported the inventory dataclasses: `LocalBranchInfo`, `RemoteBranchInfo`, `SymbolicRemoteHead`, and `BranchInventory`.
- The inventory reads local refs and cached remote-tracking refs only; it maps local branches to exact worktree paths, reports unattached local branches, and keeps symbolic remote HEAD pointers separate. It performs no fetch, network query, pruning or worktree mutation.
- Added four Git-backed tests for checked-out/unattached branches, slash-containing branch names, multiple remotes, upstream tracking, symbolic remote HEAD, offline inventory/ref immutability and detached/locked worktrees.
- Focused validation: all four scenarios passed in an isolated Linux harness using temporary repositories. The changed source, package export and test blobs were independently verified byte-for-byte against the committed GitHub blob SHA-256 values. The harness used a compatible adapter and is not the full project suite.
- Exact local checkout, complete unit/integration suite, compileall, wheel build and Windows validation remain outstanding because the local filesystem bridge is unavailable. Do not treat the focused harness as full-suite validation.
- At the live GitHub check for this code commit: `main` remained unchanged at **de8f3d7e**; no open PRs, combined status checks or push workflow runs were found. No Actions workflow was triggered.

## Next Action

When the local Windows filesystem bridge is available, update the `development` checkout to **940bedfc095067986d0aadbc7c3a66b38946857c7ee45f52295758c47188dafa**, confirm the clean working tree and exact HEAD, then run the full unit/integration suite, `compileall` and package build. Record the actual outcomes and fix any failures before proceeding. Next implement explicit, read-only remote advertised-head inspection as a separate operation (no implicit fetch or prune), comparing the server's advertised branch heads with cached remote-tracking refs and classifying new, updated and disappeared refs for review only. Add tests for remote offline/authentication failures and unchanged local refs. Continue to keep all deletion, pruning, retargeting and cleanup review-only. Keep GitHub Actions disabled while usage is exhausted.

## Change History

- 2026-12-29 — Initial project goal created from the uploaded Git Branch Manager brief. Established Python core + PowerShell Windows integration, GitHub Desktop-first operation, event-driven bidirectional synchronization and explicit safety/test requirements.
- 2026-12-29 — Verified the goal/context bootstrap on `development` at `c1a8931dc429ca64482f99b958c8772a2107286e1ba63494f3e72e6617f02813`; implementation remains the next milestone.

- 2026-12-29 — Committed the first Python Git/worktree foundation at `6b4ad5d67108c7e1eac40fab09936db9c413d0fff13ec80fe4dba67cc005019f`: 31 local tests pass and the package wheel builds. Added Linux/Windows × Python 3.11–3.13 CI; first hosted run failed before steps started because no runner was assigned, so hosted validation is still blocked.

- 2026-12-29 — Committed the SQLite registry and bounded discovery at `39a9149151a2f729f609de0b4e2790c93764503956130c61063317989a959251`. Five changed files were fetched back and their Git blob SHAs matched the intended local content. The 45-test suite and package build passed locally. CI run `52564204385` was queued when checked.

- 2026-12-29 — Follow-up CI run `52564204385` for registry commit `39a9149` also failed before any steps ran; all six matrix jobs show `runner_id=0`. Recorded as a hosted-runner blocker, not a code-test result. Local validation remains 45/45 passing.


- 2026-12-29 — Added read-only repository/worktree status and deterministic synchronization previews at code checkpoint `20c0fb1e77872c8758bbc18cf5a8e83fb5ee0333be835f0737773a93c0d9ebff`. 12 targeted Git-backed tests passed locally; the status layer only reads cached upstream refs and never fetches or mutates Git state. Hosted Actions were intentionally skipped because usage is exhausted.


## Latest progress — 2026-12-29

- Added `BulkSyncCoordinator` in `src/git_branch_manager/bulk.py`. It builds deterministic previews from one cached status snapshot, requires explicit selection, rejects non-executable or duplicate entries, and delegates selected push/fast-forward operations to the guarded single-worktree coordinator.
- Bulk outcomes are isolated per worktree. Failed results and unexpected per-item exceptions do not abort later entries. Cooperative cancellation is checked only between worktrees, and the result lists work not started.
- Added focused orchestration tests in `tests/test_bulk_sync.py` for selection validation, preview wiring, deterministic order, partial failures, unexpected errors, cancellation and empty selection.
- Validation status: tests were added but not executed in this environment. No GitHub Actions run was triggered; Windows validation remains unverified.
- Scope limitation: this slice has no durable operation journal/restart resumption and no separately selectable bulk-fetch-only action. The broader safe-bulk-operations criterion therefore remains unchecked.


- 2026-12-29 — Tightened bulk preview binding: selected operations now pass their expected branch and upstream into `SyncCoordinator.execute`; branch/upstream changes since preview are rejected. Added regression tests for mismatched preview identities. Latest code checkpoint: `f56d6f9885252986ed7ff7361e3d916b6c604ac2537c7dfcb850ab57a72171c3`. Tests remain unexecuted in this environment.

- 2026-12-29 — Added the first durable bulk-operation journal and bulk-fetch-only implementation at 5ddaa2d148ac45864c1fde9c22b5f5971367a172a0feb254492d4015af07f661. Added journal, bulk orchestration and real-remote regression tests; validation remains outstanding. Current tree verified at a39b893396823e78a226a6994851f2c7f811c618540e7a4efbe7a82c80201e51. No Actions run was triggered.

- 2026-12-29 — Documentation-only follow-ups after the a39b893 code checkpoint update README, active goal and session handoff for the journal/fetch-only milestone. Verify the live development ref rather than assuming a context-file commit is the current HEAD.

- 2026-12-29 — Fixed malformed linked-worktree grouping expressions in `RepositoryRegistry.discover` at code checkpoint `b8ce396f39c556cd3b1fb022f7ccfd16909a0d2cf5dd1d2f14796efca9b1fe27`; strengthened the linked-worktree path assertion. A reconstructed Linux harness ran 96 tests and `compileall` passed, but blob SHA parity was not verified, so exact-checkout validation remains pending.

- 2026-12-29 — Resumed from GitHub and verified live HEAD 651d3525 (documentation-only parent b8ce396f); main unchanged, no open PRs or HEAD CI runs. Inspected WorktreeManager and tests, then scoped a read-only branch inventory as the first branch/worktree lifecycle slice. Local filesystem bridge unavailable; no code tests or Windows checks were run in this session.

- 2026-12-29 — Added the branch/worktree lifecycle design contract and refreshed the live checkpoint to 64c1e14; code remains unchanged at b8ce396f. Exact local validation remains blocked by the unavailable filesystem bridge.

- 2026-12-29 — Added Branch Inventory v1 on development at 940bedfc095067986d0aadbc7c3a66b38946857c7ee45f52295758c47188dafa. Four focused real-Git Linux harness scenarios passed; changed source/export/test blobs match GitHub blob SHA-256. Complete suite, package build, exact Windows checkout and Windows validation remain outstanding.
