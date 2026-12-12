import type {
  ApprovalDecisionResult,
  AudioDeviceInfo,
  AudioState,
  ContextSource,
  PendingApproval,
  PermissionState,
  SessionStreamEvent,
  StartSessionParams,
  TranscriptEvent,
  VoiceSession,
  VoicebotServiceAdapter,
  WorkflowStep,
} from '../types';
import { toSafeError } from '../utils/formatters';
import {
  INITIAL_CONTEXT_SOURCES,
  INITIAL_WORKFLOW_STEPS,
  MOCK_DEVICES,
  MOCK_TRANSCRIPT_STREAM_EVENTS,
  SCREEN_CONTEXT_SOURCE,
  createMockApprovalRequest,
} from './fixtures';

interface InternalSessionState {
  session: VoiceSession;
  steps: WorkflowStep[];
  pendingApproval: PendingApproval | null;
  timers: number[];
  emittedEvents: TranscriptEvent[];
  nextStepCursor: number;
  screenContextEnabled: boolean;
}

/**
 * Deterministic mock adapter implementing the full W1-W4 frontend contract
 * without requiring a physical microphone, API keys, or a live backend.
 */
export class MockVoicebotAdapter implements VoicebotServiceAdapter {
  readonly isMockAdapter = true;
  readonly adapterLabel = 'Deterministic Mock Adapter (Local Simulation)';

  private permissionState: PermissionState = 'unknown';
  private screenContextEnabled = false;
  private sessions = new Map<string, InternalSessionState>();
  private listeners = new Map<string, Set<(event: SessionStreamEvent) => void>>();
  private executedActions: ApprovalDecisionResult[] = [];
  private sessionCounter = 0;

  async listDevices(): Promise<AudioDeviceInfo[]> {
    return [...MOCK_DEVICES];
  }

  async requestPermission(requestedState?: PermissionState): Promise<PermissionState> {
    if (requestedState) {
      this.permissionState = requestedState;
      return this.permissionState;
    }
    this.permissionState = 'granted';
    return this.permissionState;
  }

  async getInitialContextSources(): Promise<ContextSource[]> {
    const base = INITIAL_CONTEXT_SOURCES.map((source) => ({ ...source }));
    if (this.screenContextEnabled) {
      return [...base, { ...SCREEN_CONTEXT_SOURCE, active: true }];
    }
    return base;
  }

  async updateScreenContextSharing(enabled: boolean): Promise<ContextSource[]> {
    this.screenContextEnabled = enabled;
    return this.getInitialContextSources();
  }

  async startSession(params: StartSessionParams): Promise<VoiceSession> {
    if (params.permissionState === 'denied') {
      throw toSafeError('PERMISSION_DENIED', undefined, false);
    }
    if (params.permissionState !== 'granted') {
      throw toSafeError(
        'PERMISSION_DENIED',
        'Microphone permission is unknown. Grant microphone permission before starting a session.',
        false,
      );
    }

    const deviceExists = MOCK_DEVICES.some((d) => d.name === params.deviceName);
    if (!deviceExists) {
      throw toSafeError('INVALID_INPUT', 'Selected audio device is unavailable.', false);
    }

    this.permissionState = params.permissionState;
    // Enforce explicit opt-in invariant from PrivacySettings.
    this.screenContextEnabled = Boolean(params.privacySettings.screenContextOptIn);

    this.sessionCounter += 1;
    const sessionId = `mock-session-${String(this.sessionCounter).padStart(3, '0')}`;
    const now = Date.now();

    const session: VoiceSession = {
      sessionId,
      audioState: 'running',
      permissionState: params.permissionState,
      selectedDevice: params.deviceName,
      connectionState: 'connected',
      isMockMode: true,
      startedAtMs: now,
      pausedAtMs: null,
      stoppedAtMs: null,
      reconnectAttempts: 0,
      bufferDroppedChunks: 0,
      vadActive: true,
    };

    const steps = INITIAL_WORKFLOW_STEPS.map((step, index) => ({
      ...step,
      status: index === 0 ? ('completed' as const) : index === 1 ? ('in_progress' as const) : ('pending' as const),
      updatedAtMs: now,
    }));

    const internal: InternalSessionState = {
      session,
      steps,
      pendingApproval: null,
      timers: [],
      emittedEvents: [],
      nextStepCursor: 0,
      screenContextEnabled: this.screenContextEnabled,
    };

    this.sessions.set(sessionId, internal);
    this.scheduleMockStream(sessionId, params.scenario ?? 'normal');

    return { ...session };
  }

