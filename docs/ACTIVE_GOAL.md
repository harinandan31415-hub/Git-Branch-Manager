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
- [ ] **Safe bulk operations:** Provide previewable fetch, status, safe update and push operations across selected/all repositories and branches, with per-branch results. The selected push/fast-forward + fetch-only + SQLite journal/recovery slice is implemented. Commit-bound approvals bind local HEAD and cached upstream commit IDs; repository-registration approvals bind the stable registration ID; recovery also checks that the worktree remains on the journaled branch. New `recover_interrupted_report()` exposes per-item outcomes (`marked-interrupted`, `lock-busy`, `registration-mismatch`, `branch-mismatch`, `inspection-failed`), counts, recovered items and unresolved items while preserving the legacy tuple-returning `recover_interrupted()` API. Finalization errors trigger a durable journal reread so the report does not assume rollback. Regression tests cover every outcome and ambiguous post-commit readback. The new code/test checkpoint through `b8190b1` is committed but **awaiting focused and full Windows validation**. The previous source checkpoint `b1547c4` remains the latest Windows-validated code (full suite: 134 passed, 1 environment-limited skip, 9 subtests; compilation succeeded). Hosted Actions remain unavailable/unverified. Broader all-branch orchestration and richer operation reporting remain outstanding. Never force-push, silently overwrite uncommitted work or overwrite remote commits.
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
- [ ] Safe bulk operations — first vertical slice implemented; commit-bound and registration-bound approvals plus recovery registration/branch identity have prior Windows validation through source HEAD `b1547c4`. New structured recovery reporting is implemented on `development` through `b8190b1`: five explicit outcomes, per-outcome counts, resolved/unresolved projections, backward-compatible wrapper, registration and branch identity checks, and durable-state readback after finalization errors. Regression tests cover normal interruption, busy lock, registration mismatch, branch mismatch, registration inspection failure, journal write failure, committed transition with raised finalization, and unavailable readback. **New recovery-report changes have not yet run**; run focused/full Windows tests before treating them as validated. Keep the overall bulk milestone open for broader selected/all-branch orchestration and Windows end-to-end integration.
- [x] Branch/worktree management — cached inventory, live advertised-branch comparison, reviewed exact-OID remote worktree creation and read-only lifecycle review are implemented. Latest full Windows suite: 127 passed, 1 environment-limited skip, 9 subtests; compileall succeeded. No deletion/pruning API is present.
- [x] Read-only lifecycle review projection — implemented in `src/git_branch_manager/lifecycle_review.py`, publicly exported, with six focused Git-backed tests. User-reported Windows focused result: **6 passed in 16.00s**; full suite: **127 passed, 1 skipped, 9 subtests passed in 497.33s**. Compileall succeeded. The skip is the existing directory-symlink permission limitation (`WinError 1314`).

## Current Checkpoint

