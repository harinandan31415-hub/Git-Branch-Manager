# Architecture — Initial Decisions and Open Questions

## Product shape

Git Branch Manager is a Windows-first desktop application. Python owns application behaviour and the domain model; a thin PowerShell layer installs, configures Windows startup integration and launches the app. GitHub Desktop remains the user's primary Git UI. Git commands are invoked internally through a controlled adapter.

## Core boundaries

1. **Git adapter** — process discovery, non-interactive argument-vector execution, timeouts, structured results and typed errors. It does not decide whether an operation is safe for the user's repository.
2. **Repository registry** — explicit registration and discovery under a configured Projects root; identity/deduplication; no file replacement or implicit deletion.
3. **Worktree manager** — discover registered worktrees and create branch worktrees at verified refs/commits. It does not delete worktrees.
4. **Synchronization coordinator** — produce an operation preview, acquire a per-repository/branch lock, check preconditions, execute the safe operation, verify the resulting Git state and record an outcome.
5. **Local event service** — OS filesystem notifications and Git commit events; debounce and distinct-path batching; exclude Git internals and configured generated/temp paths; suppress self-generated events.
6. **Remote event service** — receive authenticated GitHub branch/push notifications through a reachable relay; persist, deduplicate and retry deliveries; send targeted events to the local agent over an outbound connection. The relay provider/hosting model is not selected yet.
7. **Persistence** — local SQLite is the current candidate for repository configuration, event IDs, pending jobs and activity. Store credential references, not tokens or passwords.
8. **Desktop UI/notifications** — repository/worktree health, sync mode, operation previews, paused states, event/activity history and actionable errors.
9. **PowerShell integration** — setup, prerequisites, startup registration, shortcuts, upgrades and uninstall only.

Modules depend on domain contracts, not one another's UI or infrastructure implementations. Git execution remains behind the adapter so it can be tested with temporary repositories and later replaced or instrumented without coupling the UI to subprocess details.

## First implementation slice

The first code milestone supplies:

- `GitRunner`: discovers Git, validates argument vectors, uses `shell=False`, closes stdin, disables terminal credential prompts, enforces a timeout, and returns structured output/errors.
- `WorktreeManager`: lists worktrees; adds existing local branches; creates a new branch from a start point first resolved to a commit ID.
- `RepositoryRegistry`: stores explicit registrations in SQLite, deduplicates linked worktrees by their shared Git common directory, performs bounded opt-in discovery beneath a Projects root, skips symlinks, stops traversal at repository boundaries, and unregisters only database metadata.
- Conservative preconditions: worktree destinations must not already exist; their parent must exist; destinations cannot overlap registered worktrees; a branch cannot already be checked out; a create operation cannot recreate an existing branch. Registry discovery reports inaccessible paths and limit exhaustion rather than silently claiming completeness. No automatic cleanup follows a failed worktree operation.

This is a library foundation, not yet bulk sync, event monitoring or a desktop application. Explicit discovery is not a background scan and is never run continuously.

## Synchronization policy

| State before remote update | Automatic policy |
|---|---|
| Worktree clean; remote is a descendant of local | Fast-forward only after verifying ancestry |
| Worktree has uncommitted changes | Pause; preserve the worktree |
| Local has unpublished commits and remote has no newer commits | Do not overwrite local history; push only through an explicit/eligible push policy |
| Local and remote histories diverged | Pause and explain; no automatic merge/rebase/resolution |
| Remote branch disappeared or was renamed | Mark for review; never delete the local branch/worktree/folder |
| Another operation holds the branch lock | Queue or report busy; never run overlapping mutations |

Bulk actions must expose a preview before execution and a per-branch result afterwards. Never force-push, reset, clean, discard changes or automatically delete local repository data.

## Event delivery model

- **Local → GitHub:** filesystem notifications record changed paths; a quiet/debounce window and distinct-path threshold batch changes. In manual-commit mode, observe completed commits and push only when policy preconditions are met. In full-auto mode, create a commit only after a configured batch is stable and safe, then push without force.
- **GitHub → local:** GitHub push/branch events reach a public HTTPS webhook receiver/relay. The relay verifies GitHub signatures, persists delivery IDs and payload metadata, deduplicates events, retries delivery, and forwards branch-scoped notifications to the local application through an outbound persistent connection. The local app fetches the affected branch and updates it only when its worktree is clean and fast-forward-safe.
- **Offline recovery:** relay and local queues persist pending work. On reconnect/restart, replay undelivered IDs and perform bounded reconciliation for affected repositories/branches. A watcher overflow triggers a targeted check for the impacted worktree. Normal operation does not run recursive directory scans or periodic GitHub polling.
- **Loop prevention:** identify operations initiated by the app and suppress their resulting filesystem events; ensure remote echoes are deduplicated by delivery/commit ID.

The relay transport, hosting, secret rotation, retention, resource limits and failure-mode testing remain design gates before remote event sync can be considered implemented.

## Security and reliability

- Never persist credentials in source control or plaintext configuration; prefer the operating-system credential manager or a narrowly scoped secure secret store.
- Verify webhook signatures using constant-time comparison and reject malformed/oversized payloads. Do not trust payload instructions as commands.
- Validate repository paths and Git refs at boundaries; never build shell command strings from user-controlled values.
- Use process timeouts, non-interactive execution, structured diagnostics and redaction of credential-bearing URLs.
- Use per-branch locks, durable queues, idempotency keys, retry limits/backoff and an operation journal.
- Treat partial failures as inspectable states. Do not automatically delete partial directories or attempt hidden rollback that might remove user work.
- A CI result is relevant only to the commit SHA that it tested. Windows-specific behaviour remains unverified until Windows CI and manual GitHub Desktop checks pass.

