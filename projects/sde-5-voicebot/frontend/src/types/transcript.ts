/**
 * Mirrors Python `speech_to_text/schemas.py` -> `TranscriptSegment`.
 * Confidence must remain within [0, 1]. Default language is `en-IN`.
 */
export interface TranscriptSegment {
  segment_id: string;
  chunk_id: string;
  sequence_number: number;
  start_ms: number;
  end_ms: number;
  text: string;
  confidence: number;
  is_final: boolean;
  language: string;
}

export type TranscriptEventType = 'transcript' | 'error';

export type NormalizedErrorCode =
  | 'MICROPHONE_UNAVAILABLE'
  | 'CAPTURE_LOST'
  | 'TIMEOUT'
  | 'INVALID_INPUT'
  | 'PROVIDER_ERROR'
  | 'INTERNAL_ERROR'
  | 'CONNECTION_LOST'
  | 'PERMISSION_DENIED'
  | 'OFFLINE'
  | 'UNSUPPORTED_BACKEND';

export interface TranscriptDataEvent {
  event_id: string;
  event_type: 'transcript';
  timestamp_ms: number;
  segment: TranscriptSegment;
}

export interface TranscriptErrorEvent {
  event_id: string;
  event_type: 'error';
  timestamp_ms: number;
  error_code: NormalizedErrorCode;
  message: string;
  retryable: boolean;
}

/**
 * Discriminated union mirroring Python `speech_to_text/schemas.py` -> `TranscriptEvent`.
 * A `transcript` event contains `segment` only; an `error` event contains
 * `error_code`, `message`, and `retryable` only.
 */
export type TranscriptEvent = TranscriptDataEvent | TranscriptErrorEvent;
