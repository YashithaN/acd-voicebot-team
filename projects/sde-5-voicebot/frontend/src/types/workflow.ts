export type ConnectionState =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'offline'
  | 'error';

export type WorkflowStageStatus =
  | 'pending'
  | 'in_progress'
  | 'awaiting_approval'
  | 'completed'
  | 'rejected'
  | 'failed'
  | 'timed_out';

export interface WorkflowStep {
  id: string;
  title: string;
  description: string;
  status: WorkflowStageStatus;
  updatedAtMs: number;
}

export type RiskLevel = 'low' | 'medium' | 'high';

export interface PendingApproval {
  approvalId: string;
  actionName: string;
  summary: string;
  targetResource: string;
  riskLevel: RiskLevel;
  riskReasons: string[];
  reversible: boolean;
  expiresAtMs: number;
  status: 'pending' | 'approved' | 'rejected' | 'timed_out';
}

export interface ApprovalDecisionResult {
  approvalId: string;
  actionName: string;
  decision: 'approved' | 'rejected';
  executed: boolean;
  status?: 'executed' | 'rejected' | 'failed' | 'timed_out';
  resolvedAtMs: number;
  message: string;
}
