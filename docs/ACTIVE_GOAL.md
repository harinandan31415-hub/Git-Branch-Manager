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
- [ ] **Branch/worktree management:** Discover remote/local branches; create missing worktrees; report current branch, path and tracking state; identify new, deleted and renamed remote branches; make potentially destructive cleanup review-only. Cached local/remote branch inventory and read-only advertised-branch inspection are implemented. Reviewed creation from an exact cached remote-tracking ref is now implemented at source commit `f54ceaa8f9eeb6fda16583fe760ab74614a774cda08b2b1ae837f4a7c83726bc`, exported at `37805bb24141d790e0500f216893eb3a50225329d0836964af165874e2ab8b62`, and covered by 12 Git-backed tests finalized at `d96b9d3c2ed1ae8c6146360a32cc8161c76e71af17b6d069d4750e0b53e72105`. The isolated focused snapshot, after the Windows path-assertion correction, has 22 passing tests / 5 passing subtests across inspection and creation; `compileall` passed. The first Windows run found one test-only failure: the assertion compared an un-resolved 8.3 path spelling with the coordinator's intentionally resolved parent path. The expectation was corrected in test commit `83899510aac6900a92d7b405a98740d38217ce14cc31dd88743b08654c1e57b0`; Windows rerun and full-suite validation are pending. Cleanup/lifecycle review remains unimplemented and deletion/pruning are out of scope.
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
- [ ] Safe bulk operations — first vertical slice implemented: durable SQLite batch/item journal, selected push/fast-forward execution, a separate fetch-only batch path and conservative interruption recovery. User-reported Windows validation after the path-test fixes: 99 passed, 1 skipped (directory symlink test unavailable because Windows returned `WinError 1314` for the test account). The full broader milestone remains open pending Windows end-to-end validation and remaining bulk coverage.
- [ ] Branch/worktree management — read-only inventory is implemented in `WorktreeManager.inventory_branches()`, covering local and cached remote refs, upstreams, worktree paths, unattached local branches and symbolic remote HEAD metadata. `RemoteBranchInspector` compares successful live advertisements with cached refs without mutation. The separate `RemoteWorktreeCoordinator` previews and creates a local worktree from the exact cached remote-tracking object ID, sets its upstream and verifies the path, branch, HEAD and upstream. Its failure type reports partial state and does not automatically clean it up. The new creation slice is tested in an isolated, byte-verified snapshot; Windows validation is the current gate. Cleanup remains review-only and no deletion/pruning is in scope.

## Current Checkpoint

- Repository: **harinandan31415-hub/Git-Branch-Manager**
- Active working branch: **development**. **main** remains the read-only conversation-archive branch.
- Branch policy: work on `development` and preserve `main` as the read-only conversation archive. Verify the live development HEAD from GitHub on every resume; this document records the latest code checkpoint, not a permanently pinned branch HEAD.
- Latest test correction checkpoint: **83899510aac6900a92d7b405a98740d38217ce14cc31dd88743b08654c1e57b0** (`test: fix indentation in Windows path assertion comment [skip ci]`). The remote-worktree implementation itself remains unchanged from source commit `f54ceaa8f9eeb6fda16583fe760ab74614a774cda08b2b1ae837f4a7c83726bc`.
- Latest implementation: `RemoteWorktreeCoordinator` in `src/git_branch_manager/remote_worktrees.py` (source commit **f54ceaa8f9eeb6fda16583fe760ab74614a774cda08b2b1ae837f4a7c83726bc**), package exports in **37805bb24141d790e0500f216893eb3a50225329d0836964af165874e2ab8b62**, and 12 focused Git-backed tests, with the final Windows-path assertion correction in **83899510aac6900a92d7b405a98740d38217ce14cc31dd88743b08654c1e57b0**. The prior read-only remote inspection remains at `4e0367e4e330284fa6d40d935ee8478adee762e7a755fcc675e486129ae57f37`; Branch Inventory v1 remains at `940bedfc095067986d0aadbc7c3a66b38946857c7ee45f52295758c47188dafa`.
- Isolated local validation for the latest remote-branch slices: `python -W error::ResourceWarning -m pytest -q tests/test_remote_worktrees.py` — **12 passed in 2.92s**; both remote suites — **22 passed, 5 subtests passed in 4.28s**; `python -m compileall -q git_branch_manager tests` succeeded. The final test file's Git SHA-256 blob (`6d01ebe0a7edafd9d7d46da332e2e2f339667f3fc6eac97ed59fb59beadeca35`) matches the locally validated bytes. The isolated harness is not a complete project checkout. The snapshot includes byte-verified `git.py`, `worktrees.py`, `remote_branches.py` and `tests/helpers.py`, but uses a minimal package-export shim rather than the full package tree. Therefore this is focused feature validation, not a full project suite or complete package-import validation. Windows rerun and the full suite for this new slice remain pending. The first Windows attempt reported 11 passed / 1 failed in the focused suite and 21 passed / 1 failed / 5 subtests in the combined remote suites. The sole failure was the test's path-string expectation: preview stores `candidate.parent.resolve() / candidate.name`, while the assertion compared with `(self.parent / ...).absolute()`. The test now asserts against `self.parent.resolve() / ...`; production source was not changed. No full-suite or compileall output was supplied for that attempt.
- `python -m compileall -q git_branch_manager tests` passed for that isolated snapshot. This is not a full-project compile result.
- Latest user-reported Windows validation for the previous remote-inspection code (before the remote-worktree creation slice): focused suite **10 passed, 5 subtests passed in 33.01s**; full suite **109 passed, 1 skipped, 9 subtests passed in 362.58s**; compilation completed successfully. The single skip is `tests/test_registry.py:114`, where directory-symlink creation is unavailable to the Windows account (`WinError 1314`). These results do not validate the newly added remote-worktree creation code.
- `main` archive HEAD: **bdccde84da83e4d16dd2fd9ad67ee3cc5b44ce575fb9431fc09729325daa12fa**. The nine archive files remain there; no generated build/cache artifacts remain.
- No open pull requests were found. No push workflow run was returned for the new commit. GitHub Actions usage remains exhausted; do not trigger or rerun workflows.
- FileSystem MCP remains unavailable by explicit project instruction and has not been used.

