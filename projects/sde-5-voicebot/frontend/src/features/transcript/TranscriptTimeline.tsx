import { Badge } from '../../components/Badge';
import { EmptyState } from '../../components/EmptyState';
import { LoadingState } from '../../components/LoadingState';
import type { AudioState, TranscriptErrorEvent, TranscriptSegment } from '../../types';
import { formatConfidence, formatTimeRangeMs } from '../../utils/formatters';

interface TranscriptTimelineProps {
  hybrid?: boolean;
  segments: TranscriptSegment[];
  errors: TranscriptErrorEvent[];
  duplicateEventsIgnored: number;
  fullTranscript: string;
  audioState: AudioState;
  isActionPending: boolean;
  onClearHistory: () => void;
  onRetryError?: () => void;
}

export function TranscriptTimeline({
  hybrid = false,
  segments,
  errors,
  duplicateEventsIgnored,
  fullTranscript,
  audioState,
  isActionPending,
  onClearHistory,
  onRetryError,
}: TranscriptTimelineProps) {
  const isWaitingForFirstSegment =
    audioState === 'running' && segments.length === 0 && errors.length === 0;

  return (
    <section
      id="transcript-timeline"
      className="card"
      aria-labelledby="transcript-timeline-title"
    >
      <div className="card-header">
        <div>
          <h2 id="transcript-timeline-title" className="card-title">
            Live Transcript Timeline
          </h2>
        </div>

        <div className="banner-actions">
          {duplicateEventsIgnored > 0 ? (
            <Badge tone="brand" testId="dedup-counter-badge">
              {duplicateEventsIgnored} replay{' '}
              {duplicateEventsIgnored === 1 ? 'duplicate' : 'duplicates'} ignored
            </Badge>
          ) : null}

          {segments.length > 0 ? (
            <button
              type="button"
              className="btn btn-sm"
              onClick={onClearHistory}
              data-testid="btn-clear-transcript"
            >
              Clear Transcript
            </button>
          ) : null}
        </div>
      </div>

      {isActionPending && segments.length === 0 ? (
        <LoadingState
          title="Starting speech recognition…"
          description="Connecting to transcript stream and preparing audio frames."
          testId="transcript-loading-state"
        />
      ) : null}

      {!isActionPending && isWaitingForFirstSegment ? (
        <LoadingState
          title="Listening for speech…"
          description="Audio capture is active. Transcript segments will appear here as chunks finalize."
          testId="transcript-listening-state"
        />
      ) : null}

      {!isActionPending &&
      !isWaitingForFirstSegment &&
      segments.length === 0 &&
      errors.length === 0 ? (
        <EmptyState
          title="No transcript segments yet"
          description={hybrid ? 'Start a session and speak a complete phrase.'
            : 'Grant microphone permission and start a session to stream deterministic mock transcripts.'}
          testId="transcript-empty-state"
        />
      ) : null}

      {segments.length > 0 ? (
        <ol
          className="transcript-list"
          aria-label="Transcript segments"
          data-testid="transcript-segment-list"
        >
          {segments.map((segment) => {
            const confidence = formatConfidence(segment.confidence);
            const confidenceTone =
              confidence.tier === 'high'
                ? 'success'
                : confidence.tier === 'medium'
                  ? 'warning'
                  : 'danger';

            return (
              <li
                key={segment.chunk_id}
                className={`transcript-item ${
                  segment.is_final ? '' : 'transcript-item-interim'
                }`}
                data-testid={`transcript-item-${segment.chunk_id}`}
              >
                <div className="transcript-item-header">
                  <div className="transcript-meta">
                    <span>#{segment.sequence_number + 1}</span>
                    <span>{formatTimeRangeMs(segment.start_ms, segment.end_ms)}</span>
                    <span>{segment.language}</span>
                  </div>

                  <div className="banner-actions">
                    <Badge
                      tone={segment.is_final ? 'success' : 'warning'}
                      testId={`segment-status-${segment.chunk_id}`}
                    >
                      {segment.is_final ? 'Final' : 'Interim'}
                    </Badge>
                    <Badge
                      tone={confidenceTone}
                      testId={`segment-confidence-${segment.chunk_id}`}
                    >
                      {confidence.percentText} ({confidence.tier})
                    </Badge>
                  </div>
                </div>

                <p className="transcript-text">{segment.text}</p>
              </li>
            );
          })}
        </ol>
      ) : null}

      {errors.length > 0 ? (
        <div
          style={{ marginTop: '0.85rem' }}
          aria-label="Transcription stream errors"
          data-testid="transcript-error-list"
        >
          {errors.map((err) => (
            <div key={err.event_id} className="banner banner-error" role="alert">
              <div>
                <strong>{err.error_code}</strong> — {err.message}
              </div>
              {err.retryable && onRetryError ? (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={onRetryError}
                  data-testid="btn-retry-transcript-error"
                >
                  Retry Step
                </button>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}

      {fullTranscript ? (
        <div className="transcript-summary-box" data-testid="accumulated-transcript">
          <strong>Accumulated Transcript:</strong> {fullTranscript}
        </div>
      ) : null}
    </section>
  );
}
