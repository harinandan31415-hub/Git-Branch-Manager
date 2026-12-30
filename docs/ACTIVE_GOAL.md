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
- [ ] **Safe bulk operations:** Provide previewable fetch, status, safe update and push operations across selected/all repositories and branches, with per-branch results. The selected push/fast-forward + fetch-only + SQLite journal/recovery slice is implemented. Commit-bound approvals bind local HEAD and cached upstream commit IDs; repository-registration approvals bind stable registration IDs; recovery additionally verifies the checked-out branch. Structured `recover_interrupted_report()` exposes five explicit outcomes (`marked-interrupted`, `lock-busy`, `registration-mismatch`, `branch-mismatch`, `inspection-failed`), per-outcome counts, recovered/unresolved item views and human-readable reasons, while preserving the legacy tuple API. Finalization errors are checked against durable journal state. **Windows validation passed on the latest `development` checkout `6219a390b5aa8fffd69a450a9883fd48f193e3d1a3a7c676d62713f45953d265` (source/test changes through `b8190b1`): focused bulk tests 24 passed in 3.28s; full suite 141 passed, 1 environment-limited skip, 9 subtests passed in 483.99s; compileall succeeded.** The skip is `tests/test_registry.py:114` (`WinError 1314` directory-symlink privilege). Hosted CI remains unverified. Still outstanding: explicit selected/all-eligible operation orchestration, complete per-branch skipped/attempted/result reporting and end-to-end validation. Never force-push, silently overwrite uncommitted work or overwrite remote commits.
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
- [ ] Safe bulk operations — the initial selected push/fast-forward, fetch-only, SQLite journal and conservative recovery slice is implemented. Commit-bound and registration-bound approvals plus recovery registration/branch checks are Windows-validated. Structured recovery reporting is now Windows-validated at source/test checkpoint `b8190b1`, exercised from `development` tip `6219a39`: focused bulk tests **24 passed in 3.28s**; full suite **141 passed, 1 skipped, 9 subtests passed in 483.99s**; `compileall -q src tests` succeeded. The sole skip is the existing Windows directory-symlink privilege limitation (`WinError 1314`). Next, finish explicit selected/all-eligible fetch and safe-sync orchestration with reasoned per-branch skipped/attempted/success/failure/not-started results, deterministic preview binding, journaling and cancellation. Keep this milestone open until broader integration and Windows tests pass.
- [x] Branch/worktree management — cached inventory, live advertised-branch comparison, reviewed exact-OID remote worktree creation and read-only lifecycle review are implemented. Latest full Windows suite: 127 passed, 1 environment-limited skip, 9 subtests; compileall succeeded. No deletion/pruning API is present.
- [x] Read-only lifecycle review projection — implemented in `src/git_branch_manager/lifecycle_review.py`, publicly exported, with six focused Git-backed tests. User-reported Windows focused result: **6 passed in 16.00s**; full suite: **127 passed, 1 skipped, 9 subtests passed in 497.33s**. Compileall succeeded. The skip is the existing directory-symlink permission limitation (`WinError 1314`).

## Current Checkpoint