  async pauseSession(sessionId: string): Promise<VoiceSession> {
    const state = this.requireSession(sessionId);
    if (state.session.audioState !== 'running') {
      throw toSafeError(
        'INVALID_INPUT',
        `Cannot pause session from ${state.session.audioState} state.`,
        false,
      );
    }
    this.clearTimers(state);
    state.session = {
      ...state.session,
      audioState: 'paused',
      pausedAtMs: Date.now(),
      vadActive: false,
    };
    this.emit(sessionId, { type: 'vad_state', vadActive: false });
    this.emit(sessionId, { type: 'session_state', audioState: 'paused' });
    return { ...state.session };
  }

  async resumeSession(sessionId: string): Promise<VoiceSession> {
    const state = this.requireSession(sessionId);
    if (state.session.audioState !== 'paused') {
      throw toSafeError(
        'INVALID_INPUT',
        `Cannot resume session from ${state.session.audioState} state.`,
        false,
      );
    }
    state.session = {
      ...state.session,
      audioState: 'running',
      pausedAtMs: null,
      vadActive: true,
    };
    this.emit(sessionId, { type: 'session_state', audioState: 'running' });
    this.emit(sessionId, { type: 'vad_state', vadActive: true });
    this.scheduleRemainingEvents(sessionId);
    return { ...state.session };
  }

  async stopSession(sessionId: string): Promise<VoiceSession> {
    const state = this.requireSession(sessionId);
    if (
      state.session.audioState !== 'running' &&
      state.session.audioState !== 'paused'
    ) {
      throw toSafeError(
        'INVALID_INPUT',
        `Cannot stop session from ${state.session.audioState} state.`,
        false,
      );
    }
    this.clearTimers(state);
    state.session = {
      ...state.session,
      audioState: 'stopped',
      stoppedAtMs: Date.now(),
      connectionState: 'disconnected',
      vadActive: false,
    };
    this.emit(sessionId, { type: 'vad_state', vadActive: false });
    this.emit(sessionId, {
      type: 'connection_state',
      connectionState: 'disconnected',
      reconnectAttempts: state.session.reconnectAttempts,
    });
    this.emit(sessionId, { type: 'session_state', audioState: 'stopped' });
    return { ...state.session };
  }

  subscribe(
    sessionId: string,
    listener: (event: SessionStreamEvent) => void,
  ): () => void {
    const set = this.listeners.get(sessionId) ?? new Set();
    set.add(listener);
    this.listeners.set(sessionId, set);

    // Emit initial workflow snapshot immediately to new subscribers.
    const state = this.sessions.get(sessionId);
    if (state) {
      listener({ type: 'workflow_update', steps: state.steps.map((s) => ({ ...s })) });
      listener({
        type: 'connection_state',
        connectionState: state.session.connectionState,
        reconnectAttempts: state.session.reconnectAttempts,
      });
    }

    return () => {
      const current = this.listeners.get(sessionId);
      current?.delete(listener);
      if (current && current.size === 0) {
        this.listeners.delete(sessionId);
      }
    };
  }

