import { describe, expect, it } from 'vitest';
import type { TranscriptEvent } from '../src/types';
import { TranscriptAccumulator } from '../src/utils/transcriptAccumulator';

function makeTranscriptEvent(
  eventId: string,
  chunkId: string,
  seq: number,
  text: string,
  isFinal: boolean,
  confidence = 0.92,
): TranscriptEvent {
  return {
    event_id: eventId,
    event_type: 'transcript',
    timestamp_ms: (seq + 1) * 800,
    segment: {
      segment_id: `seg-${eventId}`,
      chunk_id: chunkId,
      sequence_number: seq,
      start_ms: seq * 800,
      end_ms: (seq + 1) * 800,
      text,
      confidence,
      is_final: isFinal,
      language: 'en-IN',
    },
  };
}

describe('TranscriptAccumulator', () => {
  it('ignores duplicate replayed event_id and counts suppressed duplicates', () => {
    const acc = new TranscriptAccumulator();
    const evt = makeTranscriptEvent('evt-1', 'chunk-1', 0, 'Hello', true);

    expect(acc.addEvent(evt)).toBe(true);
    expect(acc.addEvent(evt)).toBe(false);
    expect(acc.getSegments()).toHaveLength(1);
    expect(acc.getDuplicateEventsIgnored()).toBe(1);
  });

  it('replaces interim segment with final segment for the same chunk_id', () => {
    const acc = new TranscriptAccumulator();
    const interim = makeTranscriptEvent(
      'evt-2a',
      'chunk-2',
      1,
      'Today we are...',
      false,
      0.7,
    );
    const finalEvt = makeTranscriptEvent(
      'evt-2b',
      'chunk-2',
      1,
      'Today we are learning AI',
      true,
      0.95,
    );

    expect(acc.addEvent(interim)).toBe(true);
    expect(acc.getSegments()[0].is_final).toBe(false);

    expect(acc.addEvent(finalEvt)).toBe(true);
    expect(acc.getSegments()).toHaveLength(1);
    expect(acc.getSegments()[0].is_final).toBe(true);
    expect(acc.getSegments()[0].text).toBe('Today we are learning AI');
  });

  it('never downgrades a final segment back to interim', () => {
    const acc = new TranscriptAccumulator();
    const finalEvt = makeTranscriptEvent(
      'evt-2b',
      'chunk-2',
      1,
      'Final text',
      true,
      0.95,
    );
    const lateInterim = makeTranscriptEvent(
      'evt-2a',
      'chunk-2',
      1,
      'Stale interim',
      false,
      0.65,
    );

    expect(acc.addEvent(finalEvt)).toBe(true);
    expect(acc.addEvent(lateInterim)).toBe(false);
    expect(acc.getSegments()[0].text).toBe('Final text');
    expect(acc.getSegments()[0].is_final).toBe(true);
  });

  it('orders segments deterministically by sequence_number and start_ms', () => {
    const acc = new TranscriptAccumulator();
    acc.addEvent(makeTranscriptEvent('evt-3', 'chunk-3', 2, 'third', true));
    acc.addEvent(makeTranscriptEvent('evt-1', 'chunk-1', 0, 'first', true));
    acc.addEvent(makeTranscriptEvent('evt-2', 'chunk-2', 1, 'second', true));

    expect(acc.getTranscript()).toBe('first second third');
  });

  it('records error events separately without adding transcript segments', () => {
    const acc = new TranscriptAccumulator();
    const errEvt: TranscriptEvent = {
      event_id: 'err-1',
      event_type: 'error',
      timestamp_ms: 1000,
      error_code: 'TIMEOUT',
      message: 'Speech recognition timed out',
      retryable: true,
    };

    expect(acc.addEvent(errEvt)).toBe(false);
    expect(acc.getSegments()).toHaveLength(0);
    expect(acc.getErrors()).toHaveLength(1);
  });
});