- Repository: **harinandan31415-hub/Git-Branch-Manager**.
- Active branch: **development**; preserve `main` as the read-only conversation-archive branch.
- Latest Windows-validated source/test checkpoint: **b8190b11c367bd9976f5011e6814b2bb0175d23854ac103e92b28d7b0f1f7b1d** (recovery-report source/tests); validated from exact `development` checkout **6219a390b5aa8fffd69a450a9883fd48f193e3d1a3a7c676d62713f45953d265**, whose final commit only updated project documentation.
- Current read-only archive branch `main` HEAD: **1ffa5fc8ba3ebe2c2308669d7f6d17d4760ba8c0027f5d6460687dd66fcf89b4**. It advanced through archive uploads; no project implementation or context changes were made to `main`.
- Branch/worktree management is complete against its current scope: cached inventory, remote advertised-head review, reviewed exact-cached-OID worktree creation and non-mutating lifecycle review. Cleanup remains review-only; no prune/delete API exists.
- Latest user-reported Windows validation was run against exact `development` checkout tip `6219a390b5aa8fffd69a450a9883fd48f193e3d1a3a7c676d62713f45953d265` (latest source/test changes are through `b8190b1`): focused `tests/test_bulk_sync.py` **24 passed in 3.28s**; full suite **141 passed, 1 skipped, 9 subtests passed in 483.99s**; `python -m compileall -q src tests` completed successfully. The only skip is `tests/test_registry.py:114`, where Windows denied directory-symlink creation with `WinError 1314`. This validates the structured recovery report, registration/branch identity checks, legacy wrapper, and ambiguous finalization/readback regression cases.
- Commit-bound synchronization approval code and tests are committed on `development`:
  - Status/preview commit IDs: `f2d2c1c756b7c09c49c03ab047f7b210f3466c213c65a9f85cb381fcb281745b`.
  - SyncCoordinator exact-pair validation: `f03e1a7332834575164b77fca049d832c5778f9b11e4d6c3864c5564906e89db`, with exact branch/upstream identity tightening: `2ab88ec185266272ede805c5d522dfff51658964a700a361d306f5adc42a7770`.
  - Bulk journal and dispatch binding: `9257e7e9be149a6783b267ffd2604eae31a8651ec1167625ffae7c5c53ad411c`, corrected so fetch-only does not receive sync-only commit arguments and the sync path does: `04860779a51cffb8ea002b710b6aa44a023d92e4a5ae862791d40b04ada2b98f`.
  - Stale local/upstream regression tests and exact status-preview tests: `fd0cac5f413a460444f8d4cff4117e86c44cef2020126ebe9b12135309235411`, `ee3111df2fbce9b20a3e03594f50b51728c532e972bcbf183bcb71e890e9753b`; bulk identity propagation and journal assertions: `1b0453cbdd2953c56fbbc6867ac8613c2ed33699b4109908ddade25e648b0d82`, `710be1bbcfd6524c098a58f99ad4492adac0afd1d4412313f39c3a48614f6501`.
  - Architecture contract update: `230f36df1b679cfa945a7ade3f9a121eaebf7bad416abe85f263f8c3ae268698`.
- New safety property: approval is bound to both the previewed local HEAD and cached upstream commit ID, not just branch/upstream names or the action label. Execution rejects either ID changing before fetch or after fetch; push names the previewed local commit explicitly, and fast-forward uses the previewed upstream commit only. The normal non-force push and `--ff-only` protections remain.
- Regression scenarios include local HEAD movement after preview; remote branch rewind where the plan would still classify as PUSH; status/plan preserving exact IDs; bulk execution passing both IDs; and journaling both IDs.
- Commit-bound and repository-registration-bound approval checks were validated at `8f6fd95`; recovery registration identity was validated at `b1547c4`; structured recovery reporting and its additional regressions are now validated at `b8190b1` (executed from checkout tip `6219a39`). Do not attribute hosted CI success to these commits: no workflow runs or combined status checks were returned for the tested checkout.
- Live PR check at the latest verification: **0 open PRs**. For checkout `6219a39`, GitHub returned **0 push workflow runs and 0 combined status checks**; hosted CI is unverified, not passing. GitHub Actions usage remains exhausted; do not trigger or rerun workflows. FileSystem MCP remains prohibited and unused.
- Overall goal remains ACTIVE; full bulk-sync coverage, event-driven local/remote processing, desktop UI, Windows installation and release readiness remain incomplete.

## Next Action

Complete the broader bulk-operation orchestration, reusing the existing SyncPlanner, SyncCoordinator, BulkSyncCoordinator and SQLite journal rather than building another Git engine.

