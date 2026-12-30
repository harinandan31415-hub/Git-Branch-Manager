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
- [ ] Safe bulk operations — first vertical slice implemented: durable SQLite batch/item journal, selected push/fast-forward execution, a separate fetch-only batch path and conservative interruption recovery. An isolated reconstructed Linux harness ran 96 tests, but copied file blob SHAs were not verified against the branch; treat this as diagnostic evidence, not authoritative full-suite validation. The broader milestone remains open pending exact-checkout validation, Windows validation and remaining bulk coverage.
- [ ] Branch/worktree management — first read-only inventory slice implemented in `WorktreeManager.inventory_branches()`: local and cached remote refs, upstreams, exact local worktree paths, unattached local branches and separate symbolic remote HEAD metadata. Four focused Git-backed scenarios passed in an isolated Linux harness; full-suite, exact-checkout and Windows validation remain outstanding. Live remote change detection, explicit reviewed worktree creation and cleanup review remain.

## Current Checkpoint

- Repository: **harinandan31415-hub/Git-Branch-Manager**
- Active working branch: **development**; preserve **main** as the read-only conversation-archive branch.
- Live `development` HEAD before the current archive-rule refinements: **f976a6265b5c19a656db5e2ebd79c6038f3725795ad52a161f67225ae237619c**; the current session's follow-up commits are documentation-only.
- Latest code checkpoint: **940bedfc095067986d0aadbc7c3a66b38946857c7ee45f52295758c47188dafa** (`feat: add read-only local and remote branch inventory [skip ci]`).
- `main` is currently at **b0604a4fbac142f615b6e4b372d683ddd35a22d4e524636ffbb7c5c50e369d08** and contains the read-only `Our Chats on this project/` archive. Do not edit or merge it.
- The Branch Inventory v1 implementation adds `WorktreeManager.inventory_branches()` and exports `LocalBranchInfo`, `RemoteBranchInfo`, `SymbolicRemoteHead` and `BranchInventory`. Inventory reads local refs and cached remote-tracking refs only; it maps local branches to exact worktree paths and reports unattached branches and symbolic remote HEAD metadata. It performs no fetch, network query, pruning or worktree mutation.
- Four focused Git-backed inventory scenarios passed in an isolated Linux harness. The changed source, package export and test blobs were independently verified against GitHub blob SHA-256 values. This harness did not run the complete project suite.
- The previous 96-test Linux harness was a manually reconstructed workspace whose source/test blob parity was not verified; it remains supplementary diagnostic evidence only.
- Exact-checkout full-suite, `compileall`, package-build and Windows validation remain outstanding. The FileSystem MCP cannot be used for these tasks because it is a custom in-development MCP and is not ready.
- GitHub Actions usage is exhausted. No workflow was triggered in this session. The live pull-request search returned no open PRs; the combined status endpoint returned no checks and no push workflow runs were returned for the current pre-update development HEAD. These empty results are not CI passes.
- The archive-reference policy has been refined in `AI_CONTEXT.md`, this goal and the session handoff. This session made documentation-only changes; no implementation files changed.

## Next Action

First obtain a supported local execution route, separate from FileSystem MCP, for an exact `development` checkout or a byte-verified source snapshot. Confirm the checkout is clean and tied to the live branch SHA, then run the complete unit/integration suite, `compileall` and package build; record exact results and fix any failures. Do not trigger GitHub Actions while usage is exhausted, and do not use the FileSystem MCP. After the current code checkpoint is validated, implement explicit, read-only remote advertised-head inspection separately from cached branch inventory. It must classify new, changed and disappeared remote heads for review without fetching, pruning, deleting branches or retargeting local worktrees. Add tests for offline/authentication failures and unchanged local refs. Keep rename candidates heuristic/manual-review only and all deletion, pruning, retargeting and cleanup review-only. Do not make unvalidated code commits merely to move faster.

- 2026-12-30 — User refined the archive workflow: use `00_ALL_PROMPTS_MASTER_INDEX.md` and `Git Branch Manager 0.md` as the primary historical references; later numbered chats are mainly continuation prompts and should be consulted selectively rather than all read in full on every resume. This supersedes the earlier instruction to read every numbered transcript in full and the earlier misclassification of the master index.

## Change History

- 2026-12-30 — Tried to obtain an exact local `development` checkout through the supported container shell; Git could not resolve `github.com`. No local tests, compilation or package build were run. FileSystem MCP remains unavailable by explicit user instruction and GitHub Actions remains disabled while usage is exhausted.

