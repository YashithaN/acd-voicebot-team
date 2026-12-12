import type {
  ApprovalDecisionResult,
  AudioDeviceInfo,
  ContextSource,
  PermissionState,
  VoiceSession,
  VoicebotServiceAdapter,
} from '../types';
import { MockVoicebotAdapter } from '../mocks/mockAdapter';
import { toSafeError } from '../utils/formatters';

/**
 * Integration boundary for a future HTTP/WebSocket backend.
 *
 * The current repository (`projects/sde-5-voicebot/`) only exposes local Python
 * classes (`MockAudioDevice`, `AudioLifecycle`, `SpeechToTextOrchestrator`) and
 * does not define HTTP or WebSocket endpoints yet.
 *
 * Rather than inventing undocumented endpoints, this adapter fails safely with
 * `UNSUPPORTED_BACKEND` until backend contracts are published.
 */
export class FutureBackendAdapter implements VoicebotServiceAdapter {
  readonly isMockAdapter = false;
  readonly adapterLabel = 'Unconfigured Live Backend Boundary';

  private readonly baseUrl: string;

  constructor(baseUrl: string) {
    this.baseUrl = baseUrl;
  }

  private unsupported(): never {
    throw toSafeError(
      'UNSUPPORTED_BACKEND',
      `Live backend adapter (${this.baseUrl || 'unset'}) is not yet wired to HTTP/WebSocket endpoints. Use Mock Mode.`,
      false,
    );
  }

  async listDevices(): Promise<AudioDeviceInfo[]> {
    return this.unsupported();
  }

  async requestPermission(): Promise<PermissionState> {
    return this.unsupported();
  }

  async getInitialContextSources(): Promise<ContextSource[]> {
    return this.unsupported();
  }

  async updateScreenContextSharing(): Promise<ContextSource[]> {
    return this.unsupported();
  }

  async startSession(): Promise<VoiceSession> {
    return this.unsupported();
  }

  async pauseSession(): Promise<VoiceSession> {
    return this.unsupported();
  }

  async resumeSession(): Promise<VoiceSession> {
    return this.unsupported();
  }

  async stopSession(): Promise<VoiceSession> {
    return this.unsupported();
  }

  subscribe(): () => void {
    return () => {};
  }

  async submitApprovalDecision(): Promise<ApprovalDecisionResult> {
    return this.unsupported();
  }

  async retryPendingStep(): Promise<void> {
    return this.unsupported();
  }
}

export function createVoicebotAdapter(): VoicebotServiceAdapter {
  const useMock = import.meta.env.VITE_USE_MOCK_ADAPTER !== 'false';
  if (useMock) {
    return new MockVoicebotAdapter();
  }
  const baseUrl = import.meta.env.VITE_API_BASE_URL ?? '';
  return new FutureBackendAdapter(baseUrl);
}
