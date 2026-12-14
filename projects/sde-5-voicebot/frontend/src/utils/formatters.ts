import type { NormalizedErrorCode, SafeError } from '../types';

export function formatTimestampMs(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) {
    return '00:00.0';
  }
  const totalSeconds = Math.floor(ms / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  const tenths = Math.floor((ms % 1000) / 100);
  const mm = String(minutes).padStart(2, '0');
  const ss = String(seconds).padStart(2, '0');
  return `${mm}:${ss}.${tenths}`;
}

export function formatTimeRangeMs(startMs: number, endMs: number): string {
  return `${formatTimestampMs(startMs)} - ${formatTimestampMs(endMs)}`;
}

export interface ConfidencePresentation {
  percentText: string;
  tier: 'high' | 'medium' | 'low';
  label: string;
}

export function formatConfidence(confidence: number): ConfidencePresentation {
  const clamped = Number.isFinite(confidence)
    ? Math.min(1, Math.max(0, confidence))
    : 0;
  const pct = Math.round(clamped * 100);
  if (clamped >= 0.85) {
    return { percentText: `${pct}%`, tier: 'high', label: 'High confidence' };
  }
  if (clamped >= 0.65) {
    return { percentText: `${pct}%`, tier: 'medium', label: 'Medium confidence' };
  }
  return { percentText: `${pct}%`, tier: 'low', label: 'Low confidence' };
}

const SAFE_ERROR_MESSAGES: Record<NormalizedErrorCode, string> = {
  MICROPHONE_UNAVAILABLE: 'Check your microphone and use a supported browser on localhost or HTTPS.',
  CAPTURE_LOST: 'Microphone stream disconnected. Check the device and server, then start a new session.',
  TIMEOUT: 'The request timed out while processing audio. You can safely retry.',
  INVALID_INPUT: 'The provided audio input could not be processed.',
  PROVIDER_ERROR: 'The transcription service encountered a temporary issue. Please retry.',
  INTERNAL_ERROR: 'An unexpected error occurred. Please try again.',
  CONNECTION_LOST: 'Connection to the session stream was interrupted. Attempting to reconnect.',
  PERMISSION_DENIED: 'Microphone access is denied. Update microphone permission to start capture.',
  OFFLINE: 'You appear to be offline. Live streaming will resume once connectivity returns.',
  UNSUPPORTED_BACKEND:
    'Live backend API endpoints are not configured in this workspace. Switch to Mock Mode to run locally.',
};

export function toSafeError(
  code: NormalizedErrorCode,
  overrideMessage?: string,
  retryable = false,
): SafeError {
  return {
    code,
    message: overrideMessage ?? SAFE_ERROR_MESSAGES[code],
    retryable,
  };
}

/**
 * Normalizes unknown thrown values into safe user-facing errors without ever
 * surfacing raw stack traces, internal module paths, or sensitive strings.
 */
export function sanitizeUnknownError(error: unknown): SafeError {
  if (
    typeof error === 'object' &&
    error !== null &&
    'code' in error &&
    'message' in error &&
    'retryable' in error
  ) {
    const candidate = error as Partial<SafeError>;
    if (
      typeof candidate.code === 'string' &&
      candidate.code in SAFE_ERROR_MESSAGES &&
      typeof candidate.retryable === 'boolean'
    ) {
      const code = candidate.code as NormalizedErrorCode;
      return {
        code,
        message: SAFE_ERROR_MESSAGES[code],
        retryable: candidate.retryable,
      };
    }
  }

  return toSafeError('INTERNAL_ERROR', undefined, false);
}