- 2026-12-29 — Initial project goal created from the uploaded Git Branch Manager brief. Established Python core + PowerShell Windows integration, GitHub Desktop-first operation, event-driven bidirectional synchronization and explicit safety/test requirements.
- 2026-12-29 — Verified the goal/context bootstrap on `development` at `c1a8931dc429ca64482f99b958c8772a2107286e1ba63494f3e72e6617f02813`; implementation remains the next milestone.
- 2026-12-29 — Committed the first Python Git/worktree foundation at `6b4ad5d67108c7e1eac40fab09936db9c413d0fff13ec80fe4dba67cc005019f`: 31 local tests pass and the package wheel builds. Added Linux/Windows × Python 3.11–3.13 CI; first hosted run failed before steps started because no runner was assigned, so hosted validation is still blocked.
- 2026-12-29 — Committed the SQLite registry and bounded discovery at `39a9149151a2f729f609de0b4e2790c93764503956130c61063317989a959251`. Five changed files were fetched back and their Git blob SHAs matched the intended local content. The 45-test suite and package build passed locally. CI run `52564204385` was queued when checked.
- 2026-12-29 — Follow-up CI run `52564204385` for registry commit `39a9149` also failed before any steps ran; all six matrix jobs show `runner_id=0`. Recorded as a hosted-runner blocker, not a code-test result. Local validation remains 45/45 passing.
- 2026-12-29 — Added read-only repository/worktree status and deterministic synchronization previews at code checkpoint `20c0fb1e77872c8758bbc18cf5a8e83fb5ee0333be835f0737773a93c0d9ebff`. Twelve targeted Git-backed tests passed locally; the status layer only reads cached upstream refs and never fetches or mutates Git state. Hosted Actions were intentionally skipped because usage is exhausted.
- 2026-12-29 — Added `BulkSyncCoordinator` in `src/git_branch_manager/bulk.py`. It builds deterministic previews from one cached status snapshot, requires explicit selection, rejects non-executable or duplicate entries, and delegates selected push/fast-forward operations to the guarded single-worktree coordinator. Bulk outcomes are isolated per worktree; tests were added but not executed at that checkpoint. No Actions run was triggered.
- 2026-12-29 — Tightened bulk preview binding: selected operations now pass their expected branch and upstream into `SyncCoordinator.execute`; branch/upstream changes since preview are rejected. Added regression coverage. Latest code checkpoint: `f56d6f9885252986ed7ff7361e3d916b6c604ac2537c7dfcb850ab57a72171c3`.
- 2026-12-29 — Added the first durable bulk-operation journal and bulk-fetch-only implementation at `5ddaa2d148ac45864c1fde9c22b5f5971367a172a0feb254492d4015af07f661`. Added journal, bulk orchestration and real-remote regression tests; validation was outstanding. No Actions run was triggered.
- 2026-12-29 — Fixed malformed linked-worktree grouping expressions in `RepositoryRegistry.discover` at code checkpoint `b8ce396f39c556cd3b1fb022f7ccfd16909a0d2cf5dd1d2f14796efca9b1fe27`; strengthened linked-worktree path assertions. A reconstructed Linux harness ran 96 tests and `compileall` passed, but blob SHA parity was not verified, so exact-checkout validation remains pending.
- 2026-12-29 — Resumed from GitHub and verified live HEAD `651d3525` (documentation-only parent of the registry fix); `main` unchanged, no open PRs or HEAD CI runs. Inspected WorktreeManager and tests, then scoped a read-only branch inventory as the first branch/worktree lifecycle slice.
- 2026-12-29 — Added the branch/worktree lifecycle design contract and refreshed the live checkpoint to `64c1e14`; code remained unchanged at `b8ce396f`. Exact local validation remained outstanding.
- 2026-12-29 — Added Branch Inventory v1 on `development` at `940bedfc095067986d0aadbc7c3a66b38946857c7ee45f52295758c47188dafa`. Four focused real-Git Linux harness scenarios passed; changed source/export/test blobs match GitHub blob SHA-256. Complete suite, package build, exact Windows checkout and Windows validation remain outstanding.
- 2026-12-30 — User established a mandatory archive-review rule: every resumed session must re-enumerate `main/Our Chats on this project/` and read every Git Branch Manager session transcript, not just the latest one. All six transcripts currently present (`Git Branch Manager 0.md`–`5.md`) were reviewed. The generic master index is mismatched to this project and is not authoritative.
- 2026-12-30 — User confirmed GitHub Actions usage remains exhausted and clarified that FileSystem MCP is a custom MCP in development and is not ready to use. Documented that no Actions workflows may be triggered/rerun and FileSystem MCP must not be called or relied on. Local exact-checkout testing remains unverified until a separate supported execution route is available.
