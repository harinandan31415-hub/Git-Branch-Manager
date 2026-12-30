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
- [x] **Safe bulk operations:** Provide previewable status/sync plans and selected/all-eligible fetch, safe fast-forward and normal push operations across registered repositories and branches. Selected APIs remain supported. Every preview item receives a deterministic per-branch disposition (not-selected, skipped, needs-review, not-started, succeeded, or failed), an attempted marker and a reason; the full preview and item outcomes are persisted in SQLite. All-eligible sync executes only clean, commit-bound PUSH or verified FAST_FORWARD entries. All-eligible fetch may refresh remote-tracking refs on dirty worktrees but skips detached, bare, locked, prunable and missing-upstream entries. Commit-bound local/upstream HEAD approval, stable registration identity, per-branch locks, normal non-force push, ff-only, cancellation and conservative recovery are preserved. Git-backed integration tests cover a mixed multi-repository push/fast-forward batch and dirty fetch with a missing-upstream branch. Hosted validation passed on run #18, head 3429281dcf4c70b01c77181afa8e6fc34161d1e75b3a64728e8dbf3ef348f552: all six Ubuntu/Windows and Python 3.11/3.12/3.13 jobs passed, each running 150 tests. The tested source, test and workflow file blobs match development HEAD 58b50ba4805c034e832bf5a47fed10ca10a043e1b2e7e0d619faef5a19ce91e1. Never force-push, silently overwrite uncommitted work or overwrite remote commits.
- [x] **Useful status and diagnostics:** Report dirty/clean state, ahead/behind counts, divergence, actual unresolved conflicts, stale/orphaned worktrees, missing remotes and actionable error reasons. Implemented through the immutable `RepositoryDiagnosticsService` and public diagnostic/report types: reports include aggregate health (`HEALTHY`, `NEEDS_ATTENTION`, `BLOCKED`, `UNAVAILABLE`), severity/code counts, stable machine-readable findings and safe next steps. The implementation reuses one cached `BranchInventory` per repository, distinguishes no upstream/configured remote/cached tracking-ref/resolution states, and separates ordinary history divergence from actual unmerged index entries. Default collection is offline and read-only; live remote findings require a separately completed explicit inspection. Hosted validation: Tests run #31, ID `52762122640`, exact head `cdd5eb4ef006223e8f420c1e1bfd099fa284c0c30d9df5ae2fb52cf53181df56`; all six Ubuntu/Windows × Python 3.11/3.12/3.13 jobs passed, each running 161 tests and `python -m compileall -q src tests` successfully.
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

- **Hosted GitHub Actions:** Standing authorization is granted for all future project validation cycles, including hosted Windows/Linux jobs. No per-run authorization is required. Keep the SHA-256 Git initialization step before checkout and bind every result to its exact head SHA and job outcomes. Run #18 validated bulk operations; run #19 validated the diagnostics design documentation only.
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
- [x] Safe bulk operations — selected and all-eligible sync/fetch orchestration, typed preview safety facts, full-preview per-item reporting, SQLite journaling, cancellation and durable attempt tracking are implemented. Real Git-backed integration tests cover multi-repository push plus fast-forward and dirty fetch plus missing-upstream skip. Hosted workflow run #18 passed 150 tests in each of six jobs (Ubuntu and Windows, Python 3.11/3.12/3.13). The temporary validation PR was closed without merging. The workflow SHA-256 Git initialization step fixes checkout of this repository's 64-character object IDs.
- [x] Branch/worktree management — cached inventory, live advertised-branch comparison, reviewed exact-OID remote worktree creation and read-only lifecycle review are implemented. Latest full Windows suite: 127 passed, 1 environment-limited skip, 9 subtests; compileall succeeded. No deletion/pruning API is present.
- [x] Read-only lifecycle review projection — implemented in `src/git_branch_manager/lifecycle_review.py`, publicly exported, with six focused Git-backed tests. User-reported Windows focused result: **6 passed in 16.00s**; full suite: **127 passed, 1 skipped, 9 subtests passed in 497.33s**. Compileall succeeded. The skip is the existing directory-symlink permission limitation (`WinError 1314`).

## Current Checkpoint

