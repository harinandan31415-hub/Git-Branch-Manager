"""Git Branch Manager core primitives."""

from .git import (
    GitCommandError,
    GitError,
    GitResult,
    GitRunner,
    GitTimeoutError,
    GitUnavailableError,
)
from .worktrees import (BranchInventory, LocalBranchInfo, RemoteBranchInfo, SymbolicRemoteHead, WorktreeAddResult, WorktreeInfo, WorktreeManager, WorktreeSafetyError)
from .remote_branches import (
    AdvertisedRemoteBranch,
    RemoteBranchChange,
    RemoteBranchClassification,
    RemoteBranchInspection,
    RemoteBranchInspectionError,
    RemoteBranchInspector,
    RemoteBranchRenameHint,
)
from .registry import (
    DiscoveredRepository, DiscoveryIssue, DiscoveryResult, RegisterResult,
    RegistryError, RepositoryRecord, RepositoryRegistry,
)
from .status import (
    RepositoryStatus,
    RepositoryStatusService,
    SyncAction,
    UpstreamAvailability,
    SyncPlan,
    SyncPlanItem,
    SyncPlanner,
    WorktreeStatus,
)
from .sync import (
    SyncBusyError,
    SyncCoordinator,
    SyncOperation,
    SyncOperationResult,
    SyncSafetyError,
)

from .bulk import (
    BulkItemDisposition, BulkItemResult, BulkSyncCoordinator, BulkSyncError, BulkSyncResult,
    RecoveryItemResult, RecoveryOutcome, RecoveryReport,
)
from .journal import (
    JournalItem, OperationBatch, OperationBatchStatus, OperationItemStatus,
    OperationJournal, OperationJournalEntry, OperationJournalError,
)



from .lifecycle_review import (
    AttachableBranchCandidate,
    WorktreeLifecycleReview,
    WorktreeLifecycleReviewer,
    WorktreeLifecycleReviewError,
    WorktreeReviewFinding,
    WorktreeReviewKind,
    WorktreeReviewRecord,
    review_branch_inventory,
)

from .remote_worktrees import (
    RemoteWorktreeCoordinator,
    RemoteWorktreeCreationError,
    RemoteWorktreeCreationResult,
    RemoteWorktreePlan,
)

__all__ = [
    "GitCommandError",
    "GitError",
    "GitResult",
    "GitRunner",
    "GitTimeoutError",
    "GitUnavailableError",
    "BranchInventory",
    "LocalBranchInfo",
    "RemoteBranchInfo",
    "SymbolicRemoteHead",
    "WorktreeAddResult",
    "WorktreeInfo",
    "WorktreeManager",
    "WorktreeSafetyError",
    "AttachableBranchCandidate",
    "WorktreeLifecycleReview",
    "WorktreeLifecycleReviewer",
    "WorktreeLifecycleReviewError",
    "WorktreeReviewFinding",
    "WorktreeReviewKind",
    "WorktreeReviewRecord",
    "review_branch_inventory",
    "AdvertisedRemoteBranch",
    "RemoteBranchChange",
    "RemoteBranchClassification",
    "RemoteBranchInspection",
    "RemoteBranchInspectionError",
    "RemoteBranchInspector",
    "RemoteBranchRenameHint",
    "RemoteWorktreeCoordinator",
    "RemoteWorktreeCreationError",
    "RemoteWorktreeCreationResult",
    "RemoteWorktreePlan",
    "DiscoveredRepository",
    "DiscoveryIssue",
    "DiscoveryResult",
    "RegisterResult",
    "RegistryError",
    "RepositoryRecord",
    "RepositoryRegistry",
    "RepositoryStatus",
    "RepositoryStatusService",
    "SyncAction",
    "UpstreamAvailability",
    "SyncPlan",
    "SyncPlanItem",
    "SyncPlanner",
    "WorktreeStatus",
    "SyncBusyError",
    "SyncCoordinator",
    "SyncOperation",
    "SyncOperationResult",
    "SyncSafetyError",
    "BulkItemDisposition",
    "BulkItemResult",
    "BulkSyncCoordinator",
    "BulkSyncError",
    "BulkSyncResult",
    "RecoveryItemResult",
    "RecoveryOutcome",
    "RecoveryReport",
    "JournalItem",
    "OperationBatch",
    "OperationBatchStatus",
    "OperationItemStatus",
    "OperationJournal",
    "OperationJournalEntry",
    "OperationJournalError",
    "DiagnosticCode",
    "DiagnosticSeverity",
    "RepositoryDiagnostic",
    "RepositoryDiagnosticReport",
    "RepositoryDiagnosticsService",
    "RepositoryHealth",
]


from .diagnostics import (
    DiagnosticCode,
    DiagnosticSeverity,
    RepositoryDiagnostic,
    RepositoryDiagnosticReport,
    RepositoryDiagnosticsService,
    RepositoryHealth,
)