## Read-only status and synchronization preview

- `RepositoryStatusService` reads only registered repositories, enumerates each repository's Git worktrees, checks working-tree cleanliness (including untracked files), identifies the configured upstream and obtains local ahead/behind counts.
- Upstream comparisons use locally cached remote-tracking refs. Status collection does not fetch, contact GitHub, push, pull, commit, check out branches or modify files.
- When the cached upstream is ahead and the local branch is not ahead, the service verifies that local `HEAD` is an ancestor of the upstream before marking a fast-forward candidate.
- `SyncPlanner` emits a stable, immutable preview. Clean equal branches are `in-sync`; local-only commits are `push` candidates; verified upstream-only commits are `fast-forward` candidates. Dirty worktrees and diverged histories are paused. Detached, locked, prunable, missing-upstream and unreadable states require review; bare worktrees are skipped.
- Dirty worktrees remain paused even when local commits are pushable. This conservative policy avoids coupling a push to unrelated uncommitted file changes.

## Guarded single-worktree synchronization execution

`SyncCoordinator` adds explicit, one-worktree operations on top of the immutable status preview:

- `refresh_upstream(path)` resolves the path to a registered worktree and fetches only its configured upstream branch into its remote-tracking ref. It does not change the checked-out branch, index or files; it is permitted on a dirty worktree, but not on detached, locked or prunable worktrees. It is a refresh operation, not an approved push/fast-forward, so it does not require the commit-pair token used by synchronization execution.
- `RepositoryStatusService` records the worktree's full local HEAD object ID and resolves the cached upstream to one full commit object ID. Ahead/behind counts and fast-forward ancestry are computed from those exact IDs, not from moving symbolic names after the snapshot.
- `SyncPlanItem` carries both `head` and `upstream_head` along with the branch and upstream names. For a push/fast-forward selection, all four identities are part of the approval. Missing commit IDs make the item ineligible for bulk synchronization.
- `execute(path, expected_action, expected_branch, expected_upstream, expected_head, expected_upstream_head)` accepts only typed `PUSH` or `FAST_FORWARD` plus the exact identity tuple from the preview. It takes an in-process and cross-process lock keyed by the repository's common Git directory and branch.
- Before fetching, execution verifies that the checked-out branch, configured upstream, local HEAD and cached upstream commit still match the preview. It then refreshes only that upstream ref under the lock and performs the same identity checks again. A changed commit ID is rejected even when the planner would still label the action `push` or `fast-forward`.
- Push sends the exact previewed local commit SHA using a normal, non-force push to the matching remote branch. A concurrent remote update is left to Git's non-fast-forward rejection; differently named upstream branches require manual review.
- Fast-forward verifies that the exact previewed local commit is an ancestor of the exact previewed upstream commit, then uses `git merge --ff-only` against that object ID. It never creates a merge commit or resolves conflicts.
- No force-push, reset, clean, stash, checkout, automatic conflict resolution or branch/worktree deletion is used. Errors are returned as per-operation outcomes.

This is a single-worktree execution primitive, not yet the complete synchronization product. The caller/UI must show a fresh preview and explicitly approve its exact branch/upstream/commit tuple. The internal lock protects concurrent instances of this coordinator; it cannot prevent a person or another Git client from modifying the same files, so the coordinator rechecks immediately before mutation and Git's final non-force/fast-forward checks remain essential.

## Open decisions / validation required

- Minimum supported Git for Windows version and GitHub Desktop version.
- Repository registration UI/UX, stale registration health checks and database migration policy.
- Database schema/migrations and crash-recovery semantics.
- UI toolkit and app packaging/update mechanism.
- Filesystem watcher library, overflow behaviour and exclusion defaults.
- GitHub webhook relay host, outbound transport, secret provisioning, privacy/retention and cost.
- Auto-commit identity/author policy, batching defaults and branch-specific opt-in UX.
- Windows notification/startup packaging and accessibility.

These choices must be verified with focused prototypes and tests before being made hard dependencies.


## Bulk synchronization orchestration

- `BulkSyncCoordinator.preview()` collects one read-only status snapshot and delegates to the deterministic `SyncPlanner`. It does not fetch or mutate repositories.
- Execution requires the caller to pass that preview and an explicit selection. Only `PUSH` and verified `FAST_FORWARD` preview actions are accepted; review, pause, in-sync and skip entries cannot be submitted.
- Each selected push/fast-forward must include the exact `head` and `upstream_head` object IDs from its preview. The coordinator passes these with the branch and upstream names to `SyncCoordinator.execute`; selected item snapshots also persist both commit IDs in the SQLite operation journal for auditability.
- The fetch-only path is separate: it may refresh selected configured upstream refs, including for dirty worktrees, but does not require commit-pair approval and never pushes or updates checked-out files.
- Selected entries execute sequentially in preview order, regardless of UI selection order. A failed result or unexpected per-item exception is isolated; later selected worktrees still run. Cooperative cancellation is checked between worktrees and never interrupts a running Git command.
- The result reports attempted outcomes, success/failure counts and items not started after cancellation. No implicit selection of all branches occurs.


### Selected and all-eligible bulk result contract

The next bulk-orchestration slice adds explicit all-eligible entry points while retaining the existing selected-item entry points. The names below are the intended service API; implementation may adjust spelling only to match established naming conventions without changing semantics.