  async submitApprovalDecision(
    sessionId: string,
    approvalId: string,
    decision: 'approved' | 'rejected',
  ): Promise<ApprovalDecisionResult> {
    const state = this.requireSession(sessionId);
    const pending = state.pendingApproval;
    if (!pending || pending.approvalId !== approvalId) {
      throw toSafeError('INVALID_INPUT', 'No matching pending approval was found.', false);
    }
    if (pending.status !== 'pending') {
      throw toSafeError('INVALID_INPUT', 'This approval request has already been resolved.', false);
    }

    const resolvedAtMs = Date.now();
    pending.status = decision;

    // SAFETY INVARIANT: Rejection MUST NEVER execute the proposed action.
    const executed = decision === 'approved';
    const result: ApprovalDecisionResult = {
      approvalId,
      actionName: pending.actionName,
      decision,
      executed,
      resolvedAtMs,
      message: executed
        ? `Approved and executed "${pending.actionName}".`
        : `Rejected "${pending.actionName}". No action was executed.`,
    };

    if (executed) {
      this.executedActions.push(result);
    }

    state.steps = state.steps.map((step) => {
      if (step.id === 'step-approval') {
        return {
          ...step,
          status: executed ? 'completed' : 'rejected',
          updatedAtMs: resolvedAtMs,
        };
      }
      if (step.id === 'step-complete') {
        return {
          ...step,
          status: executed ? 'completed' : 'rejected',
          description: executed
            ? `Executed "${pending.actionName}" after explicit user approval.`
            : 'Cancelled safely because user rejected the proposed action.',
          updatedAtMs: resolvedAtMs,
        };
      }
      return step;
    });

    this.emit(sessionId, {
      type: 'workflow_update',
      steps: state.steps.map((s) => ({ ...s })),
    });

    return result;
  }