- Repository: **harinandan31415-hub/Git-Branch-Manager**.
- Active branch: **development**; preserve `main` as the read-only conversation-archive branch.
- Latest bulk-operation source/test checkpoint: implementation commit **4eb7d3702d89718cea9365a55e554dbd09bfb6be36f7bd0eef9df16d0d382c7f**, selected-journal assertion update **57605ae61bc34965b91ea4a2f2e00467a6311b9d322f4844933bfce444298c0c**, and Git-backed integration tests **58b50ba4805c034e832bf5a47fed10ca10a043e1b2e7e0d619faef5a19ce91e1**. Latest development HEAD is the integration-test commit above.
- Current read-only archive branch `main` HEAD: **b966e1ee58947f6ed7b882506c72b153b0e45ba4b3da2bf0d66c3d562e573743**. It remains the conversation-archive branch; no project implementation or context changes were made to `main`.
- Branch/worktree management is complete against its current scope: cached inventory, remote advertised-head review, reviewed exact-cached-OID worktree creation and non-mutating lifecycle review. Cleanup remains review-only; no prune/delete API exists.
- Hosted validation run #18 (52756271730) passed on exact PR head **3429281dcf4c70b01c77181afa8e6fc34161d1e75b3a64728e8dbf3ef348f552**: all six matrix jobs (Ubuntu and Windows, Python 3.11/3.12/3.13) succeeded, each running **150 tests**. The source, test and workflow blob SHAs were verified identical between that validation branch and development HEAD **58b50ba4805c034e832bf5a47fed10ca10a043e1b2e7e0d619faef5a19ce91e1**. The workflow runs package installation and the full unittest suite; it does not separately run compileall.
- Commit-bound synchronization approval code and tests are committed on `development`:
  - Status/preview commit IDs: `f2d2c1c756b7c09c49c03ab047f7b210f3466c213c65a9f85cb381fcb281745b`.
  - SyncCoordinator exact-pair validation: `f03e1a7332834575164b77fca049d832c5778f9b11e4d6c3864c5564906e89db`, with exact branch/upstream identity tightening: `2ab88ec185266272ede805c5d522dfff51658964a700a361d306f5adc42a7770`.
  - Bulk journal and dispatch binding: `9257e7e9be149a6783b267ffd2604eae31a8651ec1167625ffae7c5c53ad411c`, corrected so fetch-only does not receive sync-only commit arguments and the sync path does: `04860779a51cffb8ea002b710b6aa44a023d92e4a5ae862791d40b04ada2b98f`.
  - Stale local/upstream regression tests and exact status-preview tests: `fd0cac5f413a460444f8d4cff4117e86c44cef2020126ebe9b12135309235411`, `ee3111df2fbce9b20a3e03594f50b51728c532e972bcbf183bcb71e890e9753b`; bulk identity propagation and journal assertions: `1b0453cbdd2953c56fbbc6867ac8613c2ed33699b4109908ddade25e648b0d82`, `710be1bbcfd6524c098a58f99ad4492adac0afd1d4412313f39c3a48614f6501`.
  - Architecture contract update: `230f36df1b679cfa945a7ade3f9a121eaebf7bad416abe85f263f8c3ae268698`.
- New safety property: approval is bound to both the previewed local HEAD and cached upstream commit ID, not just branch/upstream names or the action label. Execution rejects either ID changing before fetch or after fetch; push names the previewed local commit explicitly, and fast-forward uses the previewed upstream commit only. The normal non-force push and `--ff-only` protections remain.
- Regression scenarios include local HEAD movement after preview; remote branch rewind where the plan would still classify as PUSH; status/plan preserving exact IDs; bulk execution passing both IDs; and journaling both IDs.
- Commit-bound and repository-registration-bound approval checks were validated at `8f6fd95`; recovery registration identity was validated at `b1547c4`; structured recovery reporting and its additional regressions are now validated at `b8190b1` (executed from checkout tip `6219a39`). Do not attribute hosted CI success to these commits: no workflow runs or combined status checks were returned for the tested checkout.
- Temporary validation PR **#1** was closed unmerged after hosted workflow run #18 succeeded. No product PR is open. The temporary branch ci/bulk-orchestration-validation remains as a non-product validation branch because the available GitHub integration has no branch-delete action. FileSystem MCP remains prohibited and unused.
- Overall goal remains ACTIVE. Safe bulk operations are complete for the current core-engine scope; useful diagnostics, event-driven local/remote processing, desktop UI, Windows installation and release readiness remain incomplete.

## Next Action

Advance the next core-engine milestone: **Useful status and diagnostics**.