- Repository: **harinandan31415-hub/Git-Branch-Manager**.
- Active branch: **development**; preserve `main` as the read-only conversation-archive branch.
- Latest Windows-validated source-code checkpoint: **b1547c40812338519e6894179cdc6b202f7c93d2ddfcc09cae5b62c5fc423c5f**. New unvalidated recovery-report implementation/test commits: `84e09c46ec33e149236de33a69d1b90905d424c6b2a26c97c22f5b236440d82a`, `3a121ae374997842bca27b2a4a0d361cb0fbeaa4a75b80b616789268bd17130a`, and `b8190b11c367bd9976f5011e6814b2bb0175d23854ac103e92b28d7b0f1f7b1d`.
- Current read-only archive branch `main` HEAD: **1ffa5fc8ba3ebe2c2308669d7f6d17d4760ba8c0027f5d6460687dd66fcf89b4**. It advanced through archive uploads; no project implementation or context changes were made to `main`.
- Branch/worktree management is complete against its current scope: cached inventory, remote advertised-head review, reviewed exact-cached-OID worktree creation and non-mutating lifecycle review. Cleanup remains review-only; no prune/delete API exists.
- Latest user-reported Windows validation is against the exact source-code checkpoint `development` HEAD `b1547c40812338519e6894179cdc6b202f7c93d2ddfcc09cae5b62c5fc423c5f` (the later commits are documentation-only): focused `tests/test_bulk_sync.py` **17 passed in 1.33s**; full suite **134 passed, 1 skipped, 9 subtests passed in 538.99s**; `python -m compileall -q src tests` completed successfully. The sole skip is `tests/test_registry.py:114`, where Windows denied directory-symlink creation with `WinError 1314`. This run validates the recovery registration-identity guard in addition to the earlier commit-bound and repository-registration approval guards.
- Commit-bound synchronization approval code and tests are committed on `development`:
  - Status/preview commit IDs: `f2d2c1c756b7c09c49c03ab047f7b210f3466c213c65a9f85cb381fcb281745b`.
  - SyncCoordinator exact-pair validation: `f03e1a7332834575164b77fca049d832c5778f9b11e4d6c3864c5564906e89db`, with exact branch/upstream identity tightening: `2ab88ec185266272ede805c5d522dfff51658964a700a361d306f5adc42a7770`.
  - Bulk journal and dispatch binding: `9257e7e9be149a6783b267ffd2604eae31a8651ec1167625ffae7c5c53ad411c`, corrected so fetch-only does not receive sync-only commit arguments and the sync path does: `04860779a51cffb8ea002b710b6aa44a023d92e4a5ae862791d40b04ada2b98f`.
  - Stale local/upstream regression tests and exact status-preview tests: `fd0cac5f413a460444f8d4cff4117e86c44cef2020126ebe9b12135309235411`, `ee3111df2fbce9b20a3e03594f50b51728c532e972bcbf183bcb71e890e9753b`; bulk identity propagation and journal assertions: `1b0453cbdd2953c56fbbc6867ac8613c2ed33699b4109908ddade25e648b0d82`, `710be1bbcfd6524c098a58f99ad4492adac0afd1d4412313f39c3a48614f6501`.
  - Architecture contract update: `230f36df1b679cfa945a7ade3f9a121eaebf7bad416abe85f263f8c3ae268698`.
- New safety property: approval is bound to both the previewed local HEAD and cached upstream commit ID, not just branch/upstream names or the action label. Execution rejects either ID changing before fetch or after fetch; push names the previewed local commit explicitly, and fast-forward uses the previewed upstream commit only. The normal non-force push and `--ff-only` protections remain.
- Regression scenarios include local HEAD movement after preview; remote branch rewind where the plan would still classify as PUSH; status/plan preserving exact IDs; bulk execution passing both IDs; and journaling both IDs.
- Commit-bound and repository-registration-bound approval checks were validated at `8f6fd95`; the subsequent recovery registration-identity guard is now validated at `b1547c4`. Do not attribute hosted CI success to either commit: no push workflow or combined status check was returned for `b1547c4`.
- Live PR check before this code slice: **0 open PRs**. No hosted workflow is to be triggered; hosted CI for the new commits is unverified. GitHub Actions usage remains exhausted; do not trigger or rerun workflows. FileSystem MCP remains prohibited and unused.
- Overall goal remains ACTIVE; full bulk-sync coverage, event-driven local/remote processing, desktop UI, Windows installation and release readiness remain incomplete.

## Next Action

Validate the structured recovery-report implementation on Windows:

1. In GitHub Desktop, select **Git Branch Manager**, confirm **development**, click **Fetch origin**, then **Pull origin**. Confirm the latest branch commit is `b8190b1`.
2. Run the focused bulk tests:
   ```powershell
   .\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest -q tests/test_bulk_sync.py
   ```
3. If focused tests pass, run the complete suite and compile:
   ```powershell
   .\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest -q
   .\.venv\Scripts\python.exe -m compileall -q src tests
   ```
4. Check that the report distinguishes successful interruption, busy lock, registration mismatch, branch mismatch, inspection failure, and a durable interrupted state whose first readback raised. Confirm no recovery path replays Git work and that the legacy `recover_interrupted()` still returns only successfully marked items.
5. Report exact results. Do not treat empty Actions/status results as CI success.

Keep the overall goal ACTIVE and the Safe Bulk Operations criterion unchecked. Preserve `main`; do not trigger hosted GitHub Actions while usage remains exhausted; do not use FileSystem MCP.