  async retryPendingStep(sessionId: string): Promise<void> {
    const state = this.requireSession(sessionId);
    const now = Date.now();

    state.session = {
      ...state.session,
      connectionState: 'connected',
    };

    state.steps = state.steps.map((step) => {
      if (step.status === 'timed_out' || step.status === 'failed') {
        return {
          ...step,
          status: 'completed',
          updatedAtMs: now,
        };
      }
      return step;
    });

    this.emit(sessionId, {
      type: 'connection_state',
      connectionState: 'connected',
      reconnectAttempts: state.session.reconnectAttempts,
      note: 'Recovered after retry.',
    });

    const recoveryEvent: TranscriptEvent = {
      event_id: `evt-recovery-${now}`,
      event_type: 'transcript',
      timestamp_ms: 3600,
      segment: {
        segment_id: `seg-recovery-${now}`,
        chunk_id: 'chunk-recovery-005',
        sequence_number: 10,
        start_ms: 3200,
        end_ms: 3600,
        text: 'Thank you for using our voice assistant',
        confidence: 0.96,
        is_final: true,
        language: 'en-IN',
      },
    };
    state.emittedEvents.push(recoveryEvent);
    this.emit(sessionId, { type: 'transcript_event', event: recoveryEvent });
    this.emit(sessionId, {
      type: 'workflow_update',
      steps: state.steps.map((s) => ({ ...s })),
    });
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
    const state = this.requireSession(sessionId);
    const now = Date.now();

    if (kind === 'interim_revision') {
      const chunkId = `chunk-sim-${now}`;
      const interim: TranscriptEvent = {
        event_id: `evt-sim-interim-${now}`,
        event_type: 'transcript',
        timestamp_ms: 4000,
        segment: {
          segment_id: `seg-sim-interim-${now}`,
          chunk_id: chunkId,
          sequence_number: 20,
          start_ms: 3600,
          end_ms: 4200,
          text: 'Preparing study plan for...',
          confidence: 0.68,
          is_final: false,
          language: 'en-IN',
        },
      };
      this.emit(sessionId, { type: 'transcript_event', event: interim });

      const timer = window.setTimeout(() => {
        const current = this.sessions.get(sessionId);
        if (!current || current.session.audioState === 'stopped') {
          return;
        }
        const finalEvent: TranscriptEvent = {
          event_id: `evt-sim-final-${now}`,
          event_type: 'transcript',
          timestamp_ms: 4250,
          segment: {
            segment_id: `seg-sim-final-${now}`,
            chunk_id: chunkId,
            sequence_number: 20,
            start_ms: 3600,
            end_ms: 4200,
            text: 'Preparing study plan for machine learning midterm',
            confidence: 0.93,
            is_final: true,
            language: 'en-IN',
          },
        };
        this.emit(sessionId, { type: 'transcript_event', event: finalEvent });
      }, 250);
      state.timers.push(timer);
      return;
    }

    if (kind === 'duplicate_replay') {
      const eventToReplay =
        state.emittedEvents[0] ?? MOCK_TRANSCRIPT_STREAM_EVENTS[0];
      // Replay exact same event twice to prove idempotent deduplication.
      this.emit(sessionId, { type: 'transcript_event', event: eventToReplay });
      this.emit(sessionId, { type: 'transcript_event', event: eventToReplay });
      return;
    }

    if (kind === 'timeout_error') {
      state.steps = state.steps.map((step) =>
        step.id === 'step-transcribe'
          ? { ...step, status: 'timed_out', updatedAtMs: now }
          : step,
      );
      this.emit(sessionId, {
        type: 'workflow_update',
        steps: state.steps.map((s) => ({ ...s })),
      });
      this.emit(sessionId, {
        type: 'transcript_event',
        event: {
          event_id: `evt-timeout-${now}`,
          event_type: 'error',
          timestamp_ms: now,
          error_code: 'TIMEOUT',
          message: 'Speech recognition timed out',
          retryable: true,
        },
      });
      return;
    }

    if (kind === 'connection_drop') {
      state.session = {
        ...state.session,
        connectionState: 'reconnecting',
        reconnectAttempts: state.session.reconnectAttempts + 1,
      };
      this.emit(sessionId, {
        type: 'connection_state',
        connectionState: 'reconnecting',
        reconnectAttempts: state.session.reconnectAttempts,
        note: 'Reconnecting stream...',
      });

      const timer = window.setTimeout(() => {
        const current = this.sessions.get(sessionId);
        if (!current || current.session.audioState === 'stopped') {
          return;
        }
        current.session = {
          ...current.session,
          connectionState: 'connected',
        };
        this.emit(sessionId, {
          type: 'connection_state',
          connectionState: 'connected',
          reconnectAttempts: current.session.reconnectAttempts,
          note: 'Reconnected. Replayed buffered events safely.',
        });
        const replay =
          current.emittedEvents[0] ?? MOCK_TRANSCRIPT_STREAM_EVENTS[0];
        this.emit(sessionId, { type: 'transcript_event', event: replay });
      }, 300);
      state.timers.push(timer);
      return;
    }

    if (kind === 'approval_request') {
      const approval = createMockApprovalRequest(false);
      state.pendingApproval = approval;
      state.steps = state.steps.map((step) => {
        if (step.id === 'step-intent') {
          return { ...step, status: 'completed', updatedAtMs: now };
        }
        if (step.id === 'step-approval') {
          return { ...step, status: 'awaiting_approval', updatedAtMs: now };
        }
        return step;
      });
      this.emit(sessionId, {
        type: 'workflow_update',
        steps: state.steps.map((s) => ({ ...s })),
      });
      this.emit(sessionId, { type: 'approval_requested', approval });
    }
  }

  async getExecutedActionsLog(): Promise<ApprovalDecisionResult[]> {
    return [...this.executedActions];
  }