- `execute_all_eligible(preview, cancel_requested=...)` considers every item in the supplied immutable preview, but submits only items whose preview action is `PUSH` or verified `FAST_FORWARD`. `IN_SYNC` and non-target `SKIP` items are reported as skipped. `PAUSE` and `REVIEW` items are reported as needing review with the planner's reason. Missing approval identity on an otherwise executable item is a per-item needs-review result, not permission to weaken commit binding.
- `fetch_all_eligible(preview, cancel_requested=...)` may refresh configured upstreams for clean or dirty worktrees. A dirty `PAUSE` item remains fetch-eligible only when its branch and configured upstream are present and its pause reason is the dirty-worktree condition. It must not fast-forward, push or alter checked-out files. An `IN_SYNC`, `PUSH` or `FAST_FORWARD` item with a configured upstream is also eligible for fetch. Detached/bare, locked, prunable, missing-upstream and uninspectable entries are not fetched; they receive explicit skipped or needs-review results. The implementation must rely on typed preview facts where available and conservatively leave ambiguous cases for review rather than infer eligibility from display text.
- The existing `execute(preview, selected_items)` and `fetch_only(preview, selected_items)` contracts remain available. Selected-item order remains normalized to preview order; duplicate, foreign-preview and malformed selections remain rejected before any Git operation.

Every run returns one deterministic item result per entry in the supplied preview, in preview order. Each item result carries the original `SyncPlanItem`, a terminal disposition, a human-readable reason, whether Git execution was actually started, and an optional `SyncOperationResult`. The dispositions are:

| Disposition | Meaning |
|---|---|
| `not-selected` | Selected-mode operation; the preview item was not included by the caller |
| `skipped` | Policy determines no operation is required or the item is outside the operation's safe scope |
| `needs-review` | The preview is paused/ambiguous, a precondition cannot be proven, or a started operation ended in an uncertain state |
| `not-started` | The item was eligible but cancellation was observed before its turn |
| `succeeded` | The requested fetch, normal push or fast-forward completed and the coordinator returned its outcome |
| `failed` | The requested operation failed before any Git mutation began, with the reason available to the caller |

The report exposes attempted, succeeded, failed, skipped, needs-review and not-started counts, plus item collections derived from the single ordered result tuple. `attempted` is based on the journal's durable `started_at` marker, which is written while holding the branch lock immediately before the first external Git command; it is not inferred from whether an item has a result object. Post-start uncertainty is reported as `needs-review`, never as a safe-to-retry failure.

### Journal persistence and aggregation

- Persist one journal item for every preview item in the run, including skipped and not-selected entries. Use the existing preview snapshot fields (repository registration ID, repository name, path, branch/upstream when present, action, local/upstream object IDs, dirty/ahead/behind facts and planner reason). Missing branch/upstream values remain empty metadata strings and must never be interpreted as valid refs.
- Add terminal item states `SKIPPED` and `NOT_SELECTED`. Keep `NOT_STARTED` for eligible items cancelled before their turn, `NEEDS_REVIEW` for paused/ambiguous or post-start uncertain outcomes, and preserve existing terminal states and recovery behaviour. No running item is ever automatically replayed.
- Batch aggregation is deterministic: active `RUNNING` or `PENDING` items keep the batch active; any `NEEDS_REVIEW` or `INTERRUPTED` item makes the batch `NEEDS_REVIEW`; an all-skipped/not-selected/succeeded batch is `COMPLETED`; cancellation with no attempted mutation is `CANCELLED`; all-failed work is `FAILED`; and a mixture of successes with failures or cancellation is `PARTIAL`. An all-skipped or all-not-selected batch is a completed no-op, not a failure.
- Empty previews are a no-op and do not create an empty journal batch. Journal writes and per-item finalization remain sequential and durable. If finalization is ambiguous, use durable readback; do not assume rollback or offer automatic retry.

### Required orchestration regression coverage

Use temporary Git repositories and bare remotes. Cover selected and all-eligible fetch/sync across multiple repositories and branches; dirty fetch-only with unchanged index/working files; no-upstream and detached/locked/prunable cases; in-sync and review-only dispositions; missing commit-pair identities; stale repository/branch/upstream/HEAD approvals; divergent histories; normal push and `--ff-only`; one branch failure followed by later safe work; cancellation before the first item and between items; full-preview journaling; and each batch aggregation class. Assert that every preview item appears exactly once in the report and journal, with no Git call for skipped, not-selected, needs-review or not-started items.
- Recovery never blindly replays an unfinished Git mutation. The structured recovery report classifies each running journal item as marked-interrupted, lock-busy, registration-mismatch, branch-mismatch or inspection-failed. It marks an item interrupted only after the stored registration ID and checked-out branch match the current worktree and the matching branch lock is acquired. Lock-busy, registration-mismatch and branch-mismatch outcomes leave the journal item unchanged. If finalization raises, recovery rereads the durable journal state and reports a confirmed interrupted transition or an unresolved inspection failure; it never assumes a transaction rolled back and never retries Git work automatically.


## Branch and worktree lifecycle

### Implemented first slice: read-only cached inventory

- `WorktreeManager.inventory_branches()` reads refs under `refs/heads/` and `refs/remotes/` with `git for-each-ref`, reads configured remote names, and joins local branch refs to `git worktree list --porcelain` output.
- `LocalBranchInfo` carries the short branch name, full local ref, commit ID, configured upstream and exact worktree paths. An empty path tuple means the branch is currently not checked out in a known worktree; it is an attachable candidate, not an automatic action.
- `RemoteBranchInfo` represents cached remote-tracking refs only. It is not evidence of the current server-side state.
- `SymbolicRemoteHead` represents remote symbolic default-branch pointers separately, so entries such as `origin/HEAD` are not offered as real branch choices.
- The inventory also returns the full worktree list, preserving detached, bare, locked and prunable metadata. It does not fetch, contact remotes, prune refs, create branches, check out branches or add/remove worktrees.
- The new tests cover checked-out and unattached local branches, slash-containing names, multiple remotes, symbolic remote HEAD, offline inventory/ref immutability, and detached/locked worktrees.
- Initial inventory validation used four Git-backed scenarios in an isolated Linux harness with temporary repositories; changed source/export/test blobs were byte-verified. That early isolated-harness note is historical: subsequent user-reported full Windows-suite validation now covers the current repository, including this inventory and remote-worktree creation.

