import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { TranscriptTimeline } from '../src/features/transcript/TranscriptTimeline';
import type { TranscriptErrorEvent, TranscriptSegment } from '../src/types';

describe('TranscriptTimeline', () => {
  it('renders empty state initially and listening state when running without segments', () => {
    const { rerender } = render(
      <TranscriptTimeline
        segments={[]}
        errors={[]}
        duplicateEventsIgnored={0}
        fullTranscript=""
        audioState="idle"
        isActionPending={false}
        onClearHistory={vi.fn()}
      />,
    );
    expect(screen.getByTestId('transcript-empty-state')).toBeInTheDocument();

    rerender(
      <TranscriptTimeline
        segments={[]}
        errors={[]}
        duplicateEventsIgnored={0}
        fullTranscript=""
        audioState="running"
        isActionPending={false}
        onClearHistory={vi.fn()}
      />,
    );
    expect(screen.getByTestId('transcript-listening-state')).toBeInTheDocument();
  });

  it('displays interim vs final status, confidence percentages, and timestamps', () => {
    const segments: TranscriptSegment[] = [
      {
        segment_id: 'seg-1',
        chunk_id: 'chunk-001',
        sequence_number: 0,
        start_ms: 0,
        end_ms: 800,
        text: 'Hello, welcome to Academia AI',
        confidence: 0.95,
        is_final: true,
        language: 'en-IN',
      },
      {
        segment_id: 'seg-2',
        chunk_id: 'chunk-002',
        sequence_number: 1,
        start_ms: 800,
        end_ms: 1600,
        text: 'Today we are learning...',
        confidence: 0.72,
        is_final: false,
        language: 'en-IN',
      },
    ];

    render(
      <TranscriptTimeline
        segments={segments}
        errors={[]}
        duplicateEventsIgnored={2}
        fullTranscript="Hello, welcome to Academia AI Today we are learning..."
        audioState="running"
        isActionPending={false}
        onClearHistory={vi.fn()}
      />,
    );

    expect(screen.getByTestId('segment-status-chunk-001')).toHaveTextContent('Final');
    expect(screen.getByTestId('segment-confidence-chunk-001')).toHaveTextContent('95% (high)');
    expect(screen.getByTestId('segment-status-chunk-002')).toHaveTextContent('Interim');
    expect(screen.getByTestId('segment-confidence-chunk-002')).toHaveTextContent('72% (medium)');
    expect(screen.getByTestId('dedup-counter-badge')).toHaveTextContent('2 replay duplicates ignored');
    expect(screen.getByText('00:00.0 - 00:00.8')).toBeInTheDocument();
  });

  it('renders retryable error events and triggers retry handler', async () => {
    const user = userEvent.setup();
    const onRetryError = vi.fn();
    const errors: TranscriptErrorEvent[] = [
      {
        event_id: 'err-timeout',
        event_type: 'error',
        timestamp_ms: 2000,
        error_code: 'TIMEOUT',
        message: 'Speech recognition timed out',
        retryable: true,
      },
    ];

    render(
      <TranscriptTimeline
        segments={[]}
        errors={errors}
        duplicateEventsIgnored={0}
        fullTranscript=""
        audioState="running"
        isActionPending={false}
        onClearHistory={vi.fn()}
        onRetryError={onRetryError}
      />,
    );

    expect(screen.getByTestId('transcript-error-list')).toHaveTextContent('TIMEOUT');
    await user.click(screen.getByTestId('btn-retry-transcript-error'));
    expect(onRetryError).toHaveBeenCalledTimes(1);
  });
});
