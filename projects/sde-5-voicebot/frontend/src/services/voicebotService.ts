import type {
  ApprovalDecisionResult,
  AudioDeviceInfo,
  ContextSource,
  PermissionState,
  SessionStreamEvent,
  StartSessionParams,
  VoiceSession,
  VoicebotServiceAdapter,
} from '../types';
import { sanitizeUnknownError } from '../utils/formatters';
import { safeLogger } from '../utils/logger';

export class VoicebotService {
  constructor(private readonly adapter: VoicebotServiceAdapter) {}

  dispose() { this.adapter.dispose?.(); }

  get isMockMode(): boolean {
    return this.adapter.isMockAdapter;
  }

  get adapterLabel(): string {
    return this.adapter.adapterLabel;
  }

  async listDevices(): Promise<AudioDeviceInfo[]> {
    try {
      return await this.adapter.listDevices();
    } catch (error) {
      const safe = sanitizeUnknownError(error);
      safeLogger.error('VoicebotService.listDevices', safe.message, { code: safe.code });
      throw safe;
    }
  }

  async requestPermission(requestedState?: PermissionState): Promise<PermissionState> {
    try {
      return await this.adapter.requestPermission(requestedState);
    } catch (error) {
      const safe = sanitizeUnknownError(error);
      safeLogger.error('VoicebotService.requestPermission', safe.message, { code: safe.code });
      throw safe;
    }
  }

  async getContextSources(): Promise<ContextSource[]> {
    try {
      return await this.adapter.getInitialContextSources();
    } catch (error) {
      const safe = sanitizeUnknownError(error);
      safeLogger.error('VoicebotService.getContextSources', safe.message, { code: safe.code });
      throw safe;
    }
  }

  async setScreenContextSharing(enabled: boolean): Promise<ContextSource[]> {
    try {
      return await this.adapter.updateScreenContextSharing(enabled);
    } catch (error) {
      const safe = sanitizeUnknownError(error);
      safeLogger.error('VoicebotService.setScreenContextSharing', safe.message, { code: safe.code });
      throw safe;
    }
  }

  async startSession(params: StartSessionParams): Promise<VoiceSession> {
    try {
      safeLogger.info('VoicebotService.startSession', 'Starting voice session', {
        deviceName: params.deviceName,
        permissionState: params.permissionState,
        screenContextOptIn: params.privacySettings.screenContextOptIn,
      });
      return await this.adapter.startSession(params);
    } catch (error) {
      const safe = sanitizeUnknownError(error);
      safeLogger.warn('VoicebotService.startSession', safe.message, { code: safe.code });
      throw safe;
    }
  }

  async pauseSession(sessionId: string): Promise<VoiceSession> {
    try {
      return await this.adapter.pauseSession(sessionId);
    } catch (error) {
      throw sanitizeUnknownError(error);
    }
  }

  async resumeSession(sessionId: string): Promise<VoiceSession> {
    try {
      return await this.adapter.resumeSession(sessionId);
    } catch (error) {
      throw sanitizeUnknownError(error);
    }
  }

  async stopSession(sessionId: string): Promise<VoiceSession> {
    try {
      return await this.adapter.stopSession(sessionId);
    } catch (error) {
      throw sanitizeUnknownError(error);
    }
  }

  subscribe(
    sessionId: string,
    listener: (event: SessionStreamEvent) => void,
  ): () => void {
    return this.adapter.subscribe(sessionId, listener);
  }

  async submitApprovalDecision(
    sessionId: string,
    approvalId: string,
    decision: 'approved' | 'rejected',
  ): Promise<ApprovalDecisionResult> {
    try {
      const result = await this.adapter.submitApprovalDecision(
        sessionId,
        approvalId,
        decision,
      );
      safeLogger.info('VoicebotService.submitApprovalDecision', 'Decision received', {
        decision: result.decision,
        executed: result.executed,
      });
      return result;
    } catch (error) {
      throw sanitizeUnknownError(error);
    }
  }

  async retryPendingStep(sessionId: string): Promise<void> {
    try {
      await this.adapter.retryPendingStep(sessionId);
    } catch (error) {
      throw sanitizeUnknownError(error);
    }
  }

  async triggerSimulation(
    sessionId: string,
    kind:
      | 'interim_revision'
      | 'duplicate_replay'
      | 'timeout_error'
      | 'approval_request'
      | 'connection_drop',
  ): Promise<void> {
    if (!this.adapter.triggerSimulation) {
      return;
    }
    try {
      await this.adapter.triggerSimulation(sessionId, kind);
    } catch (error) {
      throw sanitizeUnknownError(error);
    }
  }

  async getExecutedActionsLog(): Promise<ApprovalDecisionResult[]> {
    if (!this.adapter.getExecutedActionsLog) {
      return [];
    }
    return this.adapter.getExecutedActionsLog();
  }
}