1. Inspect current implementations and tests at the latest branch tip before editing. Preserve exact repository/branch/commit approval binding, clean-worktree requirements for writes, dirty-worktree fetch-only support, per-branch locking, normal push only, --ff-only, no automatic conflict resolution and no replay during recovery.
2. Add an explicit all-eligible fetch path: process every registered worktree with a configured, resolvable upstream; report branches that are skipped because they are detached, missing an upstream, unregistered, locked, prunable or otherwise unsafe. Fetch may refresh remote-tracking refs on dirty worktrees but must never change checked-out files.
3. Add an explicit all-eligible safe-sync path: select only preview items classified as PUSH or verified FAST_FORWARD. Leave PAUSE, REVIEW, SKIP, dirty and divergent worktrees untouched, with a concrete reason for each skip. Do not turn “all” into implicit permission to perform unsafe operations.
4. Provide one deterministic per-branch report covering skipped, attempted, succeeded, failed, needs-review and not-started/cancelled items. Persist operation and per-item outcomes in the journal, retaining the existing preview snapshot and identity tokens. Keep selected-item APIs backward-compatible where practical.
5. Add Git-backed tests for mixed multi-repository/multi-branch batches, missing upstreams, dirty fetch-only worktrees, stale previews, push and fast-forward safety, divergent histories, per-branch failures, cancellation and journal consistency. Ensure one failed branch does not prevent safe independent branches from being processed.
6. Validate focused tests, the full suite and compilation locally, then obtain Windows validation before marking this slice complete.

Keep the overall goal ACTIVE and the Safe Bulk Operations criterion unchecked until its full selected/all-eligible scope is implemented and validated. Preserve `main`; do not trigger hosted GitHub Actions while usage remains exhausted; do not use FileSystem MCP.

## Resume verification — 2026-12-30

- Live repository verification: `harinandan31415-hub/Git-Branch-Manager`; implementation branch `development`; live tip `f3659a571a58f1ac384eb858c2c166bdaa5e8d27ccb216db931d8815a4bb8bd1`.
- The latest application source/test checkpoint remains `b8190b11c367bd9976f5011e6814b2bb0175d23854ac103e92b28d7b0f1f7b1d`. GitHub compare confirms the two commits after it changed only `docs/ACTIVE_GOAL.md` and `docs/SESSION_HANDOFF.md`; no source or test file changed after the user-reported Windows validation at checkout `6219a390b5aa8fffd69a450a9883fd48f193e3d1a3a7c676d62713f45953d265`.
- Current read-only archive branch `main` tip: `2cf4e10138373663d25265630bc46b0c77f86765f4876e35e2e916f04441a9cf`. Its archive folder was re-enumerated; files `Git Branch Manager 0.md` through `Git Branch Manager 11.md` are present. No project changes were made to `main`.
- Pull requests: none found. For `development` tip `f3659a5`, combined statuses returned zero checks and push-event Actions runs returned zero runs. Hosted CI is unverified, not passing.
- Existing Windows validation remains the recorded evidence: focused bulk tests 24 passed; full suite 141 passed, 1 environment-limited skip, 9 subtests passed; compileall succeeded. The skip is `tests/test_registry.py:114` due Windows `WinError 1314` directory-symlink privilege.
- This resume was a read-only source review plus project-context maintenance. No application source or test files were changed. Safe Bulk Operations remains ACTIVE and incomplete.

## Bulk orchestration contract refinement — 2026-12-30

- Reviewed the live `bulk.py`, `sync.py`, `status.py`, `journal.py`, `__init__.py`, bulk tests and architecture contract on `development`.
- Added a precise architecture contract for selected and all-eligible operations: safe sync eligibility; dirty fetch-only eligibility; one deterministic result per preview item; explicit not-selected/skipped/needs-review/not-started/succeeded/failed dispositions; durable attempt markers; complete preview journaling; batch-state aggregation; and mixed-batch Git-backed regression coverage.
- This is a documentation/design checkpoint only. No application source or tests changed. The Safe bulk operations Definition of Done item remains unchecked; implementation and focused/full validation are still required.
- Execution environment check: Python 3.13.5, Git 2.47.3 and pytest 9.0.2 are available. A fresh `git ls-remote` attempt still fails because this container cannot resolve `github.com`; therefore no exact checkout or test run was available. Do not commit unvalidated code.
- Preserve `main`; do not trigger GitHub Actions while the usage restriction remains active and do not use FileSystem MCP.

## Latest verified checkpoint — 2026-12-30 (selected/all-branch bulk continuation)

