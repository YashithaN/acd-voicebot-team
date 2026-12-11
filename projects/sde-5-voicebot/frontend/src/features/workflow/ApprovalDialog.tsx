import { Badge } from '../../components/Badge';
import { useFocusTrap } from '../../hooks/useFocusTrap';
import type { PendingApproval } from '../../types';

interface ApprovalDialogProps {
  approval: PendingApproval | null;
  isOpen: boolean;
  isSubmitting: boolean;
  onApprove: () => void;
  onReject: () => void;
  onDismiss: () => void;
}

export function ApprovalDialog({
  approval,
  isOpen,
  isSubmitting,
  onApprove,
  onReject,
  onDismiss,
}: ApprovalDialogProps) {
  const dialogRef = useFocusTrap(isOpen && approval !== null, onDismiss);

  if (!isOpen || !approval) {
    return null;
  }

  const isHighRisk = approval.riskLevel === 'high';

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onDismiss();
        }
      }}
    >
      <div
        ref={dialogRef}
        className="modal-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="approval-dialog-title"
        aria-describedby="approval-dialog-summary"
        tabIndex={-1}
        data-testid="approval-dialog"
      >
        <div className="modal-header">
          <div>
            <h2 id="approval-dialog-title" className="modal-title">
              Action Approval Required
            </h2>
            <p className="item-body" style={{ marginTop: '0.2rem' }}>
              Explicit user confirmation is required before any action executes.
            </p>
          </div>
          <Badge
            tone={isHighRisk ? 'danger' : 'warning'}
            testId="approval-risk-badge"
          >
            Risk: {approval.riskLevel.toUpperCase()}
          </Badge>
        </div>

        <div id="approval-dialog-summary">
          <p style={{ margin: '0 0 0.5rem', fontWeight: 600 }}>
            Proposed Action: {approval.actionName}
          </p>
          <p style={{ margin: '0 0 0.5rem', fontSize: '0.9rem' }}>
            {approval.summary}
          </p>
          <p className="item-body">
            <strong>Target:</strong> {approval.targetResource} &bull;{' '}
            <strong>Reversible:</strong> {approval.reversible ? 'Yes' : 'No'}
          </p>
        </div>

        <div
          className={`risk-panel ${isHighRisk ? 'risk-panel-high' : ''}`}
          data-testid="approval-risk-explanation"
        >
          <h3>Risk Explanation Before Approval</h3>
          <ul>
            {approval.riskReasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>

        <div className="modal-footer">
          <button
            type="button"
            className="btn"
            onClick={onDismiss}
            disabled={isSubmitting}
            data-testid="btn-defer-approval"
          >
            Close Without Approving
          </button>
          <button
            type="button"
            className="btn btn-danger"
            onClick={onReject}
            disabled={isSubmitting}
            data-testid="btn-reject-approval"
          >
            Reject Action
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={onApprove}
            disabled={isSubmitting}
            data-testid="btn-approve-approval"
          >
            Approve &amp; Execute
          </button>
        </div>
      </div>
    </div>
  );
}
