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
- [ ] **Branch/worktree management:** Discover remote/local branches; create missing worktrees; report current branch, path and tracking state; identify new, deleted and renamed remote branches; make potentially destructive cleanup review-only. Cached local/remote branch inventory and read-only advertised-branch inspection are implemented. Reviewed creation from an exact cached remote-tracking ref is implemented and covered by 12 Git-backed tests. User-reported Windows validation after the test-only path-assertion correction: focused creation suite **12 passed in 94.57s**; both remote suites **22 passed, 5 subtests passed in 143.89s**; full suite **121 passed, 1 skipped, 9 subtests passed in 427.99s**; `compileall -q src tests` completed successfully. The only skip is the existing Windows directory-symlink privilege limitation (`WinError 1314`). Read-only lifecycle review reporting has been implemented and exported, with six Git-backed tests; final Windows validation remains pending after correction of the permission-test mock. No cleanup/delete/prune behavior is implemented; deletion/pruning stay out of scope.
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
- [ ] Branch/worktree management — read-only inventory is implemented in `WorktreeManager.inventory_branches()`, covering local and cached remote refs, upstreams, worktree paths, unattached local branches and symbolic remote HEAD metadata. `RemoteBranchInspector` compares successful live advertisements with cached refs without mutation. `RemoteWorktreeCoordinator` previews and creates a local worktree from the exact cached remote-tracking object ID, sets its upstream and verifies the path, branch, HEAD and upstream. Its failure type reports partial state and does not automatically clean it up. The remote-worktree slice has passed user-reported Windows validation: 12 focused tests; 22 combined remote tests / 5 subtests; and the full suite at 121 passed / 1 environment-limited skip / 9 subtests, with `compileall` successful. Cleanup review remains review-only and no deletion/pruning is in scope.

- [ ] Read-only lifecycle review projection — implemented in `src/git_branch_manager/lifecycle_review.py`, exported from the package, with six focused Git-backed tests. In the byte-verified Linux snapshot, all six tests passed and source/test compilation succeeded. Full package suite and Windows validation of this slice remain outstanding; no cleanup/delete/prune operations were added.

## Current Checkpoint

- Repository: **harinandan31415-hub/Git-Branch-Manager**.
- Active branch: **development**; preserve `main` as the read-only conversation-archive branch.
- Latest code/test commit: **ec06e032e68f7d21e143821433e7304cac3ac01c621c2364648c97f9609e7329** (`test: avoid recursive stat mock in lifecycle permission test [skip ci]`). Documentation commits will follow on `development`.
- Lifecycle review implementation: `553113dc099a81f09a5fe52769cb83545ce1c62cf4fd5c55df1ab67d2657610a`; original test implementation: `e725f4362f2a6ad17f6789e8ac3d1a08319277f1279983a5b19cdd5898e684ab`; public API export: `34317236cfdfb9ecd3f4d24d684fb567b57b987edf71b3dd8622a19d2d2c0480`.
- Prior Windows path assertion correction: `1c301b3f0db2726a4dd6e57cdc4378c11271f256b3bd13d262ccaee45aa35f58`. The user's rerun found a recursion bug in its permission-test mock: `Path.samefile()` calls `Path.stat()`, which the mock had patched and then called `samefile()` again.
- Latest user-reported Windows results against the prior test commit:
  - Focused lifecycle tests: **5 passed, 1 failed in 18.94s**.
  - Full suite: **126 passed, 1 failed, 1 skipped, 9 subtests passed in 551.34s**.
  - `python -m compileall -q src tests`: succeeded.
  - The sole skip remains `tests/test_registry.py:114`, because Windows denied directory-symlink creation with `WinError 1314`.
- Test-only correction in `ec06e032e68f7d21e143821433e7304cac3ac01c621c2364648c97f9609e7329`: compute filesystem-identity matches with `Path.samefile()` **before** patching `Path.stat()`; inside the mock compare precomputed normalized absolute path keys using `os.path.normcase(os.path.abspath(os.fspath(path)))`. The exception-path `samefile()` assertion remains outside the patch context. Verified GitHub test blob: `61d5f9de478b606ec7aeb1c303ba2d20a70ee73f1d6dd4fcb768d9a1f56aeb6a`.
- No production source changed for either Windows path correction. The latest test correction has **not yet been rerun**. Keep lifecycle review pending Windows validation.
- The earlier remote-worktree Windows validation (121 passed, 1 environment-limited skip, 9 subtests) applies only to that preceding feature, not lifecycle review.
- `main` HEAD remains **46bf6a6229d3171943f8e913aea9b216ad2886558502ed16f5db823dfceb4586**. No open PRs were found at the last live check. GitHub Actions remains unavailable due to the user's exhausted usage limit; no workflows are to be triggered.

## Next Action

1. In GitHub Desktop, select **Git Branch Manager**, confirm branch **development**, click **Fetch origin**, then **Pull origin**.
2. Run the focused test first:
   ```powershell
   .\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest -q tests/test_lifecycle_review.py
   ```
3. Only if the focused test passes, run the full suite:
   ```powershell
   .\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest -q
   ```
4. Run compilation:
   ```powershell
   .\.venv\Scripts\python.exe -m compileall -q src tests
   ```
5. Record the exact outputs. Do not mark lifecycle review Windows-validated until these checks pass. Keep the overall goal ACTIVE; no cleanup/delete/prune operations are allowed. Do not trigger GitHub Actions while usage is exhausted.
