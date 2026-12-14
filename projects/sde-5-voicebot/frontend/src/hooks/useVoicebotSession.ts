import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createVoicebotAdapter } from '../adapters/VoicebotAdapter';
import { INITIAL_WORKFLOW_STEPS } from '../mocks/fixtures';
import { VoicebotService } from '../services/voicebotService';
import type {
  ApprovalDecisionResult,
  AssistantReply,
  AudioDeviceInfo,
  AudioState,
  ConnectionState,
  ContextSource,
  DemoScenario,
  PendingApproval,
  PermissionState,
  PrivacySettings,
  SafeError,
  SessionStreamEvent,
  VoiceSession,
  WorkflowStep,
} from '../types';
import { sanitizeUnknownError, toSafeError } from '../utils/formatters';
import {
  TranscriptAccumulator,
  type AccumulatorSnapshot,
} from '../utils/transcriptAccumulator';

export interface LiveAnnouncement {
  id: number;
  message: string;
  priority: 'polite' | 'assertive';
}

const DEFAULT_PRIVACY_SETTINGS: PrivacySettings = {
  screenContextOptIn: false,
  retainTranscriptHistory: true,
  redactPiiInLogs: true,
  telemetryEnabled: false,
};

export function useVoicebotSession(customService?: VoicebotService) {
  const service = useMemo(
    () => customService ?? new VoicebotService(createVoicebotAdapter()),
    [customService],
  );

  const accumulatorRef = useRef<TranscriptAccumulator>(new TranscriptAccumulator());
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const announcementCounterRef = useRef(0);

  const [reply, setReply] = useState<AssistantReply | null>(null);
  const [isInitializing, setIsInitializing] = useState(true);
  const [isActionPending, setIsActionPending] = useState(false);
  const [devices, setDevices] = useState<AudioDeviceInfo[]>([]);
  const [selectedDevice, setSelectedDevice] = useState<string>('Mock Microphone');
  const [permissionState, setPermissionState] = useState<PermissionState>('unknown');
  const [session, setSession] = useState<VoiceSession | null>(null);
  const [audioState, setAudioState] = useState<AudioState>('idle');
  const [connectionState, setConnectionState] =
    useState<ConnectionState>('disconnected');
  const [reconnectAttempts, setReconnectAttempts] = useState(0);
  const [vadActive, setVadActive] = useState(false);
  const [isOffline, setIsOffline] = useState<boolean>(
    typeof navigator !== 'undefined' ? !navigator.onLine : false,
  );
  const [isSimulatedOffline, setIsSimulatedOffline] = useState(false);
  const [error, setError] = useState<SafeError | null>(null);
  const [scenario, setScenario] = useState<DemoScenario>('normal');

  const [transcriptState, setTranscriptState] = useState<AccumulatorSnapshot>(() =>
    accumulatorRef.current.snapshot(),
  );
  const [contextSources, setContextSources] = useState<ContextSource[]>([]);
  const [workflowSteps, setWorkflowSteps] = useState<WorkflowStep[]>(
    INITIAL_WORKFLOW_STEPS,
  );
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(
    null,
  );
  const [isApprovalDialogOpen, setIsApprovalDialogOpen] = useState(false);
  const [approvalHistory, setApprovalHistory] = useState<ApprovalDecisionResult[]>([]);
  const [privacySettings, setPrivacySettings] = useState<PrivacySettings>(
    DEFAULT_PRIVACY_SETTINGS,
  );
  const [announcement, setAnnouncement] = useState<LiveAnnouncement>({
    id: 0,
    message: '',
    priority: 'polite',
  });

  const announce = useCallback(
    (message: string, priority: 'polite' | 'assertive' = 'polite') => {
      announcementCounterRef.current += 1;
      setAnnouncement({
        id: announcementCounterRef.current,
        message,
        priority,
      });
    },
    [],
  );

  const effectiveOffline = isOffline || isSimulatedOffline;

  useEffect(() => {
    let active = true;

    async function bootstrap() {
      setIsInitializing(true);
      try {
        const [loadedDevices, loadedSources] = await Promise.all([
          service.listDevices(),
          service.getContextSources(),
        ]);
        if (!active) return;
        setDevices(loadedDevices);
        if (loadedDevices.length > 0) {
          setSelectedDevice(loadedDevices[0].name);
        }
        setContextSources(loadedSources);
      } catch (err) {
        if (!active) return;
        setError(sanitizeUnknownError(err));
      } finally {
        if (active) {
          setIsInitializing(false);
        }
      }
    }

    void bootstrap();

    return () => {
      active = false;
      unsubscribeRef.current?.();
      service.dispose();
    };
  }, [service]);

  useEffect(() => {
    const handleOnline = () => {
      setIsOffline(false);
      announce('Network connection restored.', 'polite');
    };
    const handleOffline = () => {
      setIsOffline(true);
      setConnectionState('offline');
      setError(toSafeError('OFFLINE', undefined, true));
      announce('You are offline. Live session streaming is paused.', 'assertive');
    };

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);
    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, [announce]);

  const handleStreamEvent = useCallback(
    (streamEvent: SessionStreamEvent) => {
      if (streamEvent.type === 'assistant_reply') {
        setReply(streamEvent);
        return;
      }
      if (streamEvent.type === 'transcript_event') {
        const accepted = accumulatorRef.current.addEvent(streamEvent.event);
        const snap = accumulatorRef.current.snapshot();
        setTranscriptState(snap);

        if (streamEvent.event.event_type === 'error') {
          setError({
            code: streamEvent.event.error_code,
            message: streamEvent.event.message,
            retryable: streamEvent.event.retryable,
          });
          announce(`Error: ${streamEvent.event.message}`, 'assertive');
        } else if (accepted && streamEvent.event.segment.is_final) {
          announce(
            `Final transcript: ${streamEvent.event.segment.text}`,
            'polite',
          );
        }
        return;
      }

      if (streamEvent.type === 'connection_state') {
        if (!service.isMockMode && streamEvent.connectionState === 'error') {
          setError(toSafeError('CAPTURE_LOST'));
        }
        setConnectionState(streamEvent.connectionState);
        setReconnectAttempts(streamEvent.reconnectAttempts);
        if (streamEvent.note) {
          announce(streamEvent.note, 'polite');
        }
        return;
      }

      if (streamEvent.type === 'vad_state') {
        setVadActive(streamEvent.vadActive);
        return;
      }

      if (streamEvent.type === 'workflow_update') {
        setWorkflowSteps(streamEvent.steps);
        return;
      }

      if (streamEvent.type === 'approval_requested') {
        setPendingApproval(streamEvent.approval);
        setIsApprovalDialogOpen(true);
        announce(
          `Action approval required: ${streamEvent.approval.actionName}`,
          'assertive',
        );
        return;
      }

      if (streamEvent.type === 'session_state') {
        setAudioState(streamEvent.audioState);
      }
    },
    [announce, service],
  );

  const requestPermission = useCallback(
    async (requested?: PermissionState) => {
      setError(null);
      setIsActionPending(true);
      try {
        const nextState = await service.requestPermission(requested);
        setPermissionState(nextState);
        announce(`Microphone permission set to ${nextState}.`, 'polite');
      } catch (err) {
        setError(sanitizeUnknownError(err));
      } finally {
        setIsActionPending(false);
      }
    },
    [announce, service],
  );

  const startSession = useCallback(async () => {
    if (effectiveOffline) {
      const offlineErr = toSafeError('OFFLINE', undefined, true);
      setError(offlineErr);
      setConnectionState('offline');
      announce(offlineErr.message, 'assertive');
      return;
    }

    setError(null);
    setIsActionPending(true);
    setConnectionState('connecting');

    try {
      unsubscribeRef.current?.();
      accumulatorRef.current.clear();
      setTranscriptState(accumulatorRef.current.snapshot());
      setPendingApproval(null);
      setIsApprovalDialogOpen(false);
      setWorkflowSteps(INITIAL_WORKFLOW_STEPS);

      const started = await service.startSession({
        deviceName: selectedDevice,
        permissionState,
        scenario,
        privacySettings,
      });

      setSession(started);
      setAudioState(started.audioState);
      setConnectionState(started.connectionState);
      setVadActive(started.vadActive);
      setReconnectAttempts(started.reconnectAttempts);

      unsubscribeRef.current = service.subscribe(
        started.sessionId,
        handleStreamEvent,
      );
      announce('Voice session started.', 'polite');
    } catch (err) {
      const safe = sanitizeUnknownError(err);
      setError(safe);
      if (safe.code === 'PERMISSION_DENIED') setPermissionState('denied');
      setConnectionState('error');
      announce(safe.message, 'assertive');
    } finally {
      setIsActionPending(false);
    }
  }, [
    announce,
    effectiveOffline,
    handleStreamEvent,
    permissionState,
    privacySettings,
    scenario,
    selectedDevice,
    service,
  ]);

  const pauseSession = useCallback(async () => {
    if (!session) return;
    setError(null);
    setIsActionPending(true);
    try {
      const updated = await service.pauseSession(session.sessionId);
      setSession(updated);
      setAudioState(updated.audioState);
      setVadActive(updated.vadActive);
      announce('Voice capture paused.', 'polite');
    } catch (err) {
      setError(sanitizeUnknownError(err));
    } finally {
      setIsActionPending(false);
    }
  }, [announce, service, session]);

  const resumeSession = useCallback(async () => {
    if (!session) return;
    if (effectiveOffline) {
      setError(toSafeError('OFFLINE', undefined, true));
      return;
    }
    setError(null);
    setIsActionPending(true);
    try {
      const updated = await service.resumeSession(session.sessionId);
      setSession(updated);
      setAudioState(updated.audioState);
      setVadActive(updated.vadActive);
      announce('Voice capture resumed.', 'polite');
    } catch (err) {
      setError(sanitizeUnknownError(err));
    } finally {
      setIsActionPending(false);
    }
  }, [announce, effectiveOffline, service, session]);

  const stopSession = useCallback(async () => {
    if (!session) return;
    setError(null);
    setIsActionPending(true);
    try {
      const updated = await service.stopSession(session.sessionId);
      setSession(updated);
      setAudioState(updated.audioState);
      setConnectionState(updated.connectionState);
      setVadActive(false);
      unsubscribeRef.current?.();
      unsubscribeRef.current = null;
      announce('Voice session stopped.', 'polite');
    } catch (err) {
      setError(sanitizeUnknownError(err));
    } finally {
      setIsActionPending(false);
    }
  }, [announce, service, session]);

  const resetSession = useCallback(() => {
    unsubscribeRef.current?.();
    unsubscribeRef.current = null;
    setSession(null);
    setReply(null);
    setAudioState('idle');
    setConnectionState(effectiveOffline ? 'offline' : 'disconnected');
    setVadActive(false);
    setReconnectAttempts(0);
    setError(null);
    setPendingApproval(null);
    setIsApprovalDialogOpen(false);
    setWorkflowSteps(INITIAL_WORKFLOW_STEPS);
    if (!privacySettings.retainTranscriptHistory) {
      accumulatorRef.current.clear();
      setTranscriptState(accumulatorRef.current.snapshot());
    }
    announce('Session reset to idle.', 'polite');
  }, [announce, effectiveOffline, privacySettings.retainTranscriptHistory]);

  const toggleScreenContext = useCallback(
    async (optIn: boolean) => {
      setError(null);
      try {
        const updatedSources = await service.setScreenContextSharing(optIn);
        setContextSources(updatedSources);
        setPrivacySettings((prev) => ({
          ...prev,
          screenContextOptIn: optIn,
        }));
        announce(
          optIn
            ? 'Screen context sharing enabled by explicit consent.'
            : 'Screen context sharing disabled.',
          'polite',
        );
      } catch (err) {
        setError(sanitizeUnknownError(err));
      }
    },
    [announce, service],
  );

  const updatePrivacySetting = useCallback(
    <K extends keyof Omit<PrivacySettings, 'screenContextOptIn'>>(
      key: K,
      value: PrivacySettings[K],
    ) => {
      setPrivacySettings((prev) => ({ ...prev, [key]: value }));
    },
    [],
  );

  const clearTranscriptHistory = useCallback(() => {
    accumulatorRef.current.clear();
    setTranscriptState(accumulatorRef.current.snapshot());
    announce('Transcript history cleared.', 'polite');
  }, [announce]);

  const submitApproval = useCallback(
    async (decision: 'approved' | 'rejected') => {
      if (!session || !pendingApproval) return;
      setIsActionPending(true);
      setError(null);
      try {
        const result = await service.submitApprovalDecision(
          session.sessionId,
          pendingApproval.approvalId,
          decision,
        );
        setPendingApproval((prev) =>
          prev ? { ...prev, status: result.status === 'timed_out' ? 'timed_out' : decision } : null,
        );
        setIsApprovalDialogOpen(false);
        setApprovalHistory((prev) => [result, ...prev]);
        setReply({ id: 'decision-' + result.approvalId, text: result.message });
        announce(result.message, 'polite');
      } catch (err) {
        setError(sanitizeUnknownError(err));
      } finally {
        setIsActionPending(false);
      }
    },
    [announce, pendingApproval, service, session],
  );

  const dismissApprovalDialog = useCallback(() => {
    // Closing or pressing Escape NEVER silently approves an action.
    setIsApprovalDialogOpen(false);
    announce('Approval dialog closed without executing action.', 'polite');
  }, [announce]);

  const reopenApprovalDialog = useCallback(() => {
    if (pendingApproval && pendingApproval.status === 'pending') {
      setIsApprovalDialogOpen(true);
    }
  }, [pendingApproval]);

  const retryPendingStep = useCallback(async () => {
    if (!session) return;
    if (effectiveOffline) {
      setError(toSafeError('OFFLINE', undefined, true));
      return;
    }
    setIsActionPending(true);
    setError(null);
    try {
      await service.retryPendingStep(session.sessionId);
      announce('Retry succeeded and session recovered.', 'polite');
    } catch (err) {
      setError(sanitizeUnknownError(err));
    } finally {
      setIsActionPending(false);
    }
  }, [announce, effectiveOffline, service, session]);

  const toggleSimulatedOffline = useCallback(() => {
    setIsSimulatedOffline((prev) => {
      const next = !prev;
      if (next) {
        setConnectionState('offline');
        setError(toSafeError('OFFLINE', undefined, true));
        announce('Simulated offline mode enabled.', 'assertive');
      } else {
        setError(null);
        setConnectionState(session ? 'connected' : 'disconnected');
        announce('Simulated offline mode cleared.', 'polite');
      }
      return next;
    });
  }, [announce, session]);

  const runSimulation = useCallback(
    async (
      kind:
        | 'interim_revision'
        | 'duplicate_replay'
        | 'timeout_error'
        | 'approval_request'
        | 'connection_drop',
    ) => {
      if (!session) return;
      setError(null);
      try {
        await service.triggerSimulation(session.sessionId, kind);
      } catch (err) {
        setError(sanitizeUnknownError(err));
      }
    },
    [service, session],
  );

  const dismissError = useCallback(() => {
    setError(null);
  }, []);

  return {
    reply,
    isMockMode: service.isMockMode,
    adapterLabel: service.adapterLabel,
    isInitializing,
    isActionPending,
    devices,
    selectedDevice,
    setSelectedDevice,
    permissionState,
    requestPermission,
    session,
    audioState,
    connectionState: effectiveOffline ? ('offline' as const) : connectionState,
    reconnectAttempts,
    vadActive,
    isOffline: effectiveOffline,
    isSimulatedOffline,
    toggleSimulatedOffline,
    error,
    dismissError,
    scenario,
    setScenario,
    transcriptState,
    contextSources,
    workflowSteps,
    pendingApproval,
    isApprovalDialogOpen,
    approvalHistory,
    privacySettings,
    announcement,
    startSession,
    pauseSession,
    resumeSession,
    stopSession,
    resetSession,
    toggleScreenContext,
    updatePrivacySetting,
    clearTranscriptHistory,
    submitApproval,
    dismissApprovalDialog,
    reopenApprovalDialog,
    retryPendingStep,
    runSimulation,
  };
}