## Next Action

The next validation gate is the newly added remote-tracking branch → local branch/worktree creation slice.

1. In GitHub Desktop, select **Git Branch Manager**, confirm branch **development**, click **Fetch origin**, then **Pull origin**. Confirm the pulled history includes the corrected test commit `83899510`.
2. Run the focused creation tests:
   ```powershell
   .\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest -q tests/test_remote_worktrees.py
   ```
3. Run both remote-branch suites together:
   ```powershell
   .\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest -q tests/test_remote_branches.py tests/test_remote_worktrees.py
   ```
4. Run the full suite:
   ```powershell
   .\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest -q
   ```
5. Run compilation:
   ```powershell
   .\.venv\Scripts\python.exe -m compileall -q src tests
   ```
6. Report the exact output from each command. Do not trigger GitHub Actions while usage is exhausted. Do not infer that the prior 109-pass Windows run validated this new code.

The creation API must remain review-driven: use the exact cached object ID from the immutable preview, revalidate before mutation, set and verify the upstream, and preserve any partial state if a later step fails. Do not add fetch, prune, cleanup or automatic deletion.

The overall project goal remains ACTIVE.
 
## Change History

- 2026-12-30 — Corrected a Windows-only path-spelling assertion in `tests/test_remote_worktrees.py`. The coordinator intentionally resolves the existing destination parent, normalizing Windows 8.3 aliases; the test now expects `self.parent.resolve() / ...`. Test-only commit `71b31dc54e74f265c71961c4aa180f02d9f8cba59d8ddd36807b90761da0c7e5`, followed by comment-indentation cleanup `83899510aac6900a92d7b405a98740d38217ce14cc31dd88743b08654c1e57b0`. Isolated focused creation suite: 12 passed; combined remote suites: 22 passed / 5 subtests; compileall passed. The user should rerun these checks and the full suite on Windows.

- 2026-12-30 — Implemented reviewed remote-tracking branch/worktree creation on `development`: source commit `f54ceaa8f9eeb6fda16583fe760ab74614a774cda08b2b1ae837f4a7c83726bc`, package exports commit `37805bb24141d790e0500f216893eb3a50225329d0836964af165874e2ab8b62`, final test-file alignment commit `d96b9d3c2ed1ae8c6146360a32cc8161c76e71af17b6d069d4750e0b53e72105`. The 12 new Git-backed tests and the 10 existing remote-inspection tests pass in an isolated byte-verified snapshot: 22 passed, 5 subtests passed in 4.56s; compileall passed. This is not full-project or Windows validation. Next: run the focused creation tests, both remote suites, full suite and compileall on the user's Windows checkout.

- 2026-12-30 — User-reported Windows validation completed for read-only remote advertised-branch inspection: focused suite 10 passed / 5 subtests passed in 33.01s; full suite 109 passed, 1 skipped / 9 subtests passed in 362.58s; compileall succeeded. The only skip is Windows directory-symlink privilege (`WinError 1314`). Hosted Actions were not run and remain unavailable. Next: reviewed remote-tracking branch/worktree creation with immutable preview, stale-state rejection, upstream verification and no destructive cleanup.

- 2026-12-30 — Implemented read-only advertised remote-branch inspection on development at 4e0367e4e330284fa6d40d935ee8478adee762e7a755fcc675e486129ae57f37. Added RemoteBranchInspector, strict atomic ls-remote parsing, unchanged/new/updated/no-longer-advertised classifications and unique same-tip rename hints. Ten focused local Git-backed tests passed in an isolated snapshot; Windows and full-project validation are pending. GitHub Actions not triggered. Next: run the focused and full suites on Windows before implementing reviewed remote-tracking worktree creation.

- 2026-12-30 — Reconciled live repository state after archive upload cleanup: development is at f5fd41eb263d36eee87b7dbe321d941094d1d8788f2c7d9846acb61272c21c30; the temporary archive add/remove commits did not change source. main is at bdccde84da83e4d16dd2fd9ad67ee3cc5b44ce575fb9431fc09729325daa12fa after removing 32 accidental generated artifacts and correcting archive metadata. Windows suite remains 99 passed, 1 environment-limited skip, 4 subtests passed; hosted CI remains unavailable/unverified. Next: read-only remote advertised-branch inspection.

- 2026-12-30 — Windows local validation of the test-only fix commit `522d6bf2bd66ee66633a29e51954a2e906e444d1714e56daef6838379d65bc47`: focused regressions 2/2 passed; complete suite 99 passed and 1 skipped because Windows denied directory-symlink creation (`WinError 1314`); `compileall` succeeded; sdist and wheel built successfully. Both test fixes use filesystem identity comparisons for Windows short/long path aliases. No application source changed in the fix commits. GitHub Actions not run; no PR open. Next: implement the separately documented read-only remote advertised-branch inspection.

- 2026-12-30 — User refined the archive workflow: use `00_ALL_PROMPTS_MASTER_INDEX.md` and `Git Branch Manager 0.md` as the primary historical references; later numbered chats are mainly continuation prompts and should be consulted selectively rather than all read in full on every resume. This supersedes the earlier instruction to read every numbered transcript in full and the earlier misclassification of the master index.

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
