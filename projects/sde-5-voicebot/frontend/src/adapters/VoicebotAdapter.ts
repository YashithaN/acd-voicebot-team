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
import { MockVoicebotAdapter } from '../mocks/mockAdapter';
import { toSafeError } from '../utils/formatters';

export class FutureBackendAdapter implements VoicebotServiceAdapter {
  // The backend uses simulated audio/transcription, not a physical microphone.
  readonly isMockAdapter = true;
  readonly adapterLabel = 'FastAPI Backend (Mock Audio & Transcription)';

  private readonly baseUrl: string;

  constructor(baseUrl: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, '');
  }

  private async request<T>(
    path: string,
    method = 'GET',
    body?: unknown,
  ): Promise<T> {
    if (!this.baseUrl) {
      throw toSafeError(
        'UNSUPPORTED_BACKEND',
        'Backend URL is not configured.',
        false,
      );
    }

    let response: Response;

    try {
      response = await fetch(`${this.baseUrl}${path}`, {
        method,
        headers: { 'Content-Type': 'application/json' },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
    } catch {
      throw toSafeError(
        'CONNECTION_LOST',
        'Cannot connect to the Voice Bot backend. Check that the server is running.',
        true,
      );
    }

    if (!response.ok) {
      let detail = `Backend request failed (${response.status}).`;

      try {
        const payload = await response.json();
        if (typeof payload.detail === 'string') detail = payload.detail;
      } catch {
        // Keep the safe fallback message.
      }

      const code =
        response.status === 403
          ? 'PERMISSION_DENIED'
          : [400, 404, 409, 422].includes(response.status)
            ? 'INVALID_INPUT'
            : 'INTERNAL_ERROR';

      throw toSafeError(code, detail, response.status >= 500);
    }

    return (await response.json()) as T;
  }

  async listDevices(): Promise<AudioDeviceInfo[]> {
    return this.request<AudioDeviceInfo[]>('/devices');
  }

  async requestPermission(
    requestedState: PermissionState = 'granted',
  ): Promise<PermissionState> {
    const result = await this.request<{ permissionState: PermissionState }>(
      '/permissions',
      'POST',
      { requestedState },
    );
    return result.permissionState;
  }

  async getInitialContextSources(): Promise<ContextSource[]> {
    return this.request<ContextSource[]>('/context');
  }

  async updateScreenContextSharing(
    enabled: boolean,
  ): Promise<ContextSource[]> {
    return this.request<ContextSource[]>(
      '/context/screen-sharing',
      'PATCH',
      { enabled },
    );
  }

  async startSession(params: StartSessionParams): Promise<VoiceSession> {
    return this.request<VoiceSession>('/sessions', 'POST', params);
  }

  async pauseSession(sessionId: string): Promise<VoiceSession> {
    return this.request<VoiceSession>(
      `/sessions/${encodeURIComponent(sessionId)}/pause`,
      'POST',
    );
  }

  async resumeSession(sessionId: string): Promise<VoiceSession> {
    return this.request<VoiceSession>(
      `/sessions/${encodeURIComponent(sessionId)}/resume`,
      'POST',
    );
  }

  async stopSession(sessionId: string): Promise<VoiceSession> {
    return this.request<VoiceSession>(
      `/sessions/${encodeURIComponent(sessionId)}/stop`,
      'POST',
    );
  }

  subscribe(
    sessionId: string,
    listener: (event: SessionStreamEvent) => void,
  ): () => void {
    const wsBase = this.baseUrl
      .replace(/^https:/, 'wss:')
      .replace(/^http:/, 'ws:');

    const url = `${wsBase}/sessions/${encodeURIComponent(sessionId)}/events`;
    let socket: WebSocket | null = null;
    let closed = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let attempts = 0;

    const connect = () => {
      if (closed) return;

      try {
        socket = new WebSocket(url);

        socket.onopen = () => {
          attempts = 0;
        };

        socket.onmessage = (message: MessageEvent<string>) => {
          try {
            const event = JSON.parse(message.data) as SessionStreamEvent;
            listener(event);
          } catch {
            // Ignore malformed events rather than breaking the UI.
          }
        };

        socket.onerror = () => {
          listener({
            type: 'connection_state',
            connectionState: 'error',
            reconnectAttempts: attempts,
            note: 'WebSocket connection error.',
          });
        };

        socket.onclose = () => {
          if (closed) return;

          attempts += 1;
          if (attempts > 5) {
            listener({
              type: 'connection_state',
              connectionState: 'offline',
              reconnectAttempts: attempts,
              note: 'Unable to reconnect to the backend.',
            });
            return;
          }

          listener({
            type: 'connection_state',
            connectionState: 'reconnecting',
            reconnectAttempts: attempts,
            note: 'Reconnecting to the backend...',
          });

          reconnectTimer = setTimeout(connect, Math.min(1000 * attempts, 5000));
        };
      } catch {
        listener({
          type: 'connection_state',
          connectionState: 'error',
          reconnectAttempts: attempts,
          note: 'Could not create WebSocket connection.',
        });
      }
    };

    connect();

    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      socket?.close();
    };
  }

  async submitApprovalDecision(
    sessionId: string,
    approvalId: string,
    decision: 'approved' | 'rejected',
  ): Promise<ApprovalDecisionResult> {
    return this.request<ApprovalDecisionResult>(
      `/sessions/${encodeURIComponent(sessionId)}/approvals/${encodeURIComponent(approvalId)}`,
      'POST',
      { decision },
    );
  }

  async retryPendingStep(sessionId: string): Promise<void> {
    await this.request<{ status: string }>(
      `/sessions/${encodeURIComponent(sessionId)}/retry`,
      'POST',
    );
  }

  async getExecutedActionsLog(): Promise<ApprovalDecisionResult[]> {
    return this.request<ApprovalDecisionResult[]>('/actions');
  }
}

export function createVoicebotAdapter(): VoicebotServiceAdapter {
  const useMock = import.meta.env.VITE_USE_MOCK_ADAPTER !== 'false';

  if (useMock) {
    return new MockVoicebotAdapter();
  }

  const baseUrl =
    import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000';

  return new FutureBackendAdapter(baseUrl);
}
