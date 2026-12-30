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
- [x] **Branch/worktree management:** Discover local and cached remote branches; report full refs, commit IDs, upstreams and exact worktree paths; separately inspect advertised remote heads; surface new/updated/no-longer-advertised branches and cautious possible-rename hints; preview and create a worktree from an exact cached remote-tracking object ID; and report prunable, missing, non-directory, detached, locked and unattached-branch states for review. No automatic cleanup/delete/prune behavior exists. Windows validation on 2026-12-30: lifecycle-review tests **6 passed in 16.00s**; full suite **127 passed, 1 skipped, 9 subtests passed in 497.33s**; `python -m compileall -q src tests` succeeded. The sole skip is `tests/test_registry.py:114`, where Windows denied directory-symlink creation with `WinError 1314`.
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

## Session Continuity and Tool Availability

### Conversation archive reference

- On every resume, re-enumerate `main/Our Chats on this project/` to notice newly uploaded material.
- Use `00_ALL_PROMPTS_MASTER_INDEX.md` as the compact navigation/index and `Git Branch Manager 0.md` as the primary source for the original requirements, preferences and foundational design decisions.
- Later `Git Branch Manager N.md` transcripts are mainly continuation prompts/checkpoints. They do not all need to be read in full on every resume. Consult a specific later transcript when the index, a gap in current project records or an unresolved historical detail makes it relevant; inspect new additions to determine whether they contain a substantive decision.
- Current user instructions, live GitHub state, source code, `AI_CONTEXT.md`, this goal and `docs/SESSION_HANDOFF.md` remain the operational source of truth. Use archived conversations to clarify intent and decision history.
- Distinguish the user's decisions from assistant suggestions. A suggestion is not a requirement unless it was accepted or incorporated into current project documentation/code.
- Treat `main` as a read-only archive branch. Do not commit project changes there or merge it into `development` merely to read the archive.

### Tool and execution restrictions

- **GitHub Actions usage is exhausted.** Do not trigger, rerun or deliberately queue hosted workflows until the user explicitly confirms that usage is available again. Keep workflow configuration intact and use `[skip ci]` on commit messages while this restriction remains in force. Report hosted CI as unavailable/unverified.
- **FileSystem MCP is a custom MCP still in development and is not ready to use. Do not call it or rely on it** for repository access, local editing, checkout inspection or test execution unless the user later explicitly confirms that it is ready.
- Use connected GitHub capabilities for live repository inspection and permitted GitHub updates. Run tests/builds only through a separate supported execution route with an exact checkout or a byte-verified source snapshot.
- If no reliable local execution route is available, do not claim tests, compilation, packaging or Windows checks passed. Keep related criteria open and defer code changes that cannot be meaningfully validated; documentation-only updates and read-only code review may continue.
- An empty Actions/status result is not a passing CI run.

## Validation

- Unit tests cover command construction/validation, parsing, path handling, batching/debounce, event deduplication, lock behaviour, state transitions and conflict decisions.
- Integration tests use temporary local repositories and bare remotes to exercise branch/worktree creation, fetch, fast-forward, push, divergence, dirty worktrees, deleted branches, interrupted operations and recovery.
- Event tests demonstrate that local edits are noticed without periodic full-tree scans; overflow/restart/reconnect recovery is bounded and does not lose pending work.
- Remote-event tests cover signature/authentication failure, duplicate and out-of-order deliveries, retry, offline queue persistence and targeted branch reconciliation without polling.
- Safety tests prove that uncommitted work and divergent remote/local commits are preserved and that no code path force-pushes, resets or automatically deletes user data.
- Windows end-to-end validation covers installation, startup, notifications and GitHub Desktop opening/recognition of managed worktrees.
- CI results must be tied to the exact commit SHA under review. Report unrun or platform-specific checks as unverified, not passed.

## Progress