### Remaining lifecycle work

### 1. Read-only branch inventory

### 1. Read-only branch inventory

Add an explicit branch inventory operation to the worktree-management layer.

- The initial inventory described above is implemented. Keep this operation read-only and deterministic; extend its tests before adding any mutation.
- Preserve each branch identity as a full ref plus commit object ID. Include its configured upstream and tracking relationship when Git can establish them.
- Treat symbolic remote HEAD refs (for example, a remote default-branch pointer) as metadata, not as selectable branch names.
- Cross-reference local branch refs with the existing porcelain worktree list. Report whether each local branch is checked out, and the exact worktree path when it is.
- Report detached, bare, locked and prunable worktrees without hiding them. A local branch with no worktree is an attachable candidate, not an instruction to create one.
- Inventory is cached/local and strictly read-only: no fetch, prune, checkout, branch creation, worktree creation or deletion. A failed or incomplete Git query must return an explicit error rather than a partial inventory presented as complete.

### 2. Separate remote-state inspection from cached inventory

- A normal inventory reads local refs only and works offline.
- A separately invoked remote inspection may query the configured remote's advertised heads with a non-mutating remote-ref query. Resolve the remote from configured remote names; do not accept arbitrary credential-bearing URLs from the UI.
- Compare advertised remote heads with cached remote-tracking refs and local upstream configuration. Classify remote-only/new, cached-but-no-longer-advertised, updated and missing-upstream states for review.
- Do not silently run fetch or prune during discovery. A later explicit refresh action may fetch a selected remote after a preview and must report exactly which tracking refs it changes.
- A rename cannot be proven from ordinary branch names alone. At most, show a possible rename pair when one removed and one added branch on the same remote have the same tip object ID and the pairing is unique. Label it as a hypothesis requiring user review; never automatically retarget a local branch or worktree.

### 3. Explicit worktree creation

- Reuse the existing guarded local-branch attachment operation for a local branch without a worktree.
- A remote-tracking branch may become a local tracking branch only through a separately reviewed create operation. Require the exact configured remote, remote branch ref, starting commit and destination path to be present in the preview.
- Revalidate the remote-tracking ref, local branch absence, branch validity, destination parent, destination absence, path containment and duplicate checkout immediately before creation.
- Verify the resulting branch, upstream and worktree path after Git reports success. If post-verification fails, preserve the path and Git metadata for inspection; do not attempt hidden cleanup.
- Do not invent a destination path from a branch name until the UI has a tested, collision-safe path policy. The initial API should accept an explicit destination chosen or confirmed by the user.

### 4. Cleanup remains review-only

- Remote branch disappearance, suspected rename, prunable worktree metadata, missing folders and local branches without worktrees produce review records only.
- No automatic branch deletion, worktree removal, filesystem deletion or worktree pruning is permitted.
- The initial lifecycle slice must contain no destructive cleanup API. A future user-initiated cleanup flow would require a separate preview, exact target identity, dirty-state checks and explicit confirmation, and must never be triggered by a remote deletion event.

### 5. Test contract

Use temporary repositories and bare remotes to cover local/remote refs, symbolic remote HEAD, branches with slashes, multiple remotes, detached/locked/prunable worktrees, dirty worktrees, checked-out versus unattached local branches, offline inventory, new/deleted/updated remote refs, ambiguous rename candidates, path collisions and post-create verification. Assert that inventory and remote inspection do not change refs, HEAD, index or working files. Assert that all cleanup classifications are non-mutating.


## Remote advertised-branch inspection — implementation contract

### Implementation status — 2026-12-30

Implemented on `development` at commit `4e0367e4e330284fa6d40d935ee8478adee762e7a755fcc675e486129ae57f37`.

- Public API: `RemoteBranchInspector(worktree_manager).inspect(remote_name)`.
- Resolves an exact configured remote name, then runs `git ls-remote --heads -- <remote-name>` through `GitRunner`. The option separator prevents a remote name from being parsed as a command option.
- Validates every advertised record and branch ref atomically. Malformed, duplicate, invalid-object-ID and out-of-scope records fail the entire inspection.
- Preserves advertised and cached snapshots, classifies unchanged/new/updated/no-longer-advertised branches, and provides unique same-tip rename hints separately from the branch-state records.
- Does not fetch, prune, update remote-tracking refs, switch branches, create worktrees or delete anything.
- Ten focused Git-backed tests passed locally on Python 3.13.5 / Git 2.47.3 in an isolated snapshot using the existing `GitRunner` and `WorktreeManager` source files. Full-project and Windows validation remain pending; the isolated snapshot did not include the complete package tree.
- GitHub Actions was not run because the user's hosted Actions usage is exhausted.


Remote branch inspection is a separate, explicitly invoked, read-only operation. It must not be folded into `inventory_branches()`, because the normal inventory is intentionally offline and uses cached refs only.

### Query boundary

