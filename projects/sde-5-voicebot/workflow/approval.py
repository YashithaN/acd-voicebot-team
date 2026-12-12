"""Approval lifecycle manager with expiry, rejection, and duplicate protection."""

import threading
from typing import Callable, Dict, List, Optional, Sequence

from workflow.audit import AuditLogger
from workflow.schemas import (
    ApprovalError,
    ApprovalRequest,
    ApprovalStatus,
    RiskLevel,
)


ClockMs = Callable[[], int]
DEFAULT_APPROVAL_TTL_MS = 120_000


class ApprovalManager:
    """Manages human-in-the-loop approval requests safely and deterministically."""

    def __init__(
        self,
        audit_logger: Optional[AuditLogger] = None,
        clock_ms: Optional[ClockMs] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._audit = audit_logger
        self._clock_ms = clock_ms or self._default_clock_ms
        self._tick = 0
        self._requests: Dict[str, ApprovalRequest] = {}
        self._step_index: Dict[tuple[str, str], str] = {}

    def _default_clock_ms(self) -> int:
        self._tick += 10
        return 1_000_000 + self._tick

    def _now_ms(self) -> int:
        return int(self._clock_ms())

    def create_request(
        self,
        workflow_id: str,
        step_id: str,
        action_name: str,
        summary: str,
        target_resource: str,
        risk_level: RiskLevel,
        risk_reasons: Sequence[str],
        reversible: bool,
        ttl_ms: int = DEFAULT_APPROVAL_TTL_MS,
        approval_id: Optional[str] = None,
    ) -> ApprovalRequest:
        """Create a new ApprovalRequest, rejecting duplicate requests for the same step."""
        if not isinstance(ttl_ms, int) or isinstance(ttl_ms, bool) or ttl_ms <= 0:
            raise ApprovalError("ttl_ms must be a positive integer.")

        with self._lock:
            step_key = (workflow_id, step_id)
            if step_key in self._step_index:
                existing_id = self._step_index[step_key]
                if self._audit is not None:
                    self._audit.record(
                        workflow_id=workflow_id,
                        step_id=step_id,
                        event_type="approval_duplicate_rejected",
                        outcome="rejected",
                        details={"existing_approval_id": existing_id},
                    )
                raise ApprovalError(
                    f"Duplicate approval request for workflow '{workflow_id}' step '{step_id}' "
                    f"(existing '{existing_id}')."
                )

            req_id = approval_id or f"apr-{workflow_id}-{step_id}"
            if req_id in self._requests:
                raise ApprovalError(f"Duplicate approval_id '{req_id}'.")

            now = self._now_ms()
            request = ApprovalRequest(
                approval_id=req_id,
                workflow_id=workflow_id,
                step_id=step_id,
                action_name=action_name,
                summary=summary,
                target_resource=target_resource,
                risk_level=risk_level,
                risk_reasons=tuple(risk_reasons),
                reversible=reversible,
                created_at_ms=now,
                expires_at_ms=now + ttl_ms,
                status=ApprovalStatus.PENDING,
            )
            self._requests[req_id] = request
            self._step_index[step_key] = req_id

        if self._audit is not None:
            self._audit.record(
                workflow_id=workflow_id,
                step_id=step_id,
                event_type="approval_requested",
                outcome="pending",
                details={
                    "approval_id": req_id,
                    "action_name": action_name,
                    "risk_level": request.risk_level.value,
                    "expires_at_ms": request.expires_at_ms,
                },
            )
        return request

    def get_request(self, approval_id: str) -> ApprovalRequest:
        """Retrieve an ApprovalRequest by ID or raise ApprovalError."""
        with self._lock:
            req = self._requests.get(approval_id)
            if req is None:
                raise ApprovalError(f"Unknown approval_id '{approval_id}'.")
            return req

    def get_for_step(self, workflow_id: str, step_id: str) -> Optional[ApprovalRequest]:
        """Return the ApprovalRequest for (workflow_id, step_id) if one exists."""
        with self._lock:
            req_id = self._step_index.get((workflow_id, step_id))
            return self._requests.get(req_id) if req_id else None

    def list_requests(self, workflow_id: Optional[str] = None) -> List[ApprovalRequest]:
        """Return all approval requests, optionally filtered by workflow_id."""
        with self._lock:
            items = list(self._requests.values())
        if workflow_id is not None:
            items = [item for item in items if item.workflow_id == workflow_id]
        return items

    def expire_if_needed(self, approval_id: str) -> ApprovalRequest:
        """Mark a pending approval as expired if the clock has reached expires_at_ms."""
        expired_now = False
        with self._lock:
            req = self._requests.get(approval_id)
            if req is None:
                raise ApprovalError(f"Unknown approval_id '{approval_id}'.")
            now = self._now_ms()
            if req.status == ApprovalStatus.PENDING and now >= req.expires_at_ms:
                req.status = ApprovalStatus.EXPIRED
                req.decided_at_ms = now
                req.decided_by = "system"
                req.decision_reason = "Approval window expired"
                expired_now = True

        if expired_now and self._audit is not None:
            self._audit.record(
                workflow_id=req.workflow_id,
                step_id=req.step_id,
                event_type="approval_expired",
                outcome="expired",
                actor="system",
                details={
                    "approval_id": req.approval_id,
                    "expires_at_ms": req.expires_at_ms,
                },
            )
        return req

    def approve(
        self,
        approval_id: str,
        actor: str = "user",
        reason: str = "Explicit user approval",
    ) -> ApprovalRequest:
        """Explicitly approve a pending, non-expired ApprovalRequest."""
        if not actor or not isinstance(actor, str):
            raise ApprovalError("actor must be a non-empty string.")

        req = self.expire_if_needed(approval_id)
        with self._lock:
            if req.status == ApprovalStatus.EXPIRED:
                raise ApprovalError(
                    f"Approval '{approval_id}' has expired and cannot be approved.",
                    error_code="APPROVAL_EXPIRED",
                )
            if req.status != ApprovalStatus.PENDING:
                if self._audit is not None:
                    self._audit.record(
                        workflow_id=req.workflow_id,
                        step_id=req.step_id,
                        event_type="approval_duplicate_decision_rejected",
                        outcome="rejected",
                        actor=actor,
                        details={
                            "approval_id": req.approval_id,
                            "current_status": req.status.value,
                        },
                    )
                raise ApprovalError(
                    f"Approval '{approval_id}' already resolved with status '{req.status.value}'.",
                    error_code="DUPLICATE_APPROVAL_DECISION",
                )

            now = self._now_ms()
            req.status = ApprovalStatus.APPROVED
            req.decided_at_ms = now
            req.decided_by = actor
            req.decision_reason = reason

        if self._audit is not None:
            self._audit.record(
                workflow_id=req.workflow_id,
                step_id=req.step_id,
                event_type="approval_approved",
                outcome="approved",
                actor=actor,
                details={"approval_id": req.approval_id, "reason": reason},
            )
        return req

    def reject(
        self,
        approval_id: str,
        actor: str = "user",
        reason: str = "Rejected by user",
    ) -> ApprovalRequest:
        """Explicitly reject a pending, non-expired ApprovalRequest."""
        if not actor or not isinstance(actor, str):
            raise ApprovalError("actor must be a non-empty string.")

        req = self.expire_if_needed(approval_id)
        with self._lock:
            if req.status == ApprovalStatus.EXPIRED:
                raise ApprovalError(
                    f"Approval '{approval_id}' has expired and cannot be rejected.",
                    error_code="APPROVAL_EXPIRED",
                )
            if req.status != ApprovalStatus.PENDING:
                if self._audit is not None:
                    self._audit.record(
                        workflow_id=req.workflow_id,
                        step_id=req.step_id,
                        event_type="approval_duplicate_decision_rejected",
                        outcome="rejected",
                        actor=actor,
                        details={
                            "approval_id": req.approval_id,
                            "current_status": req.status.value,
                        },
                    )
                raise ApprovalError(
                    f"Approval '{approval_id}' already resolved with status '{req.status.value}'.",
                    error_code="DUPLICATE_APPROVAL_DECISION",
                )

            now = self._now_ms()
            req.status = ApprovalStatus.REJECTED
            req.decided_at_ms = now
            req.decided_by = actor
            req.decision_reason = reason

        if self._audit is not None:
            self._audit.record(
                workflow_id=req.workflow_id,
                step_id=req.step_id,
                event_type="approval_rejected",
                outcome="rejected",
                actor=actor,
                details={"approval_id": req.approval_id, "reason": reason},
            )
        return req

    def ensure_approved(self, approval_id: str, workflow_id: str, step_id: str) -> ApprovalRequest:
        """Verify approval exists, matches step, and is validly APPROVED."""
        req = self.expire_if_needed(approval_id)
        if req.workflow_id != workflow_id or req.step_id != step_id:
            raise ApprovalError(
                f"Approval '{approval_id}' is bound to ({req.workflow_id}, {req.step_id}), "
                f"not ({workflow_id}, {step_id})."
            )
        if req.status == ApprovalStatus.REJECTED:
            raise ApprovalError(
                f"Approval '{approval_id}' was rejected; execution prohibited.",
                error_code="APPROVAL_REJECTED",
            )
        if req.status == ApprovalStatus.EXPIRED:
            raise ApprovalError(
                f"Approval '{approval_id}' expired; execution prohibited.",
                error_code="APPROVAL_EXPIRED",
            )
        if req.status != ApprovalStatus.APPROVED:
            raise ApprovalError(
                f"Approval '{approval_id}' is not approved (status='{req.status.value}').",
                error_code="APPROVAL_PENDING",
            )
        return req
