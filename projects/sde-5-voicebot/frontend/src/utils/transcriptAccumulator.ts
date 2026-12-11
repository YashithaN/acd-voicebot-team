import type {
  TranscriptErrorEvent,
  TranscriptEvent,
  TranscriptSegment,
} from '../types';

export interface AccumulatorSnapshot {
  segments: TranscriptSegment[];
  errors: TranscriptErrorEvent[];
  duplicateEventsIgnored: number;
  fullTranscript: string;
}

/**
 * TypeScript port of `speech_to_text/accumulator.py` (`TranscriptAccumulator`).
 *
 * Guarantees:
 * - Deduplicates replayed events by `event_id`.
 * - Tracks segments keyed by `chunk_id`.
 * - Never replaces a final segment (`is_final: true`) with an interim segment.
 * - Replaces an interim segment with a newer interim or final segment.
 * - Orders segments deterministically by `(sequence_number, start_ms)`.
 */
export class TranscriptAccumulator {
  private readonly segmentsByChunk = new Map<string, TranscriptSegment>();
  private readonly processedEventIds = new Set<string>();
  private readonly errorEvents: TranscriptErrorEvent[] = [];
  private ignoredDuplicates = 0;

  addEvent(event: TranscriptEvent): boolean {
    if (!event.event_id) {
      return false;
    }

    if (this.processedEventIds.has(event.event_id)) {
      this.ignoredDuplicates += 1;
      return false;
    }

    this.processedEventIds.add(event.event_id);

    if (event.event_type === 'error') {
      this.errorEvents.push(event);
      return false;
    }

    const segment = event.segment;
    if (
      segment.confidence < 0 ||
      segment.confidence > 1 ||
      segment.start_ms < 0 ||
      segment.end_ms < segment.start_ms
    ) {
      return false;
    }

    const existing = this.segmentsByChunk.get(segment.chunk_id);
    if (!existing) {
      this.segmentsByChunk.set(segment.chunk_id, segment);
      return true;
    }

    // Never downgrade a finalized segment back to interim.
    if (existing.is_final && !segment.is_final) {
      return false;
    }

    if (!existing.is_final) {
      this.segmentsByChunk.set(segment.chunk_id, segment);
      return true;
    }

    return false;
  }

  getSegments(): TranscriptSegment[] {
    return Array.from(this.segmentsByChunk.values()).sort((a, b) => {
      if (a.sequence_number !== b.sequence_number) {
        return a.sequence_number - b.sequence_number;
      }
      return a.start_ms - b.start_ms;
    });
  }

  getErrors(): TranscriptErrorEvent[] {
    return [...this.errorEvents];
  }

  getDuplicateEventsIgnored(): number {
    return this.ignoredDuplicates;
  }

  getTranscript(): string {
    return this.getSegments()
      .map((segment) => segment.text.trim())
      .filter(Boolean)
      .join(' ');
  }

  snapshot(): AccumulatorSnapshot {
    return {
      segments: this.getSegments(),
      errors: this.getErrors(),
      duplicateEventsIgnored: this.ignoredDuplicates,
      fullTranscript: this.getTranscript(),
    };
  }

  clear(): void {
    this.segmentsByChunk.clear();
    this.processedEventIds.clear();
    this.errorEvents.length = 0;
    this.ignoredDuplicates = 0;
  }
}