- Accept a configured remote **name**, not a caller-supplied URL. Resolve it against the repository's configured remote names before querying; reject unknown names.
- Invoke `git ls-remote --heads <remote-name>` through the existing `GitRunner`. Do not call subprocess directly, perform a fetch, update remote-tracking refs, prune, or change the checkout.
- Let the existing Git process boundary enforce a finite timeout and non-interactive credential behaviour. Surface authentication, transport and timeout failures as inspection errors; never reinterpret them as an empty branch list.
- A successful empty response is a valid empty advertisement. Keep that distinct from command failure.
- Parse each output record as an object ID and a full `refs/heads/<branch>` ref. Reject malformed records, invalid object IDs, refs outside `refs/heads/`, empty branch names and duplicate branch refs. Preserve slash-containing branch names and full refs exactly.
- The operation must return no partial inventory on malformed output or command failure. Include the selected configured remote identity in the result/error.

### Result and classification contract

The inspection result should preserve both the complete advertised branch set and the cached comparison set, then classify each branch without mutation:

| Classification | Meaning |
|---|---|
| `UNCHANGED` | Advertised branch exists in cached remote-tracking refs at the same object ID |
| `NEW_REMOTE_BRANCH` | Advertised branch has no matching cached remote-tracking ref |
| `UPDATED_REMOTE_BRANCH` | Advertised branch exists in cache but its object ID differs |
| `NO_LONGER_ADVERTISED` | Cached remote-tracking branch is absent from the successful advertisement |
| `POSSIBLE_RENAME` | Optional review hint only: exactly one disappeared and one new branch on the same remote share the same object ID |

- A successful advertisement that no longer contains a cached branch creates a review record only. It must not delete the local branch, worktree, folder or cached remote-tracking ref.
- A command failure creates an inspection error, not `NO_LONGER_ADVERTISED` records. Existing cached refs remain untouched.
- A possible rename is a hypothesis, not proof. Emit it only for a unique one-to-one same-remote/same-tip pairing. Ambiguous matches remain separate new/disappeared records.
- Keep remote state separate from local branch/worktree state. A live advertised branch is not itself permission to create local state: creation must be a separate reviewed operation bound to an exact cached remote-tracking ref and object ID.

### Required tests and invariants

Use temporary repositories and local bare remotes so tests do not depend on a live network or GitHub credentials.

1. New advertised branch versus absent cached ref.
2. Unchanged advertised/cached branch with matching object ID.
3. Updated remote branch whose advertised object ID differs from cache.
4. Cached branch deleted from the bare remote and reported as review-only.
5. Unique same-tip rename hint and ambiguous same-tip candidates that must not be paired.
6. Nested branch names and multiple configured remotes, including remote names that share prefixes where supported.
7. Unknown remote name rejected before any query.
8. Empty remote advertisement distinguished from authentication, transport and timeout failures.
9. Malformed, duplicate and out-of-scope output records rejected without returning partial results.
10. Snapshot local refs, `HEAD`, index and working-tree files before and after inspection; assert they are unchanged. In particular, `refs/remotes/*` must not be modified.

Keep potentially destructive lifecycle cleanup separate from branch inspection and creation. Cleanup remains review-only; no automatic prune/delete API is permitted.

  
## Reviewed remote-tracking branch to local worktree creation

This is a separate, user-reviewed write operation. It must not be triggered automatically merely because the remote inspector discovers a new branch.

### Preview contract