  private scheduleMockStream(sessionId: string, scenario: StartSessionParams['scenario']): void {
    const state = this.sessions.get(sessionId);
    if (!state) {
      return;
    }

    const scheduleStep = (delayMs: number, fn: () => void) => {
      const id = window.setTimeout(() => {
        const current = this.sessions.get(sessionId);
        if (!current || current.session.audioState !== 'running') {
          return;
        }
        fn();
      }, delayMs);
      state.timers.push(id);
    };

    // Emit first deterministic transcript quickly for responsive UX & tests.
    scheduleStep(60, () => {
      this.emitFixtureAt(sessionId, 0);
    });
    scheduleStep(160, () => {
      this.emitFixtureAt(sessionId, 1); // interim
    });
    scheduleStep(320, () => {
      this.emitFixtureAt(sessionId, 2); // final replacement
    });
    scheduleStep(480, () => {
      this.emitFixtureAt(sessionId, 3);
    });
    scheduleStep(640, () => {
      this.emitFixtureAt(sessionId, 4);
      const current = this.sessions.get(sessionId);
      if (!current) return;

      const now = Date.now();
      current.steps = current.steps.map((step) => {
        if (step.id === 'step-transcribe' || step.id === 'step-intent') {
          return { ...step, status: 'completed', updatedAtMs: now };
        }
        return step;
      });
      this.emit(sessionId, {
        type: 'workflow_update',
        steps: current.steps.map((s) => ({ ...s })),
      });

      if (scenario === 'timeout_recovery') {
        void this.triggerSimulation(sessionId, 'timeout_error');
        return;
      }

      if (scenario === 'reconnection_replay') {
        void this.triggerSimulation(sessionId, 'connection_drop');
        return;
      }

      const approval = createMockApprovalRequest(scenario === 'high_risk_approval');
      current.pendingApproval = approval;
      current.steps = current.steps.map((step) =>
        step.id === 'step-approval'
          ? { ...step, status: 'awaiting_approval', updatedAtMs: now }
          : step,
      );
      this.emit(sessionId, {
        type: 'workflow_update',
        steps: current.steps.map((s) => ({ ...s })),
      });
      this.emit(sessionId, { type: 'approval_requested', approval });
    });
  }

  private scheduleRemainingEvents(sessionId: string): void {
    const state = this.sessions.get(sessionId);
    if (!state) return;

    const remainingIndices: number[] = [];
    for (
      let i = state.nextStepCursor;
      i < MOCK_TRANSCRIPT_STREAM_EVENTS.length;
      i += 1
    ) {
      remainingIndices.push(i);
    }

    remainingIndices.forEach((idx, offset) => {
      const id = window.setTimeout(() => {
        const current = this.sessions.get(sessionId);
        if (!current || current.session.audioState !== 'running') {
          return;
        }
        this.emitFixtureAt(sessionId, idx);
      }, (offset + 1) * 140);
      state.timers.push(id);
    });
  }

  private emitFixtureAt(sessionId: string, index: number): void {
    const state = this.sessions.get(sessionId);
    const event = MOCK_TRANSCRIPT_STREAM_EVENTS[index];
    if (!state || !event) {
      return;
    }
    state.nextStepCursor = Math.max(state.nextStepCursor, index + 1);
    state.emittedEvents.push(event);
    this.emit(sessionId, { type: 'transcript_event', event });
  }

  private clearTimers(state: InternalSessionState): void {
    for (const timerId of state.timers) {
      window.clearTimeout(timerId);
    }
    state.timers = [];
  }

  private emit(sessionId: string, event: SessionStreamEvent): void {
    const set = this.listeners.get(sessionId);
    if (!set) return;
    for (const listener of set) {
      listener(event);
    }
  }

  private requireSession(sessionId: string): InternalSessionState {
    const state = this.sessions.get(sessionId);
    if (!state) {
      throw toSafeError('INVALID_INPUT', 'Voice session was not found.', false);
    }
    return state;
  }
}

export function isValidAudioTransition(from: AudioState, to: AudioState): boolean {
  if (from === 'idle' && to === 'running') return true;
  if (from === 'running' && (to === 'paused' || to === 'stopped')) return true;
  if (from === 'paused' && (to === 'running' || to === 'stopped')) return true;
  return false;
}
