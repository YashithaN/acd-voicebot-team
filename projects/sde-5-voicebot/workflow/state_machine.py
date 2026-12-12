"""Workflow lifecycle state machine with documented legal transitions."""

from typing import Dict, FrozenSet

from workflow.schemas import StateTransitionError, WorkflowState


LEGAL_TRANSITIONS: Dict[WorkflowState, FrozenSet[WorkflowState]] = {
    WorkflowState.DRAFT: frozenset(
        {
            WorkflowState.AWAITING_APPROVAL,
            WorkflowState.RUNNING,
            WorkflowState.FAILED,
            WorkflowState.CANCELLED,
        }
    ),
    WorkflowState.AWAITING_APPROVAL: frozenset(
        {
            WorkflowState.RUNNING,
            WorkflowState.PAUSED,
            WorkflowState.FAILED,
            WorkflowState.CANCELLED,
        }
    ),
    WorkflowState.RUNNING: frozenset(
        {
            WorkflowState.AWAITING_APPROVAL,
            WorkflowState.PAUSED,
            WorkflowState.SUCCEEDED,
            WorkflowState.FAILED,
            WorkflowState.CANCELLED,
        }
    ),
    WorkflowState.PAUSED: frozenset(
        {
            WorkflowState.RUNNING,
            WorkflowState.AWAITING_APPROVAL,
            WorkflowState.FAILED,
            WorkflowState.CANCELLED,
        }
    ),
    WorkflowState.SUCCEEDED: frozenset(),
    WorkflowState.FAILED: frozenset(),
    WorkflowState.CANCELLED: frozenset(),
}

TERMINAL_STATES: FrozenSet[WorkflowState] = frozenset(
    {WorkflowState.SUCCEEDED, WorkflowState.FAILED, WorkflowState.CANCELLED}
)


class WorkflowStateMachine:
    """Enforces legal workflow state transitions."""

    def __init__(self, initial_state: WorkflowState = WorkflowState.DRAFT) -> None:
        if not isinstance(initial_state, WorkflowState):
            initial_state = WorkflowState(initial_state)
        self._state: WorkflowState = initial_state

    @property
    def state(self) -> WorkflowState:
        """Current workflow state."""
        return self._state

    @property
    def is_terminal(self) -> bool:
        """Return True when the workflow is in a terminal state."""
        return self._state in TERMINAL_STATES

    def can_transition(self, target_state: WorkflowState) -> bool:
        """Return True if transitioning to target_state is legal."""
        if not isinstance(target_state, WorkflowState):
            target_state = WorkflowState(target_state)
        return target_state in LEGAL_TRANSITIONS[self._state]

    def transition(self, target_state: WorkflowState) -> WorkflowState:
        """Transition to target_state or raise StateTransitionError."""
        if not isinstance(target_state, WorkflowState):
            target_state = WorkflowState(target_state)
        if not self.can_transition(target_state):
            raise StateTransitionError(
                f"Illegal workflow state transition: {self._state.value} -> {target_state.value}."
            )
        self._state = target_state
        return self._state

    def restore_for_recovery(self) -> WorkflowState:
        """Transition a FAILED workflow to RUNNING only during checkpoint recovery."""
        if self._state != WorkflowState.FAILED:
            raise StateTransitionError(
                f"Checkpoint recovery is only allowed from failed state, got '{self._state.value}'."
            )
        self._state = WorkflowState.RUNNING
        return self._state