- The caller supplies the configured remote name, remote branch short name, desired local branch short name and explicit destination directory.
- Resolve the configured remote name against the repository's configured remotes. Do not accept a caller-supplied remote URL.
- Resolve exactly one cached remote-tracking ref of the form \`refs/remotes/<remote>/<branch>\` through the existing branch inventory. Capture the exact object ID in an immutable plan together with the repository identity, ref, remote/branch names, local branch name and absolute destination.
- Preview is offline and read-only. It must not fetch, contact the remote, prune refs, create a branch or create directories. Freshness is the caller's responsibility: fetch explicitly before preview when current remote state matters.
- Reject an unknown remote, an absent/ambiguous cached ref, malformed or invalid ref names, an invalid local branch name, an existing local branch, a missing destination parent, an existing destination (including a file or symlink), or a destination that overlaps an existing worktree.
- A successful preview is an approval record, not a reservation. State can change before execution.

### Execution and verification contract

- Accept only a plan for the same repository. Revalidate the configured remote, exact remote-tracking ref and object ID, local-branch absence, and destination safety immediately before mutation.
- Reject stale plans. If the cached ref's object ID differs from the planned object ID, require a new preview. Do not silently retarget the plan to the new ref tip.
- Create the local branch/worktree from the immutable reviewed commit ID, not by resolving a mutable remote ref again at the moment of branch creation.
- Configure the local branch's upstream to the exact selected remote-tracking ref.
- Verify the resulting worktree registration, exact destination, local branch name, checked-out HEAD object ID and configured upstream before returning success.
- If branch/worktree creation succeeds but upstream configuration or later verification fails, return a typed error carrying any discoverable partial branch/worktree state. Preserve it for inspection; do not delete the branch, worktree or path as rollback.
- Use Git's ref/worktree locking and failure behaviour to reject concurrent collisions. Never use force, reset, clean, prune, stash or destructive cleanup in this workflow.
- GitHub Desktop remains the user's primary interface. Present the full branch/destination plan for review before invoking execution in the eventual UI.

### Required tests and invariants

1. Preview is immutable and does not change HEAD, refs, worktree registration, index or files.
2. Successful execution creates the local branch at the exact previewed object ID and checks it out at the exact requested destination.
3. Successful execution sets and verifies the intended remote-tracking upstream.
4. Unknown remotes, absent cached refs, malformed remote/local branch names and existing local branch names are rejected without mutation.
5. Existing destination files/folders and destinations nested in or overlapping registered worktrees are preserved and rejected.
6. If the cached ref advances after preview, execution rejects the stale plan before creating a branch or path.
7. If another process occupies the destination after preview, execution rejects it and preserves its contents.
8. If upstream configuration fails after Git creates the branch/worktree, the error reports the partial state and no automatic cleanup occurs.
9. Execution does not fetch or prune; tests must inspect the GitRunner call list to prove this.

### Current implementation and validation status

- \`RemoteWorktreeCoordinator\` implements this contract in \`src/git_branch_manager/remote_worktrees.py\`; public types are exported from the package.
- Source implementation commit: \`f54ceaa8f9eeb6fda16583fe760ab74614a774cda08b2b1ae837f4a7c83726bc\`; export commit: \`37805bb24141d790e0500f216893eb3a50225329d0836964af165874e2ab8b62\`; final focused test commit: \`d96b9d3c2ed1ae8c6146360a32cc8161c76e71af17b6d069d4750e0b53e72105\`.
- Twelve new Git-backed tests pass in an isolated byte-verified snapshot. User-reported Windows validation after correction commit `83899510aac6900a92d7b405a98740d38217ce14cc31dd88743b08654c1e57b0`: focused creation suite **12 passed in 94.57s**; combined remote suites **22 passed, 5 subtests passed in 143.89s**; full suite **121 passed, 1 skipped, 9 subtests passed in 427.99s**; `python -m compileall -q src tests` completed successfully.
- The earlier isolated snapshot used a minimal package import shim, not the complete package tree; it was not full-project evidence. The later full-suite Windows run supersedes that validation gap for the current committed repository. The one skipped test is `tests/test_registry.py:114`, because the Windows account lacks permission to create a directory symlink (`WinError 1314`). No production source change was needed for the path-assertion correction.

## Read-only lifecycle review projection — implementation contract

### Implementation status — 2026-12-30

Implemented and publicly exported in `src/git_branch_manager/lifecycle_review.py`. The six focused Git-backed tests and the entire current repository test suite have passed on the user's Windows environment: lifecycle review **6 passed**, full suite **127 passed, 1 skipped, 9 subtests passed**, and `python -m compileall -q src tests` succeeded. The only skip is the existing directory-symlink permission limitation (`WinError 1314`). The projection is strictly read-only; cleanup, pruning and deletion APIs remain absent.

The lifecycle review is a separate, non-mutating projection over one completed `BranchInventory` snapshot. It must not duplicate branch/worktree discovery or invoke remote inspection. Its purpose is to make unusual worktree states and unattached local branches understandable without implying that cleanup is approved.

### Result shape

Use immutable, typed result records (proposed names):

- `WorktreeReviewRecord`: retains the original `WorktreeInfo` value intact and carries one or more typed findings. This preserves the exact registered path, HEAD object ID, short branch name, detached/bare/locked/prunable flags, and Git-supplied reason strings.
- `WorktreeReviewFinding`: carries a finding kind and a reason. Kinds are `PRUNABLE`, `MISSING_PATH`, `PATH_NOT_DIRECTORY`, `DETACHED` and `LOCKED`. Preserve `prunable_reason` and `locked_reason` byte-for-byte as returned by Git; use application-authored explanations only for filesystem findings.
- `AttachableBranchCandidate`: retains the complete `LocalBranchInfo` value, including its full `refs/heads/...` ref, commit object ID, upstream and empty `worktree_paths`. It is informational only.
- `WorktreeLifecycleReview`: exposes separate, deterministically ordered tuples for worktree warnings and attachable local-branch candidates. Do not combine warnings and informational candidates into one undifferentiated list.

A worktree may have more than one finding (for example, it may be both prunable and have a missing path); represent all applicable findings on one record rather than duplicating the same worktree. Do not fabricate a branch ref for a detached worktree. If a branch ref is needed for display, associate it only with the exact matching `LocalBranchInfo` from the same inventory snapshot.

### Classification rules

- Add `PRUNABLE` when `WorktreeInfo.prunable_reason` is present, preserving the exact Git-provided reason.
- Inspect the registered path using filesystem metadata only. A confirmed `FileNotFoundError` means `MISSING_PATH`. A path that exists but is not a directory, or a `NotADirectoryError` from a path component, means `PATH_NOT_DIRECTORY`. Do not turn `PermissionError` or another unexpected I/O failure into a missing-path classification; surface a distinct inspection error or fail the review explicitly.
- Add `DETACHED` when the worktree is detached, preserving its HEAD object ID and path.
- Add `LOCKED` when Git reports a lock, preserving the exact lock reason. A lock may be intentional and is not authorization to unlock or remove anything.
- Keep bare worktrees visible in the source inventory and do not present them as attachable branch worktrees.
- A local branch is an attachable candidate only when its `LocalBranchInfo.worktree_paths` is empty in this same inventory snapshot. A branch that still has a registered path must not become attachable merely because that path is missing or prunable.
- Do not infer branch deletion, remote deletion or a safe cleanup action from any finding. No finding authorizes an operation.

### Read-only and determinism requirements

- Build the projection from one `BranchInventory` snapshot; do not call inventory a second time while composing results.
- Do not run fetch, `ls-remote`, prune, checkout, branch creation/deletion, worktree add/remove/unlock, or filesystem writes.
- Path inspection is limited to metadata needed to distinguish an existing directory from a missing path. Preserve the original `Path` value; do not normalize or rewrite the displayed path.
- Sort warning records by the original path's stable case-folded representation with a deterministic tie-breaker; sort candidates by branch name while preserving original spelling.
- Records are observations, not reservations or a transactionally locked snapshot. The eventual UI must label them as requiring user review and revalidate any future separately designed operation.

### Required Git-backed tests

Cover a normal worktree (no warning), a missing registered path, a non-directory registered path, a prunable worktree with its exact Git reason, a detached worktree with its HEAD preserved, a locked worktree with its lock reason, and an unattached local branch with its full ref/commit/upstream retained. Include a case where a branch is still registered to a missing/prunable worktree and prove it is not emitted as attachable.

For every review test, snapshot and compare refs, HEAD, `git worktree list --porcelain`, index entries and relevant working-tree files before and after. Spy on the Git boundary to prove the review does not fetch, contact a remote, prune, add/remove/unlock worktrees, or create/delete branches. Add a permission-denied path test proving that access failure is not mislabeled as absence.


## Unified repository diagnostics and health projection — implementation contract

### Status and intent

**Design contract recorded on 2026-12-30; implementation and validation pending.** The next core-engine slice should unify the information already produced by repository status, cached branch inventory, worktree lifecycle review and (only when explicitly requested) live remote-branch inspection. It must be a typed projection over existing observations, not a second repository/worktree model or a new synchronization engine.

The default diagnostics view is local, read-only and offline. It must not fetch, push, pull, run `ls-remote`, prune, create/remove worktrees, change refs, edit files or start background polling. Live remote inspection remains a separate explicit action whose success or failure may be attached to a later report.

### Source snapshots and query reuse

- Use the existing `RepositoryRegistry`, `WorktreeManager`, `BranchInventory`, `RepositoryStatusService`, `WorktreeStatus` and `review_branch_inventory()` types as the source facts.
- Build one `BranchInventory` per registered repository for a diagnostics collection. Reuse its exact worktree records, local branch metadata, cached remote-tracking refs, symbolic remote HEADs and configured-remote information when composing both status and lifecycle findings. Do not call `inventory_branches()` or `worktree list` a second time merely to build another panel.
- Refactor status collection to accept/reuse that completed inventory (or an equivalent immutable snapshot) rather than independently rediscovering the worktree list. Per-worktree Git status and commit-relationship queries are still needed, but must be bounded to the exact records in the snapshot.
- Preserve registration-level failures as repository diagnostics. A repository path that no longer resolves must be represented as unavailable/review-required, not silently omitted.
- Keep cached inventory and live state distinct. A cached upstream comparison is not proof of current GitHub state. The report must show the observation source and must not imply freshness beyond the last explicit fetch/inspection.

### Typed public report model

Implement a small, immutable, exported API in `diagnostics.py` (names may be refined consistently before implementation):

- `DiagnosticSeverity`: `INFO`, `WARNING`, `ERROR`.
- `DiagnosticCode`: stable machine-readable codes for repository inspection failure; worktree status failure; missing/non-directory/prunable/locked/detached worktree; dirty worktree; upstream not configured; configured remote missing; cached upstream tracking ref missing/unavailable; local-ahead; upstream-ahead with verified fast-forward; diverged history; behind without verified fast-forward; and local branch with no worktree.
- `RepositoryHealth`: `HEALTHY`, `NEEDS_ATTENTION`, `BLOCKED`, `UNAVAILABLE`. Define aggregation precedence explicitly: an unavailable repository is unavailable; an inspection/error condition is blocked; review/warning findings require attention; otherwise it is healthy. Informational-only states (for example, local commits ahead) must not be described as failures.
- `RepositoryDiagnostic`: carry the stable code and severity, a concise human-readable explanation, a safe suggested next step, repository ID/name/path, and optional exact worktree path, branch, full branch/upstream ref, remote name, HEAD object ID and cached upstream object ID. Preserve the original Git-provided lock/prunable reason and original `Path` values. Do not make the next-step field an executable command or implied authorization.
- `RepositoryDiagnosticReport`: preserve the repository identity, aggregate health, deterministically ordered diagnostics, and severity/code counts. Provide a clear healthy/clean state even when there are no findings. Retain or link to the underlying status and lifecycle observations so UI consumers do not need to reconstruct them from message text.

The report must retain enough structured context to distinguish repository-level failure from a single worktree's failure. Diagnostic codes, severity, health and suggested next steps are selected from typed source facts, never by parsing `SyncPlanItem.reason` or other presentation text.

### Upstream availability must be classified precisely

The current status path treats a failed `@{upstream}` resolution as `upstream=None`. The diagnostics slice must distinguish at least these cases from cached/configured metadata:

1. **No upstream configured** — the local branch has no configured upstream ref.
2. **Configured remote is missing** — the local branch points at a remote-tracking ref, but that remote name is no longer present in the repository's configured remotes.
3. **Cached tracking ref is missing** — the remote is configured, but its exact upstream tracking ref is absent from the local cached inventory. This indicates that an explicit fetch/review may be needed; diagnostics must not fetch automatically.
4. **Upstream commit unavailable or invalid** — configuration/ref metadata exists but Git cannot resolve a valid commit or relationship. Preserve the concrete inspection error and classify it separately from an unconfigured upstream.
5. **Upstream available** — preserve its full ref, display name and exact commit ID; compute ahead/behind from immutable local/upstream object IDs as the current status service does.

Use the full configured upstream ref and the configured-remote/cached-ref inventory to classify these conditions. Do not infer that a remote is missing from a single failed `rev-parse` command, and do not fabricate a tracking ref. Preserve compatibility of existing public status fields where practical; any new fields should be typed and documented.

### Diagnostic mapping rules

- Clean and in-sync is healthy.
- Dirty worktree means automatic synchronization is paused to preserve user changes. Report it as attention/review, not as permission to stage, commit, stash or discard.
- Local-only commits are informational and may be previewed for a normal non-force push; a diagnostic never initiates that push.
- An upstream-only relation is informational only when ancestry was explicitly verified safe for fast-forward. Otherwise it requires review.
- Ahead and behind both greater than zero means **diverged history** and requires manual reconciliation. Do not label it an actual merge conflict: no merge has been attempted and no conflict state has been established.
- A genuine unresolved merge conflict is a separate fact: detect Git's unmerged porcelain/index states and emit a distinct `WORKTREE_CONFLICTED` error diagnostic. A divergent commit graph alone must never set this code. If a merge was previously attempted and left unmerged entries, report both divergence and the actual conflict; do not initiate or resolve the merge.
- Map existing lifecycle findings without losing their typed kind or source reason. A missing path and a path that is not a directory are different findings; permission and other I/O errors remain explicit inspection errors, never false missing-path reports.
- Locked and prunable worktrees require review and are never automatically unlocked, pruned, removed or deleted.
- Detached and bare worktrees remain visible, with correct non-branch semantics.
- An unattached local branch is informational. It is not a recommendation to create a worktree automatically.
- Repository/worktree query errors are surfaced as errors with bounded, actionable details. Never convert a failed or incomplete query into an empty healthy report.

### Explicit live remote findings

A successful `RemoteBranchInspector.inspect(remote_name)` result may be projected into remote-specific diagnostic records only when the caller explicitly requests that inspection and supplies its completed result. A `RemoteBranchInspectionError` is a transport/authentication/inspection error, not evidence that branches disappeared. Successful classifications for new, updated and no-longer-advertised branches are review-only; possible rename remains a hypothesis, not a confirmed rename. This projection must not trigger a second remote query or mutate cached refs.

### Determinism, safety and validation

- Stable ordering: repository name/path, worktree path, diagnostic code and branch/ref with deterministic case-folded plus original-spelling tie-breakers.
- One source fact should not create duplicate indistinguishable diagnostics when status and lifecycle projections overlap. Keep distinct facts (for example, a dirty worktree and a lock) as separate codes.
- A healthy repository with no findings must produce a deterministic healthy report. Severity and health counts must reconcile exactly with the records.
- Add mixed Git-backed tests using temporary repositories and bare remotes for healthy, dirty, local-ahead, verified-fast-forward, divergent, no-upstream, remote-removed-from-config, configured-remote-with-missing-tracking-ref and invalid/unresolvable-upstream states. Also cover missing repository registration, missing/non-directory paths, locked, detached, prunable, unattached branches, and an inaccessible path.
- Test multiple repositories in one report, deterministic ordering, stable identifiers, preserved object IDs and original path/reason fields, and no false merge-conflict classification. Include an explicit merge-conflict fixture with real unmerged index entries and prove diagnostics leaves the conflict, HEAD, refs, index and working files unchanged.
- Spy on the Git boundary and compare refs, HEADs, index entries, worktree registrations and relevant files before/after. Prove default diagnostics performs no fetch, push, pull, prune or `ls-remote`, and uses one branch/worktree inventory snapshot per repository.
- Test optional live remote findings separately, including a failed inspection versus a successful empty advertisement. Do not include live inspection in the default collection path.
- Run focused diagnostics/status/lifecycle tests, the full suite, compile checks and the relevant Windows validation before marking this milestone complete. CI results must be tied to the exact tested source SHA. Until then, keep this milestone unchecked and the overall goal ACTIVE.


### Implementation status — completed and hosted-validated — 2026-12-30

- Public implementation: `src/git_branch_manager/diagnostics.py`, exported by the package as `RepositoryDiagnosticsService`, `RepositoryDiagnosticReport`, `RepositoryDiagnostic`, `DiagnosticCode`, `DiagnosticSeverity` and `RepositoryHealth`.
- `RepositoryStatusService.collect()` captures and retains one `BranchInventory` per registered repository. The status and lifecycle projections reuse that inventory. Branch metadata preserves configured remote, merge ref and expected tracking ref; the public `UpstreamAvailability` enum distinguishes not-configured, available, remote-missing, tracking-ref-missing, tracking-ref-unmapped, resolution-error and not-applicable states.
- Status observations retain exact local/upstream object IDs, dirty state, ahead/behind counts and verified fast-forward ancestry. Guarded sync refresh/revalidation uses the inventory-aware worktree inspector so the metadata enhancement preserves sync behavior.
- Diagnostic reports merge status, lifecycle and caller-supplied completed remote-inspection results. Standard collection remains local/offline; it does not fetch, query live remotes, push, pull, prune or mutate any Git or filesystem state.
- Actual unresolved conflicts are recognized from Git's unmerged porcelain/index status pairs and emitted as `WORKTREE_CONFLICTED` with ERROR severity. Diverged history alone remains `DIVERGED_HISTORY` and is not misclassified as a conflict. The regression test uses a real disposable-repository merge conflict and verifies that diagnostics leaves HEAD, refs, index entries and worktree status untouched.
- Hosted validation passed on Tests run #31 (run ID `52762122640`), exact code/test/workflow head `cdd5eb4ef006223e8f420c1e1bfd099fa284c0c30d9df5ae2fb52cf53181df56`: all six Ubuntu/Windows and Python 3.11/3.12/3.13 jobs succeeded. Every job ran **161 tests** and `python -m compileall -q src tests` successfully. The workflow permanently includes the compile step and configures Git SHA-256 object format before checkout.
- The diagnostics milestone is complete. The overall product goal remains active; configurable synchronization modes, local/remote event delivery, desktop UX, Windows integration and release readiness remain unimplemented.