- [x] Uploaded product brief inspected and consolidated into this repository's project direction.
- [x] Existing GitHub repository inspected; initial branch and pull-request state verified.
- [x] Dedicated `development` branch established without changing project files on `main`.
- [x] Project archive reference reviewed: `00_ALL_PROMPTS_MASTER_INDEX.md` and `Git Branch Manager 0.md` are the primary historical references; later numbered chats are continuation prompts and are consulted selectively.
- [ ] Architecture and safety contract refined into an implementation-ready design.
- [x] First Git/worktree foundation implemented and tested locally: 31 unit/integration tests passed on Python 3.13.5 + Git 2.47.3; package wheel built.
- [x] SQLite repository registry core implemented and tested: explicit registration, persistence, linked-worktree deduplication, bounded discovery, symlink avoidance and metadata-only unregister. Total local suite at that earlier checkpoint: 45 passing tests with ResourceWarning treated as an error; package wheel rebuilt.
- [ ] Safe bulk operations — first vertical slice implemented: durable SQLite batch/item journal, selected push/fast-forward execution, separate fetch-only batch path and conservative interruption recovery. User-reported Windows validation has passed; the broader milestone remains open for stronger end-to-end coverage, multi-repository selection/diagnostics and full release validation.
- [x] Branch/worktree management — cached inventory, live advertised-branch comparison, reviewed exact-OID remote worktree creation and read-only lifecycle review are implemented. Latest full Windows suite: 127 passed, 1 environment-limited skip, 9 subtests; compileall succeeded. No deletion/pruning API is present.
- [x] Read-only lifecycle review projection — implemented in `src/git_branch_manager/lifecycle_review.py`, publicly exported, with six focused Git-backed tests. User-reported Windows focused result: **6 passed in 16.00s**; full suite: **127 passed, 1 skipped, 9 subtests passed in 497.33s**. Compileall succeeded. The skip is the existing directory-symlink permission limitation (`WinError 1314`).

## Current Checkpoint

- Repository: **harinandan31415-hub/Git-Branch-Manager**.
- Active branch: **development**; preserve `main` as the read-only conversation-archive branch.
- Latest verified `development` HEAD: **d3497d2d3d9ae07976b4f0ea436ee7e081f7f30abc83ceb81ed1d8acc433b3f1**.
- Latest verified `main` HEAD: **46bf6a6229d3171943f8e913aea9b216ad2886558502ed16f5db823dfceb4586**; unchanged.
- Branch/worktree management is now complete against its current scope: inventory, remote advertised-head review, exact-cached-OID worktree creation, and non-mutating lifecycle review. Cleanup remains review-only; no prune/delete API exists.
- Latest user-reported Windows validation against `development` HEAD `d3497d2...`:
  - `pytest -q tests/test_lifecycle_review.py`: **6 passed in 16.00s**.
  - `pytest -q`: **127 passed, 1 skipped, 9 subtests passed in 497.33s**.
  - `python -m compileall -q src tests`: succeeded.
  - The only skip is `tests/test_registry.py:114`: Windows denied directory-symlink creation with `WinError 1314`. No test failures remain in this run.
- The recursion fix in test-only commit `ec06e032e68f7d21e143821433e7304cac3ac01c621c2364648c97f9609e7329` precomputes normalized path identity before patching `Path.stat()`; it does not call `samefile()` inside the patched method.
- No open PRs were found. The last checked combined status and push-workflow results for `d3497d2...` were empty; that is not hosted CI evidence. GitHub Actions usage remains exhausted; do not trigger or rerun workflows.
- New safety-audit finding for the next slice: `SyncCoordinator.execute()` rechecks that the refreshed plan still says PUSH or FAST_FORWARD, and the bulk API binds branch/upstream names, but `SyncPlanItem` currently does not carry the exact local HEAD and upstream object IDs. Therefore, an approved action can remain the same after either side advances, allowing execution to target a newer commit than the one shown in the original preview. Harden the approval contract by capturing both commit IDs in the read-only status/plan, requiring them for push/fast-forward execution, comparing them before and after the explicit fetch, and passing them through bulk execution. Do not implement a test-only weakening or accept action-name equality as sufficient.
- Overall goal remains ACTIVE; bulk-sync expansion, event-driven local/remote processing, desktop UI, Windows installation and release readiness remain incomplete.

## Next Action

Implement **commit-bound synchronization approvals**:
1. Add local HEAD and cached upstream HEAD object IDs to `WorktreeStatus` and immutable `SyncPlanItem`.
2. Require callers to pass the exact previewed IDs to `SyncCoordinator.execute()`; reject a moved local HEAD or a changed upstream tip before performing push/fast-forward.
3. After the one-branch fetch, reject if the advertised tracking ref advanced beyond the previewed upstream commit, even when the action classification remains unchanged.
4. Carry both identities through `BulkSyncCoordinator` and the SQLite operation journal.
5. Add Git-backed tests for a local commit added after preview, a cached remote commit changed after preview, and a remote tip that advances during execution. Preserve normal non-force push and fast-forward-only behaviour.
6. Keep the test suite green; request the user's Windows rerun for the focused sync/bulk tests and full suite. Do not trigger GitHub Actions while usage is exhausted.