- Repository: `harinandan31415-hub/Git-Branch-Manager`.
- Implementation branch: `development`; verified starting HEAD for this review: `f8b5e74d064175e7816b47f298f6154935621bce3f3e23181de8941caf5ec833`.
- `main` remains read-only and contains the conversation archive; verified HEAD: `2cf4e10138373663d25265630bc46b0c77f86765f4876e35e2e916f04441a9cf`.
- Comparing the last source/test commit `b8190b11c367bd9976f5011e6814b2bb0175d23854ac103e92b28d7b0f1f7b1d` with the starting `development` HEAD shows eight later commits touching only `docs/ACTIVE_GOAL.md`, `docs/ARCHITECTURE.md` and `docs/SESSION_HANDOFF.md`. No source or test files changed after that code checkpoint.
- Pull requests: **0**. For the starting HEAD, push-event Actions runs: **0**; combined status checks: **0**. Hosted CI is unverified, not passing. The recorded Actions-usage restriction remains in effect; no workflows were triggered.
- The prior user-reported Windows validation remains relevant to the unchanged source/test tree: focused `tests/test_bulk_sync.py` **24 passed**; full suite **141 passed, 1 skipped, 9 subtests passed**; `compileall -q src tests` succeeded. These results were reported for checkout `6219a390b5aa8fffd69a450a9883fd48f193e3d1a3a7c676d62713f45953d265`, with source/test changes through `b8190b1`. The one skip was the existing Windows directory-symlink privilege limitation (`WinError 1314`). No tests were run in this review.
- Static source review reconfirmed the outstanding bulk gap:
  - `bulk.py` exposes selected-only `execute()` and `fetch_only()`; it has no all-eligible entry points and no result object for every preview item. The journal batch is built only from selected items. `BulkSyncResult.attempted` currently counts returned operation-result objects rather than reading the durable start marker.
  - `journal.py` has no `SKIPPED` or `NOT_SELECTED` item states, and its batch aggregation does not yet implement the documented complete-preview outcomes.
  - `WorktreeInfo` carries typed `bare`, `detached`, `locked_reason` and `prunable_reason` facts, and `WorktreeStatus` carries `error`; `SyncPlanItem` currently drops those facts. The planner must propagate sufficient typed safety/inspection metadata so all-fetch eligibility never depends on parsing human-readable reason strings.
- The documented next slice remains: propagate typed worktree/inspection facts into the preview; add a single per-preview item-result/disposition model; retain selected APIs while adding `execute_all_eligible()` and `fetch_all_eligible()`; persist every preview item, including skipped/not-selected outcomes; extend deterministic journal aggregation; then add the documented mixed-repository Git-backed regression matrix.
- Execution blocker remains: the available container cannot resolve `github.com` (`git ls-remote` fails with DNS resolution error), and there is no mounted exact checkout or verified source snapshot. GitHub Actions are restricted, and FileSystem MCP remains prohibited by project instructions. No source changes were made because this environment cannot meaningfully validate them.
- Overall goal remains **ACTIVE**; **Safe bulk operations** remains incomplete. Next action: restore an approved exact, runnable checkout or source-validation route, then implement and test the selected/all-eligible vertical slice. Preserve `main` and do not trigger hosted Actions.

## CI availability probe — 2026-12-30

- Rechecked the enabled `Tests` workflow (`.github/workflows/tests.yml`, workflow ID `473216959`).
- Existing run #10, attempt 2 (`52704260829`), targeted obsolete commit `f5fd41eb263d36eee87b7dbe321d941094d1d8788f2c7d9846acb61272c21c30`. GitHub allocated hosted jobs, including Windows Server 2025, but checkout failed because that commit SHA was no longer fetchable from the remote `development` branch. Python setup and test steps were skipped in the Windows job; all six matrix jobs concluded failure at checkout. This is not an application test failure and is not a passing CI result.
- Current `development` HEAD `21c9ed479195d8ea77c3d98d549e9a99a7fa2dfee320adff197383032a607c9a` has no push-event workflow runs or combined status checks. The container's `git ls-remote` still fails with DNS resolution for `github.com`.
- Runner allocation is demonstrably working, but the run does not establish that the Actions usage allowance is restored. No workflow was triggered in this resume. Keep the recorded no-trigger restriction until the user explicitly confirms the allowance is available.
- The GitHub archive index and new transcript `Git Branch Manager 12.md` were re-enumerated on `main`; the transcript confirms the same bulk-orchestration objective and the incomplete checkout attempt. `main` remains read-only.
- No source or test files changed. Safe Bulk Operations remains ACTIVE and unchecked. Do not publish code changes until an exact runnable validation route is restored.
