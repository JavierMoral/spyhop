from enum import StrEnum


class RunStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    PREPARING = "PREPARING"
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING_FOR_HUMAN = "WAITING_FOR_HUMAN"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @property
    def terminal(self) -> bool:
        return self in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED)


class WaitingReason(StrEnum):
    PLAN_REVIEW = "plan_review"
    AGENT_QUESTION = "agent_question"
    UNKNOWN_STATE = "unknown_state"
    # The turn of the agent still runs, but its log did not change for
    # agents.stall_minutes, or it repeats the same tool call.
    AGENT_STALLED = "agent_stalled"
    # The checkpoints of the workflow do not all pass on the current HEAD:
    # a verdict is missing, is FAIL, or is for an older HEAD.
    CHECKPOINTS_MISSING = "checkpoints_missing"
    CHECKPOINTS_FAILED = "checkpoints_failed"
    CHECKPOINTS_STALE = "checkpoints_stale"
    # Not a WAITING_FOR_HUMAN reason: a pending run waiting for free disk
    # space to create its worktree. It resumes by itself.
    DISK_SPACE = "disk_space"
    # Not a WAITING_FOR_HUMAN reason either: a preparing run whose worktree
    # script exited with TRY_AGAIN_EXIT_CODE. It runs again every cycle.
    WORKTREE_SCRIPT = "worktree_script"
    # Not a WAITING_FOR_HUMAN reason either: a preparing run whose ticket
    # is blocked by tickets that are not done (`is blocked by` or `depends
    # on`). It resumes by itself when they are done.
    BLOCKED_BY_TICKETS = "blocked_by_tickets"


class WorktreeStatus(StrEnum):
    ACTIVE = "ACTIVE"
    REMOVING = "REMOVING"
    CLEANUP_BLOCKED = "CLEANUP_BLOCKED"
    REMOVED = "REMOVED"


class SessionStatus(StrEnum):
    LAUNCHING = "LAUNCHING"  # operation id stored, Orca's answer not received yet
    LAUNCHED = "LAUNCHED"
    FINISHED = "FINISHED"  # the Orca session of the agent ended (old runs)
    FAILED = "FAILED"
