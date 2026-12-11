import { describe, expect, it } from 'vitest';
import {
  formatConfidence,
  formatTimeRangeMs,
  formatTimestampMs,
  sanitizeUnknownError,
} from '../src/utils/formatters';
import { createSafeLogEntry, redactSensitiveValue } from '../src/utils/logger';

describe('formatters & logger safety', () => {
  it('formats timestamps and time ranges accurately', () => {
    expect(formatTimestampMs(0)).toBe('00:00.0');
    expect(formatTimestampMs(1650)).toBe('00:01.6');
    expect(formatTimeRangeMs(800, 1600)).toBe('00:00.8 - 00:01.6');
  });

  it('clamps and categorizes confidence scores in [0, 1]', () => {
    expect(formatConfidence(0.95)).toEqual({
      percentText: '95%',
      tier: 'high',
      label: 'High confidence',
    });
    expect(formatConfidence(0.72)).toEqual({
      percentText: '72%',
      tier: 'medium',
      label: 'Medium confidence',
    });
    expect(formatConfidence(0.4)).toEqual({
      percentText: '40%',
      tier: 'low',
      label: 'Low confidence',
    });
  });

  it('sanitizes raw exceptions without exposing internal details', () => {
    const raw = new Error('SQLite constraint failed at /internal/secret/path.py');
    const safe = sanitizeUnknownError(raw);
    expect(safe.code).toBe('INTERNAL_ERROR');
    expect(safe.message).not.toContain('SQLite');
    expect(safe.message).not.toContain('secret');
  });

  it('redacts sensitive keys and bearer tokens from logs', () => {
    const redacted = redactSensitiveValue({
      apiKey: 'sk-1234567890abcdef',
      screenContext: 'private screen text',
      note: 'Authorization Bearer abcdef123456==',
    }) as Record<string, unknown>;

    expect(redacted.apiKey).toBe('[REDACTED]');
    expect(redacted.screenContext).toBe('[REDACTED]');
    expect(String(redacted.note)).toContain('[REDACTED]');

    const entry = createSafeLogEntry('info', 'Test', 'Bearer mysecrettoken123', {
      token: 'xyz',
    });
    expect(entry.message).not.toContain('mysecrettoken123');
    expect((entry.metadata as Record<string, unknown>).token).toBe('[REDACTED]');
  });
});
