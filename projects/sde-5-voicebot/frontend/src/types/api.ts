import type { AudioDeviceInfo, AudioState, PermissionState } from './audio';
import type { ContextSource, PrivacySettings } from './context';
import type { DemoScenario, VoiceSession } from './session';
import type { NormalizedErrorCode, TranscriptEvent } from './transcript';
import type {
  ApprovalDecisionResult,
  ConnectionState,
  PendingApproval,
  WorkflowStep,
} from './workflow';

export interface SafeError {
  code: NormalizedErrorCode;
  message: string;
  retryable: boolean;
}

export interface AssistantReply {
  id: string;
  text: string;
  sources?: { title: string; url: string }[];
}

export type SessionStreamEvent =
  | ({ type: 'assistant_reply' } & AssistantReply)
  | {
      type: 'transcript_event';
      event: TranscriptEvent;
    }
  | {
      type: 'connection_state';
      connectionState: ConnectionState;
      reconnectAttempts: number;
      note?: string;
    }
  | {
      type: 'vad_state';
      vadActive: boolean;
    }
  | {
      type: 'workflow_update';
      steps: WorkflowStep[];
    }
  | {
      type: 'approval_requested';
      approval: PendingApproval;
    }
  | {
      type: 'session_state';
      audioState: AudioState;
    };

export interface StartSessionParams {
  deviceName: string;
  permissionState: PermissionState;
  scenario?: DemoScenario;
  privacySettings: PrivacySettings;
}

export interface VoicebotServiceAdapter {
  readonly isMockAdapter: boolean;
  readonly adapterLabel: string;

  dispose?(): void;
  listDevices(): Promise<AudioDeviceInfo[]>;
  requestPermission(requestedState?: PermissionState): Promise<PermissionState>;

  getInitialContextSources(): Promise<ContextSource[]>;
  updateScreenContextSharing(enabled: boolean): Promise<ContextSource[]>;

  startSession(params: StartSessionParams): Promise<VoiceSession>;
  pauseSession(sessionId: string): Promise<VoiceSession>;
  resumeSession(sessionId: string): Promise<VoiceSession>;
  stopSession(sessionId: string): Promise<VoiceSession>;

  subscribe(
    sessionId: string,
    listener: (event: SessionStreamEvent) => void,
  ): () => void;

  submitApprovalDecision(
    sessionId: string,
    approvalId: string,
    decision: 'approved' | 'rejected',
  ): Promise<ApprovalDecisionResult>;

  retryPendingStep(sessionId: string): Promise<void>;

  /** Simulation helpers available in mock mode for deterministic demos & testing. */
  triggerSimulation?(
    sessionId: string,
    kind:
      | 'interim_revision'
      | 'duplicate_replay'
      | 'timeout_error'
      | 'approval_request'
      | 'connection_drop',
  ): Promise<void>;

  getExecutedActionsLog?(): Promise<ApprovalDecisionResult[]>;
}
