"""Safe workflow executor with approval gating, timeouts, retries, and recovery."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
import hashlib
import json
import threading
from typing import Any, Callable, Dict, Optional

from workflow.approval import ApprovalManager, DEFAULT_APPROVAL_TTL_MS
from workflow.audit import AuditLogger
from workflow.checkpoint import CheckpointManager, deserialize_step_result
from workflow.events import ProgressTracker
from workflow.schemas import (
    ApprovalError,
    ApprovalStatus,
    IdempotencyError,
    StateTransitionError,
    StepResult,
    StepStatus,
    WorkflowError,
    WorkflowPlan,
    WorkflowResult,
    WorkflowState,
    WorkflowStep,
)
from workflow.state_machine import TERMINAL_STATES, WorkflowStateMachine
from workflow.tool_registry import ToolRegistry
from workflow.validator import PlanValidator, ValidatedPlan


ClockMs = Callable[[], int]


def _hash_step_invocation(step: WorkflowStep) -> str:
    payload = {"tool_id": step.tool_id, "arguments": step.arguments}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class _IdempotencyRecord:
    workflow_id: str
    step_id: str
    invocation_hash: str
    step_result: StepResult


@dataclass
class _WorkflowRuntime:
    plan: WorkflowPlan
    validated: ValidatedPlan
    state_machine: WorkflowStateMachine
    step_results: Dict[str, StepResult] = field(default_factory=dict)
    outputs: Dict[str, Any] = field(default_factory=dict)
    pending_approval_id: Optional[str] = None
    cancellation_event: threading.Event = field(default_factory=threading.Event)
    started_at_ms: Optional[int] = None
    completed_at_ms: Optional[int] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None


class WorkflowEngine:
    """Orchestrates safe, deterministic, approval-gated workflow execution."""

    def __init__(
        self,
        registry: ToolRegistry,
        audit_logger: Optional[AuditLogger] = None,
        progress_tracker: Optional[ProgressTracker] = None,
        approval_manager: Optional[ApprovalManager] = None,
        checkpoint_manager: Optional[CheckpointManager] = None,
        clock_ms: Optional[ClockMs] = None,
        approval_ttl_ms: int = DEFAULT_APPROVAL_TTL_MS,
    ) -> None:
        self._lock = threading.Lock()
        self._tick = 0
        self._clock_ms = clock_ms or self._default_clock_ms
        self.audit_logger = audit_logger or AuditLogger(clock_ms=self._clock_ms)
        self.progress_tracker = progress_tracker or ProgressTracker(clock_ms=self._clock_ms)
        self.registry = registry
        self.validator = PlanValidator(registry=registry, audit_logger=self.audit_logger)
        self.approval_manager = approval_manager or ApprovalManager(
            audit_logger=self.audit_logger,
            clock_ms=self._clock_ms,
        )
        self.checkpoint_manager = checkpoint_manager or CheckpointManager(
            audit_logger=self.audit_logger,
            clock_ms=self._clock_ms,
        )
        self._approval_ttl_ms = approval_ttl_ms
        self._workflows: Dict[str, _WorkflowRuntime] = {}
        self._idempotency_store: Dict[str, _IdempotencyRecord] = {}

    def _default_clock_ms(self) -> int:
        self._tick += 10
        return 1_000_000 + self._tick

    def _now_ms(self) -> int:
        return int(self._clock_ms())

    def submit(self, plan: WorkflowPlan) -> _WorkflowRuntime:
        """Register and validate a WorkflowPlan without executing steps yet."""
        if not isinstance(plan, WorkflowPlan):
            raise WorkflowError("plan must be a WorkflowPlan instance.", "VALIDATION_ERROR")

        with self._lock:
            if plan.workflow_id in self._workflows:
                self.audit_logger.record(
                    workflow_id=plan.workflow_id,
                    event_type="duplicate_workflow_rejected",
                    outcome="rejected",
                    details={"reason": "Duplicate workflow_id submission"},
                )
                raise IdempotencyError(
                    f"Duplicate workflow submission for workflow_id '{plan.workflow_id}'.",
                    error_code="DUPLICATE_WORKFLOW",
                )

        self.audit_logger.record(
            workflow_id=plan.workflow_id,
            event_type="workflow_created",
            outcome="ok",
            details={"name": plan.name, "session_id": plan.session_id},
        )

        validated = self.validator.validate(plan)
        runtime = _WorkflowRuntime(
            plan=plan,
            validated=validated,
            state_machine=WorkflowStateMachine(WorkflowState.DRAFT),
            started_at_ms=self._now_ms(),
        )
        for step in validated.ordered_steps:
            runtime.step_results[step.step_id] = StepResult(
                step_id=step.step_id,
                tool_id=step.tool_id,
                status=StepStatus.PENDING,
                idempotency_key=step.idempotency_key or "",
            )

        with self._lock:
            if plan.workflow_id in self._workflows:
                raise IdempotencyError(
                    f"Duplicate workflow submission for workflow_id '{plan.workflow_id}'.",
                    error_code="DUPLICATE_WORKFLOW",
                )
            self._workflows[plan.workflow_id] = runtime

        self.progress_tracker.emit(
            workflow_id=plan.workflow_id,
            workflow_state=runtime.state_machine.state,
            completed_steps=0,
            total_steps=len(validated.ordered_steps),
            message=f"Workflow '{plan.name}' validated in draft state.",
        )
        return runtime

    def run(self, plan: WorkflowPlan) -> WorkflowResult:
        """Submit, validate, and execute a WorkflowPlan up to completion or approval gate."""
        runtime = self.submit(plan)
        runtime.state_machine.transition(WorkflowState.RUNNING)
        return self._execute_loop(runtime)

    def get_state(self, workflow_id: str) -> WorkflowState:
        """Return current WorkflowState for workflow_id."""
        return self._get_runtime(workflow_id).state_machine.state

    def get_result(self, workflow_id: str) -> WorkflowResult:
        """Return a WorkflowResult snapshot for workflow_id."""
        return self._build_result(self._get_runtime(workflow_id))

    def pause(self, workflow_id: str, reason: str = "Paused by operator") -> WorkflowResult:
        """Pause a running or awaiting_approval workflow and save a checkpoint."""
        runtime = self._get_runtime(workflow_id)
        runtime.state_machine.transition(WorkflowState.PAUSED)
        self.audit_logger.record(
            workflow_id=workflow_id,
            event_type="workflow_paused",
            outcome="paused",
            details={"reason": reason},
        )
        self._save_checkpoint(runtime)
        self.progress_tracker.emit(
            workflow_id=workflow_id,
            workflow_state=runtime.state_machine.state,
            completed_steps=self._completed_count(runtime),
            total_steps=len(runtime.validated.ordered_steps),
            message=reason,
        )
        return self._build_result(runtime)

    def resume(self, workflow_id: str) -> WorkflowResult:
        """Resume a paused or awaiting_approval workflow from its verified checkpoint."""
        runtime = self._get_runtime(workflow_id)
        if runtime.state_machine.state not in (
            WorkflowState.PAUSED,
            WorkflowState.AWAITING_APPROVAL,
        ):
            runtime.state_machine.transition(WorkflowState.RUNNING)  # raises StateTransitionError

        if self.checkpoint_manager.has_checkpoint(workflow_id):
            ckpt = self.checkpoint_manager.load(workflow_id)
            for sid, serialized in ckpt.step_results.items():
                restored = deserialize_step_result(serialized)
                if restored.status == StepStatus.COMPLETED:
                    runtime.step_results[sid] = restored
                    if restored.output is not None:
                        runtime.outputs[sid] = restored.output

        runtime.state_machine.transition(WorkflowState.RUNNING)
        self.audit_logger.record(
            workflow_id=workflow_id,
            event_type="workflow_resumed",
            outcome="ok",
            details={"completed_steps": self._completed_count(runtime)},
        )
        self.progress_tracker.emit(
            workflow_id=workflow_id,
            workflow_state=runtime.state_machine.state,
            completed_steps=self._completed_count(runtime),
            total_steps=len(runtime.validated.ordered_steps),
            message="Workflow resumed from checkpoint.",
        )
        return self._execute_loop(runtime)

    def recover(self, workflow_id: str) -> WorkflowResult:
        """Recover a FAILED workflow from checkpoint without re-running completed steps."""
        runtime = self._get_runtime(workflow_id)
        ckpt = self.checkpoint_manager.load(workflow_id)
        runtime.state_machine.restore_for_recovery()
        runtime.error_code = None
        runtime.error_message = None
        runtime.completed_at_ms = None

        for sid, serialized in ckpt.step_results.items():
            restored = deserialize_step_result(serialized)
            if restored.status == StepStatus.COMPLETED:
                runtime.step_results[sid] = restored
                if restored.output is not None:
                    runtime.outputs[sid] = restored.output
            else:
                runtime.step_results[sid] = StepResult(
                    step_id=sid,
                    tool_id=restored.tool_id,
                    status=StepStatus.PENDING,
                    idempotency_key=restored.idempotency_key,
                )

        self.audit_logger.record(
            workflow_id=workflow_id,
            step_id=ckpt.failed_step_id,
            event_type="workflow_recovered",
            outcome="ok",
            details={
                "checkpoint_id": ckpt.checkpoint_id,
                "completed_steps_preserved": list(ckpt.completed_step_ids),
            },
        )
        self.progress_tracker.emit(
            workflow_id=workflow_id,
            workflow_state=runtime.state_machine.state,
            completed_steps=self._completed_count(runtime),
            total_steps=len(runtime.validated.ordered_steps),
            step_id=ckpt.failed_step_id,
            message=f"Recovering workflow from failed step '{ckpt.failed_step_id}'.",
        )
        return self._execute_loop(runtime)

    def cancel(self, workflow_id: str, reason: str = "Cancelled by user") -> WorkflowResult:
        """Cancel an active workflow and prevent any unexecuted steps from running."""
        runtime = self._get_runtime(workflow_id)
        runtime.cancellation_event.set()
        runtime.state_machine.transition(WorkflowState.CANCELLED)
        runtime.completed_at_ms = self._now_ms()
        runtime.error_code = "WORKFLOW_CANCELLED"
        runtime.error_message = reason

        for sid, res in runtime.step_results.items():
            if res.status in (
                StepStatus.PENDING,
                StepStatus.AWAITING_APPROVAL,
                StepStatus.IN_PROGRESS,
            ):
                runtime.step_results[sid] = StepResult(
                    step_id=res.step_id,
                    tool_id=res.tool_id,
                    status=StepStatus.CANCELLED,
                    idempotency_key=res.idempotency_key,
                    attempts=res.attempts,
                    error_code="WORKFLOW_CANCELLED",
                    error_message=reason,
                    started_at_ms=res.started_at_ms,
                    completed_at_ms=runtime.completed_at_ms,
                )

        self.audit_logger.record(
            workflow_id=workflow_id,
            event_type="workflow_cancelled",
            outcome="cancelled",
            details={"reason": reason},
        )
        self._save_checkpoint(runtime)
        self.progress_tracker.emit(
            workflow_id=workflow_id,
            workflow_state=runtime.state_machine.state,
            completed_steps=self._completed_count(runtime),
            total_steps=len(runtime.validated.ordered_steps),
            message=reason,
        )
        return self._build_result(runtime)

    def submit_approval_decision(
        self,
        approval_id: str,
        decision: str,
        actor: str = "user",
        reason: str = "",
    ) -> WorkflowResult:
        """Apply an explicit approve/reject decision and advance or halt the workflow."""
        if decision not in ("approved", "rejected"):
            raise ApprovalError(f"Invalid approval decision '{decision}'.")

        req = self.approval_manager.get_request(approval_id)
        runtime = self._get_runtime(req.workflow_id)
        if runtime.state_machine.is_terminal:
            raise StateTransitionError(
                f"Workflow '{req.workflow_id}' is already in terminal state "
                f"'{runtime.state_machine.state.value}'."
            )

        if decision == "approved":
            try:
                self.approval_manager.approve(
                    approval_id,
                    actor=actor,
                    reason=reason or "Explicit user approval",
                )
            except ApprovalError as exc:
                if exc.error_code == "DUPLICATE_APPROVAL_DECISION":
                    raise
                self._handle_approval_blocker(runtime, req.step_id, exc)
                return self._build_result(runtime)

            runtime.pending_approval_id = None
            return self.resume(req.workflow_id)

        try:
            self.approval_manager.reject(
                approval_id,
                actor=actor,
                reason=reason or "Rejected by user",
            )
        except ApprovalError as exc:
            if exc.error_code == "DUPLICATE_APPROVAL_DECISION":
                raise
            self._handle_approval_blocker(runtime, req.step_id, exc)
            return self._build_result(runtime)

        runtime.pending_approval_id = None
        runtime.step_results[req.step_id] = StepResult(
            step_id=req.step_id,
            tool_id=runtime.step_results[req.step_id].tool_id,
            status=StepStatus.REJECTED,
            idempotency_key=runtime.step_results[req.step_id].idempotency_key,
            error_code="APPROVAL_REJECTED",
            error_message=reason or "Rejected by user",
            completed_at_ms=self._now_ms(),
        )
        self._fail_workflow(
            runtime,
            failed_step_id=req.step_id,
            error_code="APPROVAL_REJECTED",
            error_message=f"Approval '{approval_id}' was rejected.",
        )
        return self._build_result(runtime)

    def _execute_loop(self, runtime: _WorkflowRuntime) -> WorkflowResult:
        workflow_id = runtime.plan.workflow_id
        total_steps = len(runtime.validated.ordered_steps)

        for step in runtime.validated.ordered_steps:
            if runtime.cancellation_event.is_set() or (
                runtime.state_machine.state in TERMINAL_STATES
            ):
                break

            existing_res = runtime.step_results[step.step_id]
            if existing_res.status == StepStatus.COMPLETED:
                continue

            # Enforce idempotency key invariants before checking approval or running
            if not self._check_idempotency(runtime, step):
                return self._build_result(runtime)

            # Re-verify dependencies completed successfully
            for dep_id in step.depends_on:
                if runtime.step_results[dep_id].status != StepStatus.COMPLETED:
                    self._fail_workflow(
                        runtime,
                        failed_step_id=step.step_id,
                        error_code="DEPENDENCY_NOT_COMPLETED",
                        error_message=f"Dependency '{dep_id}' did not complete.",
                    )
                    return self._build_result(runtime)

            decision = runtime.validated.policy_decisions[step.step_id]
            if decision.requires_approval:
                gate_result = self._check_or_request_approval(runtime, step)
                if gate_result is not None:
                    return gate_result

            # Execute step safely
            step_ok = self._execute_single_step(
                runtime,
                step,
                timeout_seconds=decision.effective_timeout_seconds,
                max_retries=decision.effective_max_retries,
            )
            if not step_ok:
                return self._build_result(runtime)

        if runtime.state_machine.state == WorkflowState.RUNNING:
            runtime.state_machine.transition(WorkflowState.SUCCEEDED)
            runtime.completed_at_ms = self._now_ms()
            self._save_checkpoint(runtime)
            self.audit_logger.record(
                workflow_id=workflow_id,
                event_type="workflow_succeeded",
                outcome="succeeded",
                details={"completed_steps": total_steps},
            )
            self.progress_tracker.emit(
                workflow_id=workflow_id,
                workflow_state=runtime.state_machine.state,
                completed_steps=total_steps,
                total_steps=total_steps,
                message="Workflow completed successfully.",
            )

        return self._build_result(runtime)

    def _check_idempotency(self, runtime: _WorkflowRuntime, step: WorkflowStep) -> bool:
        key = step.idempotency_key or ""
        inv_hash = _hash_step_invocation(step)
        with self._lock:
            record = self._idempotency_store.get(key)

        if record is None:
            return True

        if (
            record.workflow_id == runtime.plan.workflow_id
            and record.step_id == step.step_id
            and record.invocation_hash == inv_hash
            and record.step_result.status == StepStatus.COMPLETED
        ):
            runtime.step_results[step.step_id] = record.step_result
            if record.step_result.output is not None:
                runtime.outputs[step.step_id] = record.step_result.output
            return True

        self.audit_logger.record(
            workflow_id=runtime.plan.workflow_id,
            step_id=step.step_id,
            event_type="idempotency_violation",
            outcome="rejected",
            details={
                "idempotency_key": key,
                "existing_workflow_id": record.workflow_id,
                "existing_step_id": record.step_id,
            },
        )
        runtime.step_results[step.step_id] = StepResult(
            step_id=step.step_id,
            tool_id=step.tool_id,
            status=StepStatus.FAILED,
            idempotency_key=key,
            error_code="IDEMPOTENCY_VIOLATION",
            error_message=f"Idempotency key '{key}' conflicts with an earlier execution.",
            completed_at_ms=self._now_ms(),
        )
        self._fail_workflow(
            runtime,
            failed_step_id=step.step_id,
            error_code="IDEMPOTENCY_VIOLATION",
            error_message=f"Idempotency key '{key}' already committed for another invocation.",
        )
        return False

    def _check_or_request_approval(
        self, runtime: _WorkflowRuntime, step: WorkflowStep
    ) -> Optional[WorkflowResult]:
        workflow_id = runtime.plan.workflow_id
        spec = self.registry.get_spec(step.tool_id)
        existing = self.approval_manager.get_for_step(workflow_id, step.step_id)

        if existing is None:
            req = self.approval_manager.create_request(
                workflow_id=workflow_id,
                step_id=step.step_id,
                action_name=spec.name,
                summary=step.description or step.title,
                target_resource=step.target_resource,
                risk_level=spec.risk_level,
                risk_reasons=(
                    f"Tool '{spec.tool_id}' is classified as risk={spec.risk_level.value}.",
                    f"Requires explicit human approval before executing against {step.target_resource}.",
                ),
                reversible=spec.reversible,
                ttl_ms=self._approval_ttl_ms,
            )
            runtime.pending_approval_id = req.approval_id
            runtime.step_results[step.step_id] = StepResult(
                step_id=step.step_id,
                tool_id=step.tool_id,
                status=StepStatus.AWAITING_APPROVAL,
                idempotency_key=step.idempotency_key or "",
            )
            runtime.state_machine.transition(WorkflowState.AWAITING_APPROVAL)
            self._save_checkpoint(runtime)
            self.progress_tracker.emit(
                workflow_id=workflow_id,
                workflow_state=runtime.state_machine.state,
                completed_steps=self._completed_count(runtime),
                total_steps=len(runtime.validated.ordered_steps),
                step_id=step.step_id,
                step_status=StepStatus.AWAITING_APPROVAL,
                message=f"Step '{step.step_id}' awaiting approval ({req.approval_id}).",
            )
            return self._build_result(runtime)

        try:
            self.approval_manager.ensure_approved(
                existing.approval_id, workflow_id, step.step_id
            )
            return None
        except ApprovalError as exc:
            if existing.status == ApprovalStatus.PENDING:
                runtime.pending_approval_id = existing.approval_id
                if runtime.state_machine.state != WorkflowState.AWAITING_APPROVAL:
                    runtime.state_machine.transition(WorkflowState.AWAITING_APPROVAL)
                return self._build_result(runtime)

            self._handle_approval_blocker(runtime, step.step_id, exc)
            return self._build_result(runtime)

    def _handle_approval_blocker(
        self, runtime: _WorkflowRuntime, step_id: str, exc: ApprovalError
    ) -> None:
        runtime.pending_approval_id = None
        step_status = (
            StepStatus.TIMED_OUT
            if exc.error_code == "APPROVAL_EXPIRED"
            else StepStatus.REJECTED
        )
        prev = runtime.step_results[step_id]
        runtime.step_results[step_id] = StepResult(
            step_id=step_id,
            tool_id=prev.tool_id,
            status=step_status,
            idempotency_key=prev.idempotency_key,
            error_code=exc.error_code,
            error_message=str(exc),
            completed_at_ms=self._now_ms(),
        )
        self._fail_workflow(
            runtime,
            failed_step_id=step_id,
            error_code=exc.error_code,
            error_message=str(exc),
        )

    def _execute_single_step(
        self,
        runtime: _WorkflowRuntime,
        step: WorkflowStep,
        timeout_seconds: float,
        max_retries: int,
    ) -> bool:
        workflow_id = runtime.plan.workflow_id
        handler = self.registry.get_handler(step.tool_id)
        started_ms = self._now_ms()
        total_steps = len(runtime.validated.ordered_steps)

        self.audit_logger.record(
            workflow_id=workflow_id,
            step_id=step.step_id,
            event_type="step_execution_started",
            outcome="running",
            details={"tool_id": step.tool_id, "idempotency_key": step.idempotency_key},
        )
        self.progress_tracker.emit(
            workflow_id=workflow_id,
            workflow_state=runtime.state_machine.state,
            completed_steps=self._completed_count(runtime),
            total_steps=total_steps,
            step_id=step.step_id,
            step_status=StepStatus.IN_PROGRESS,
            message=f"Executing step '{step.title}'.",
        )

        max_attempts = 1 + max_retries
        last_error_code = "EXECUTION_FAILED"
        last_error_message = "Step execution failed."
        timed_out = False

        for attempt in range(1, max_attempts + 1):
            if runtime.cancellation_event.is_set():
                return False

            pool = ThreadPoolExecutor(max_workers=1)
            future = pool.submit(handler, dict(step.arguments))
            try:
                output = future.result(timeout=timeout_seconds)
                pool.shutdown(wait=False, cancel_futures=True)
                completed_ms = self._now_ms()
                result = StepResult(
                    step_id=step.step_id,
                    tool_id=step.tool_id,
                    status=StepStatus.COMPLETED,
                    idempotency_key=step.idempotency_key or "",
                    attempts=attempt,
                    output=output,
                    started_at_ms=started_ms,
                    completed_at_ms=completed_ms,
                )
                runtime.step_results[step.step_id] = result
                runtime.outputs[step.step_id] = output

                with self._lock:
                    self._idempotency_store[step.idempotency_key or ""] = _IdempotencyRecord(
                        workflow_id=workflow_id,
                        step_id=step.step_id,
                        invocation_hash=_hash_step_invocation(step),
                        step_result=result,
                    )

                self.audit_logger.record(
                    workflow_id=workflow_id,
                    step_id=step.step_id,
                    event_type="step_execution_succeeded",
                    outcome="succeeded",
                    details={"tool_id": step.tool_id, "attempts": attempt},
                )
                self._save_checkpoint(runtime)
                self.progress_tracker.emit(
                    workflow_id=workflow_id,
                    workflow_state=runtime.state_machine.state,
                    completed_steps=self._completed_count(runtime),
                    total_steps=total_steps,
                    step_id=step.step_id,
                    step_status=StepStatus.COMPLETED,
                    message=f"Step '{step.title}' completed.",
                )
                return True

            except FuturesTimeoutError:
                future.cancel()
                pool.shutdown(wait=False, cancel_futures=True)
                timed_out = True
                last_error_code = "STEP_TIMEOUT"
                last_error_message = (
                    f"Step '{step.step_id}' exceeded timeout of {timeout_seconds}s."
                )
            except Exception as exc:
                pool.shutdown(wait=False, cancel_futures=True)
                timed_out = False
                last_error_code = "STEP_EXECUTION_FAILED"
                last_error_message = f"Step '{step.step_id}' failed: {type(exc).__name__}: {exc}"

            if attempt < max_attempts:
                self.audit_logger.record(
                    workflow_id=workflow_id,
                    step_id=step.step_id,
                    event_type="step_retry_scheduled",
                    outcome="retrying",
                    details={"attempt": attempt, "error_code": last_error_code},
                )

        if max_retries > 0:
            last_error_code = (
                "STEP_TIMEOUT" if timed_out else "RETRY_EXHAUSTED"
            )

        completed_ms = self._now_ms()
        step_status = StepStatus.TIMED_OUT if timed_out else StepStatus.FAILED
        runtime.step_results[step.step_id] = StepResult(
            step_id=step.step_id,
            tool_id=step.tool_id,
            status=step_status,
            idempotency_key=step.idempotency_key or "",
            attempts=max_attempts,
            error_code=last_error_code,
            error_message=last_error_message,
            started_at_ms=started_ms,
            completed_at_ms=completed_ms,
        )
        self.audit_logger.record(
            workflow_id=workflow_id,
            step_id=step.step_id,
            event_type="step_execution_failed",
            outcome="failed",
            details={
                "tool_id": step.tool_id,
                "attempts": max_attempts,
                "error_code": last_error_code,
                "reason": last_error_message,
            },
        )
        self._fail_workflow(
            runtime,
            failed_step_id=step.step_id,
            error_code=last_error_code,
            error_message=last_error_message,
        )
        return False

    def _fail_workflow(
        self,
        runtime: _WorkflowRuntime,
        failed_step_id: str,
        error_code: str,
        error_message: str,
    ) -> None:
        if runtime.state_machine.state not in TERMINAL_STATES:
            runtime.state_machine.transition(WorkflowState.FAILED)
        runtime.completed_at_ms = self._now_ms()
        runtime.error_code = error_code
        runtime.error_message = error_message

        self._save_checkpoint(runtime, failed_step_id=failed_step_id)
        self.audit_logger.record(
            workflow_id=runtime.plan.workflow_id,
            step_id=failed_step_id,
            event_type="workflow_failed",
            outcome="failed",
            details={"error_code": error_code, "reason": error_message},
        )
        self.progress_tracker.emit(
            workflow_id=runtime.plan.workflow_id,
            workflow_state=runtime.state_machine.state,
            completed_steps=self._completed_count(runtime),
            total_steps=len(runtime.validated.ordered_steps),
            step_id=failed_step_id,
            step_status=runtime.step_results[failed_step_id].status,
            message=error_message,
        )

    def _save_checkpoint(
        self, runtime: _WorkflowRuntime, failed_step_id: Optional[str] = None
    ) -> None:
        ordered_ids = tuple(s.step_id for s in runtime.validated.ordered_steps)
        executed_keys = {
            res.idempotency_key: sid
            for sid, res in runtime.step_results.items()
            if res.status == StepStatus.COMPLETED
        }
        self.checkpoint_manager.save(
            workflow_id=runtime.plan.workflow_id,
            state=runtime.state_machine.state,
            ordered_step_ids=ordered_ids,
            step_results=runtime.step_results,
            executed_idempotency_keys=executed_keys,
            failed_step_id=failed_step_id,
        )

    def _completed_count(self, runtime: _WorkflowRuntime) -> int:
        return sum(
            1
            for res in runtime.step_results.values()
            if res.status == StepStatus.COMPLETED
        )

    def _get_runtime(self, workflow_id: str) -> _WorkflowRuntime:
        with self._lock:
            runtime = self._workflows.get(workflow_id)
        if runtime is None:
            raise WorkflowError(f"Unknown workflow_id '{workflow_id}'.", "UNKNOWN_WORKFLOW")
        return runtime

    def _build_result(self, runtime: _WorkflowRuntime) -> WorkflowResult:
        wf_id = runtime.plan.workflow_id
        return WorkflowResult(
            workflow_id=wf_id,
            final_state=runtime.state_machine.state,
            step_results=dict(runtime.step_results),
            outputs=dict(runtime.outputs),
            audit_events=self.audit_logger.export_dicts(workflow_id=wf_id),
            progress_events=self.progress_tracker.export_dicts(workflow_id=wf_id),
            pending_approval_id=runtime.pending_approval_id,
            error_code=runtime.error_code,
            error_message=runtime.error_message,
            started_at_ms=runtime.started_at_ms,
            completed_at_ms=runtime.completed_at_ms,
        )
