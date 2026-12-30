# Git Branch Manager — AI Context

## Project purpose

Build a dependable Windows application for managing multiple GitHub repositories and their branches as local Git worktrees, with safe bulk operations and genuinely event-driven, bidirectional synchronization.

The application should make multi-branch repository work convenient without requiring the user to operate Git through a terminal. GitHub Desktop remains the user's primary Git interface; Git commands may be invoked internally by the application and must be explained when relevant.

## Product direction

- **Core language:** Python for application logic, repository/worktree management, synchronization, event processing, persistence, tests and the eventual desktop UI.
- **Windows integration:** PowerShell for installation, startup registration, shortcuts, maintenance and launching. Do not grow the PowerShell layer into the main application.
- **Git integration:** Use a supported Git for Windows installation and its credential helper. Do not depend on undocumented GitHub Desktop internals or its bundled Git.
- **Repository model:** Manage many repositories from one configured Projects root. Each managed repository can have one working folder per branch, backed by Git worktrees rather than redundant full clones where appropriate. Preserve and safely register existing local repositories.
- **User interface:** A desktop dashboard for repository/worktree status, pending operations, settings, activity and notifications. Keep GitHub Desktop available for normal branch/file/commit work.
- **Synchronization:** Support local-to-GitHub and GitHub-to-local changes. Local activity must be detected with operating-system filesystem events and Git commit events, not continuous recursive scanning. Remote activity must use authenticated GitHub notifications/webhooks through a secure relay or an equivalent push mechanism, not continuous GitHub polling.
- **Automation modes:** Provide independently configurable modes per repository/branch: manual; push after a user-created commit; and full automation that batches file changes, creates a commit, then pushes. Thresholds, quiet/debounce period, exclusions and pause controls must be configurable. Safe defaults are a product decision to validate, not an assumption.
- **Growth:** Keep modules separable so notifications, Actions/PR visibility, backups, automation rules and future integrations can be added without rewriting the core engine. These are later extensions unless explicitly promoted into the current release scope.

## Non-negotiable safety invariants

1. Never silently discard, overwrite, reset, clean, stash, or otherwise hide uncommitted user work.
2. Never force-push. Never automatically resolve merge conflicts or divergent histories.
3. Only perform automatic remote-to-local updates when the worktree is clean and the update is a verified fast-forward. Otherwise pause that branch and explain the reason.
4. Before bulk changes, show an inspectable preview of the repositories, branches and operations affected. Report per-branch success, skip and failure.
5. A local branch with unpushed commits must not be overwritten by a remote update. A remote branch with newer or divergent commits must not be overwritten by a local push.
6. Treat deleted or renamed remote branches as items requiring review. Do not automatically delete local branches, worktrees, folders or repository data.
7. Use per-repository/per-branch locks to prevent overlapping operations. Operations must be idempotent where practical.
8. Prevent filesystem events caused by the application's own synchronization from triggering an endless commit/push loop.
9. Filesystem watcher overflow, application restart and reconnect require a bounded, targeted reconciliation strategy. They must not turn normal operation into continuous scanning.
10. Persist pending remote events and synchronization work safely so offline periods do not silently lose notifications. Verify webhook authenticity, deduplicate deliveries and handle retries.
11. Never store GitHub tokens, passwords or credentials in the repository or plaintext application configuration. Prefer the existing system credential manager.
12. Keep recovery paths and logs. Do not claim an operation succeeded until Git confirms the resulting state.

## Architecture boundaries (initial direction)

Keep these responsibilities independent and testable:

- **Git adapter:** A narrow, typed boundary around Git executable discovery and Git commands. Validate paths, refs and command arguments; capture structured results and errors.
- **Repository registry:** Explicit registration/discovery of repositories under the configured root, with duplicate detection and safe handling of pre-existing folders.
- **Worktree manager:** Branch/worktree discovery, creation, status and reviewable orphan detection.
- **Sync engine:** Preview, fetch, fast-forward, push, divergence/conflict detection and per-branch operation results.
- **Local event monitor:** Filesystem notifications, Git commit hooks/events, debouncing, distinct-file batching and excluded paths.
- **Remote event service:** Authenticated GitHub webhook intake/relay, persistent queue, deduplication, retry and outbound delivery to the local app.
- **Safety/conflict coordinator:** Locks, preconditions, operation journal, recovery and human-readable reasons for pausing.
- **Persistence:** SQLite or another justified local store for configuration, event IDs, queues and activity history; never use the repository as a credential store.
- **Desktop UI/notifications:** Clear status, previews, pending operations, per-repository/branch controls and accessible error explanations.
- **PowerShell integration:** Setup, Windows startup, shortcuts, upgrade/uninstall and launch only.

Do not select libraries or infrastructure solely because they appear in an earlier proposal. Verify maintenance, platform support, security, licensing and testability before adoption. Keep remote relay hosting optional during local-engine development, but do not declare no-polling remote synchronization complete until its delivery path is implemented and tested.

## Development workflow and branch policy

- The active development branch is `development`.
- Preserve `main`: it is the project's conversation-archive branch and must not receive implementation or project-context commits.
- Make all project implementation and context updates on `development`, unless the user explicitly changes the branch policy.
- Use small, coherent commits. Label documentation-only commits distinctly from code commits.
- Keep `docs/ACTIVE_GOAL.md` and `docs/SESSION_HANDOFF.md` current after substantial work.
- Inspect relevant files before editing. Do not overwrite existing user work or perform destructive Git operations.
- Use GitHub Desktop as the normal GUI workflow. The user should not have to type Git commands.
- Never report tests, CI, Windows compatibility, packaging or GitHub Desktop integration as verified unless the corresponding evidence exists.

## Project conversation archive — mandatory on every resume

- At the beginning of **every** new or resumed Git Branch Manager session, inspect the current tree of `main/Our Chats on this project/` and read **every** existing per-session transcript named `Git Branch Manager N.md`, in chronological order. Re-enumerate the folder every time so newly uploaded conversations are not missed. Do not rely only on the latest transcript, a remembered summary, or the previous handoff.
- Read the transcript files themselves. In the current archive, `00_ALL_PROMPTS_MASTER_INDEX.md` is labelled as an unrelated story-world index and is not a reliable Git Branch Manager requirements summary; do not use that file's unrelated metadata as project direction.
- Distinguish user-authored requests/decisions from assistant-generated suggestions in the transcripts. A suggestion is not a user requirement unless the user explicitly accepted it or it was subsequently recorded in the project's current documentation/code.
- Use the archive to recover intent, rationale, preferences and decisions. Then verify live repository state and reconcile historical notes against current `AI_CONTEXT.md`, `docs/ACTIVE_GOAL.md`, `docs/SESSION_HANDOFF.md`, source code and current user instructions.
- Treat the archive on `main` as read-only reference material. Never merge it into `development` merely to read it, and never edit the archive branch as part of project development.

## Tool and validation availability

- **GitHub Actions usage is exhausted.** Do not trigger, rerun or deliberately queue hosted workflows until the user explicitly says the allowance is available again. Keep the workflow configuration intact. Use `[skip ci]` on commits while the restriction remains in force, and report hosted CI as unavailable/unverified.
- **FileSystem MCP is a custom MCP that is still in development and is not ready to use. Do not call it or rely on it** for repository access, local editing, checkout inspection or test execution unless the user later explicitly confirms that it is ready.
- Use the connected GitHub capabilities for live repository inspection and permitted changes. For local tests/builds, use a separate, supported execution route with an exact checkout or a byte-verified source snapshot. A manually reconstructed or partial workspace is supplementary evidence only.
- If no reliable local execution route is available, do not claim tests, compilation, packaging or Windows checks passed; leave the affected criteria open and defer code changes that cannot be meaningfully validated. Documentation-only updates and read-only code review may continue.
- Do not confuse an empty Actions/status result with a passing CI run.

## Working style

“FAST” means choosing the next highest-value, dependency-aware task, reducing unnecessary rework and parallelizing independent work. It never means skipping tests, security checks, safeguards, review, documentation or recovery design. Prefer a tested vertical slice over a large unvalidated implementation.
