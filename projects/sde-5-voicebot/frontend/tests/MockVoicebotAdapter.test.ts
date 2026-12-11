import { describe, expect, it } from 'vitest';
import { MockVoicebotAdapter } from '../src/mocks/mockAdapter';
import type { PrivacySettings } from '../src/types';

const defaultPrivacy: PrivacySettings = {
  screenContextOptIn: false,
  retainTranscriptHistory: true,
  redactPiiInLogs: true,
  telemetryEnabled: false,
};

describe('MockVoicebotAdapter', () => {
  it('rejects starting a session when permission is unknown or denied', async () => {
    const adapter = new MockVoicebotAdapter();

    await expect(
      adapter.startSession({
        deviceName: 'Mock Microphone',
        permissionState: 'unknown',
        privacySettings: defaultPrivacy,
      }),
    ).rejects.toMatchObject({ code: 'PERMISSION_DENIED' });

    await expect(
      adapter.startSession({
        deviceName: 'Mock Microphone',
        permissionState: 'denied',
        privacySettings: defaultPrivacy,
      }),
    ).rejects.toMatchObject({ code: 'PERMISSION_DENIED' });
  });

  it('enforces start -> pause -> resume -> stop lifecycle transitions', async () => {
    const adapter = new MockVoicebotAdapter();
    const session = await adapter.startSession({
      deviceName: 'Mock Microphone',
      permissionState: 'granted',
      privacySettings: defaultPrivacy,
    });
    expect(session.audioState).toBe('running');

    const paused = await adapter.pauseSession(session.sessionId);
    expect(paused.audioState).toBe('paused');

    const resumed = await adapter.resumeSession(session.sessionId);
    expect(resumed.audioState).toBe('running');

    const stopped = await adapter.stopSession(session.sessionId);
    expect(stopped.audioState).toBe('stopped');

    await expect(adapter.pauseSession(session.sessionId)).rejects.toMatchObject({
      code: 'INVALID_INPUT',
    });
  });

  it('never executes proposed action when approval is rejected', async () => {
    const adapter = new MockVoicebotAdapter();
    let capturedApprovalId = '';

    const session = await adapter.startSession({
      deviceName: 'Mock Microphone',
      permissionState: 'granted',
      privacySettings: defaultPrivacy,
    });

    const unsub = adapter.subscribe(session.sessionId, (evt) => {
      if (evt.type === 'approval_requested') {
        capturedApprovalId = evt.approval.approvalId;
      }
    });

    await adapter.triggerSimulation(session.sessionId, 'approval_request');
    expect(capturedApprovalId).not.toBe('');

    const decision = await adapter.submitApprovalDecision(
      session.sessionId,
      capturedApprovalId,
      'rejected',
    );
    expect(decision.decision).toBe('rejected');
    expect(decision.executed).toBe(false);

    const executedLog = await adapter.getExecutedActionsLog();
    expect(executedLog).toHaveLength(0);

    unsub();
    await adapter.stopSession(session.sessionId);
  });

  it('keeps screen context off unless explicitly enabled', async () => {
    const adapter = new MockVoicebotAdapter();
    const initial = await adapter.getInitialContextSources();
    expect(initial.some((s) => s.type === 'screen_capture')).toBe(false);

    const enabled = await adapter.updateScreenContextSharing(true);
    expect(enabled.some((s) => s.type === 'screen_capture')).toBe(true);

    const disabled = await adapter.updateScreenContextSharing(false);
    expect(disabled.some((s) => s.type === 'screen_capture')).toBe(false);
  });
});
