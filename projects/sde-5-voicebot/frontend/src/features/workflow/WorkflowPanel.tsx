import { Badge, type BadgeTone } from '../../components/Badge';
import type {
  ApprovalDecisionResult,
  PendingApproval,
  WorkflowStageStatus,
  WorkflowStep,
} from '../../types';

interface WorkflowPanelProps {
  steps: WorkflowStep[];
  pendingApproval: PendingApproval | null;
  approvalHistory: ApprovalDecisionResult[];
  onOpenApprovalDialog: () => void;
  onRetryStep: () => void;
}

function getStatusTone(status: WorkflowStageStatus): BadgeTone {
  switch (status) {
    case 'completed':
      return 'success';
    case 'in_progress':
      return 'brand';
    case 'awaiting_approval':
      return 'warning';
    case 'rejected':
    case 'failed':
    case 'timed_out':
      return 'danger';
    case 'pending':
    default:
      return 'neutral';
  }
}

function getStatusLabel(status: WorkflowStageStatus): string {
  switch (status) {
    case 'awaiting_approval':
      return 'Awaiting Approval';
    case 'in_progress':
      return 'In Progress';
    case 'timed_out':
      return 'Timed Out';
    default:
      return status.charAt(0).toUpperCase() + status.slice(1);
  }
}

export function WorkflowPanel({
  steps,
  pendingApproval,
  approvalHistory,
  onOpenApprovalDialog,
  onRetryStep,
}: WorkflowPanelProps) {
  const hasTimedOutStep = steps.some(
    (s) => s.status === 'timed_out' || s.status === 'failed',
  );

  return (
    <section
      id="workflow-panel"
      className="card"
      aria-labelledby="workflow-panel-title"
    >
      <div className="card-header">
        <h2 id="workflow-panel-title" className="card-title">
          Workflow Progress
        </h2>
        {pendingApproval && pendingApproval.status === 'pending' ? (
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={onOpenApprovalDialog}
            data-testid="btn-review-approval"
          >
            Review Pending Approval
          </button>
        ) : null}
      </div>

      <ol className="workflow-list" aria-label="Workflow steps">
        {steps.map((step, index) => (
          <li
            key={step.id}
            className="workflow-item"
            data-testid={`workflow-step-${step.id}`}
          >
            <div className="workflow-item-header">
              <h3 className="item-title">
                {index + 1}. {step.title}
              </h3>
              <Badge
                tone={getStatusTone(step.status)}
                testId={`workflow-status-${step.id}`}
              >
                {getStatusLabel(step.status)}
              </Badge>
            </div>
            <p className="item-body">{step.description}</p>
          </li>
        ))}
      </ol>

      {hasTimedOutStep ? (
        <div style={{ marginTop: '0.85rem' }}>
          <button
            type="button"
            className="btn btn-primary"
            onClick={onRetryStep}
            data-testid="btn-workflow-retry"
          >
            Retry Timed-Out Step
          </button>
        </div>
      ) : null}

      {approvalHistory.length > 0 ? (
        <div style={{ marginTop: '1rem' }}>
          <h3 className="item-title" style={{ marginBottom: '0.5rem' }}>
            Action Decision Log
          </h3>
          <ul className="audit-list" data-testid="approval-audit-list">
            {approvalHistory.map((item) => (
              <li
                key={`${item.approvalId}-${item.resolvedAtMs}`}
                className="audit-item"
                data-testid={`audit-item-${item.approvalId}`}
              >
                <div className="workflow-item-header">
                  <span className="item-title">{item.actionName}</span>
                  <Badge tone={item.executed ? 'success' : 'danger'}>
                    {item.executed ? 'Executed' : item.status === 'timed_out' ? 'Expired'
                      : item.status === 'failed' ? 'Failed' : 'Not Executed (Rejected)'}
                  </Badge>
                </div>
                <p className="item-body">{item.message}</p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