1. Review the existing status planner, lifecycle review, remote-branch inspector and worktree inventory together; avoid duplicating their Git queries or inventing a second repository model.
2. Define one typed diagnostic/report model for dirty/clean state, ahead/behind and divergence, missing/unavailable upstreams, stale or missing worktrees, detached/locked/prunable worktrees and inspection errors.
3. Preserve non-mutating status collection and cached-ref semantics. Any live remote inspection must remain an explicit separate operation; do not add polling or automatic cleanup.
4. Add deterministic Git-backed tests for mixed healthy/unhealthy repositories, stale registrations, missing remotes, inaccessible worktrees and actionable user-facing reasons.
5. Validate focused tests and the full six-job hosted matrix only with explicit authorization for that validation cycle.

Keep the overall goal ACTIVE. Preserve main as the read-only archive branch and do not use FileSystem MCP.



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


## Progress note — Useful status and diagnostics design — 2026-12-30

- Reviewed the existing status service/planner, cached branch inventory, lifecycle review, remote-branch inspection, exports and related Git-backed tests at development source checkpoint `58b50ba4805c034e832bf5a47fed10ca10a043e1b2e7e0d619faef5a19ce91e1`.
- Identified the main diagnostic gap: status, lifecycle and remote-branch findings currently live in separate projections; a failed upstream resolution can also collapse into the same `upstream=None` state as an unconfigured branch.
- Recorded an implementation contract in `docs/ARCHITECTURE.md` for a unified immutable diagnostics report, precise upstream availability classification, reuse of one inventory snapshot, explicit-only live remote findings, deterministic health/severity mapping and mixed Git-backed safety tests.
- This is a documentation/design-only checkpoint. No application source or tests changed, and no diagnostics tests were run. The **Useful status and diagnostics** Definition of Done item remains unchecked; the overall goal remains ACTIVE.


## Standing validation authorization — 2026-12-30

The user has authorized using GitHub Actions whenever needed for this project, including future Windows/Linux hosted validation. Do not request fresh permission for each run. Use the existing six-job matrix when appropriate, preserve SHA-256 checkout setup, and report exact run IDs, head SHAs, and per-job test conclusions. Historical entries describing earlier Actions restrictions are records of what was true at those times; this standing authorization supersedes them.


## Progress note — unified repository diagnostics implemented and validated — 2026-12-30

- Implementation was developed on `development` in the diagnostics source/test commits culminating in `530aa1244abcc07524d0d1fd8a513bf98631642ec70221d6bdd3be6fe35659bf` and the follow-up `cdd5eb4ef006223e8f420c1e1bfd099fa284c0c30d9df5ae2fb52cf53181df56`.
- Public API: `RepositoryDiagnosticsService.collect()`, `RepositoryDiagnosticReport`, `RepositoryDiagnostic`, `DiagnosticCode`, `DiagnosticSeverity` and `RepositoryHealth`.
- Status collection preserves configured remote/upstream refs, exact local/upstream object IDs, ahead/behind, and typed upstream availability. It performs one branch/worktree inventory per repository; the same inventory supplies lifecycle review. A dedicated inventory-aware reinspection path is used by guarded sync operations.
- Diagnostics classify dirty state, divergence, local-ahead and safe-fast-forward states, missing upstream/remotes/tracking refs, status errors, missing/non-directory/prunable/locked/detached/bare worktrees, unattached local branches and explicit remote-inspection findings. A true merge conflict is detected only from Git's unmerged porcelain/index states and reported as `WORKTREE_CONFLICTED` with ERROR severity; divergence alone is never labelled a conflict.
- Default diagnostics does not fetch, push, pull, prune, run `ls-remote` or alter refs, worktrees, index or files. Live remote findings can only be supplied as completed explicit-inspection results.
- GitHub Actions Tests run #31 (run ID `52762122640`, event `push`, head `cdd5eb4ef006223e8f420c1e1bfd099fa284c0c30d9df5ae2fb52cf53181df56`) completed successfully. All six Ubuntu/Windows and Python 3.11/3.12/3.13 jobs passed; each ran **161 tests**, and each ran `python -m compileall -q src tests` successfully. The workflow now permanently includes this compile step and retains SHA-256 Git initialization before checkout.
- The standing user authorization to use GitHub Actions for future project validation remains in force; no per-run authorization is needed.
- **Overall goal remains ACTIVE.** The diagnostics milestone is complete; configurable synchronization modes, event-driven local/remote detection, conflict/concurrency recovery, desktop UI, Windows integration and release readiness remain open.

