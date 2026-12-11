import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { SessionControls } from '../src/features/session/SessionControls';
import { MOCK_DEVICES } from '../src/mocks/fixtures';

describe('SessionControls', () => {
  const baseProps = {
    audioState: 'idle' as const,
    permissionState: 'unknown' as const,
    connectionState: 'disconnected' as const,
    reconnectAttempts: 0,
    vadActive: false,
    devices: MOCK_DEVICES,
    selectedDevice: 'Mock Microphone',
    isActionPending: false,
    isOffline: false,
    scenario: 'normal' as const,
    onSelectDevice: vi.fn(),
    onSelectScenario: vi.fn(),
    onRequestPermission: vi.fn(),
    onStart: vi.fn(),
    onPause: vi.fn(),
    onResume: vi.fn(),
    onStop: vi.fn(),
    onReset: vi.fn(),
  };

  it('displays unknown, granted, and denied permission guidance clearly', () => {
    const { rerender } = render(<SessionControls {...baseProps} />);
    expect(screen.getByTestId('permission-badge')).toHaveTextContent(
      'Unknown (Not Requested)',
    );
    expect(screen.getByTestId('permission-guidance')).toHaveTextContent(
      'Microphone permission is currently unknown',
    );

    rerender(<SessionControls {...baseProps} permissionState="denied" />);
    expect(screen.getByTestId('permission-badge')).toHaveTextContent('Denied');
    expect(screen.getByTestId('permission-guidance')).toHaveTextContent(
      'Microphone access is denied',
    );

    rerender(<SessionControls {...baseProps} permissionState="granted" />);
    expect(screen.getByTestId('permission-badge')).toHaveTextContent('Granted');
    expect(screen.queryByTestId('permission-guidance')).not.toBeInTheDocument();
  });

  it('enables and disables start, pause, resume, and stop buttons based on audioState', async () => {
    const user = userEvent.setup();
    const onPause = vi.fn();
    const onStop = vi.fn();

    const { rerender } = render(
      <SessionControls
        {...baseProps}
        permissionState="granted"
        audioState="idle"
      />,
    );

    expect(screen.getByTestId('btn-start-session')).toBeEnabled();
    expect(screen.getByTestId('btn-pause-session')).toBeDisabled();
    expect(screen.getByTestId('btn-resume-session')).toBeDisabled();
    expect(screen.getByTestId('btn-stop-session')).toBeDisabled();

    rerender(
      <SessionControls
        {...baseProps}
        permissionState="granted"
        audioState="running"
        onPause={onPause}
        onStop={onStop}
      />,
    );
    expect(screen.getByTestId('audio-state-badge')).toHaveTextContent(
      'Recording Active',
    );
    expect(screen.getByTestId('btn-start-session')).toBeDisabled();
    expect(screen.getByTestId('btn-pause-session')).toBeEnabled();
    expect(screen.getByTestId('btn-stop-session')).toBeEnabled();

    await user.click(screen.getByTestId('btn-pause-session'));
    expect(onPause).toHaveBeenCalledTimes(1);

    rerender(
      <SessionControls
        {...baseProps}
        permissionState="granted"
        audioState="paused"
      />,
    );
    expect(screen.getByTestId('btn-resume-session')).toBeEnabled();
    expect(screen.getByTestId('btn-stop-session')).toBeEnabled();
  });
});
