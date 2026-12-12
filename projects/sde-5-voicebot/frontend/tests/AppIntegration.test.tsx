import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { App } from '../src/app/App';

describe('App Integration Workflows (Mock Mode)', () => {
  it('completes normal workflow: permission -> start -> interim to final -> approval -> stop', async () => {
    const user = userEvent.setup();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('mock-mode-banner')).toBeInTheDocument();
    });

    // Screen context is strictly OFF by default.
    expect(screen.getByTestId('screen-context-badge')).toHaveTextContent('Screen Context: OFF');

    // Trying to start before granting permission surfaces sanitized guidance error.
    await user.click(screen.getByTestId('btn-start-session'));
    expect(screen.getByTestId('error-banner')).toHaveTextContent('PERMISSION_DENIED');

    // Grant permission and start session.
    await user.click(screen.getByRole('button', { name: 'Grant Mic Permission' }));
    await user.click(screen.getByTestId('btn-start-session'));

    await waitFor(
      () => {
        expect(screen.getByTestId('transcript-item-chunk-002')).toHaveTextContent(
          'Today we are learning about artificial intelligence',
        );
      },
      { timeout: 2500 },
    );
    expect(screen.getByTestId('segment-status-chunk-002')).toHaveTextContent('Final');

    // Approval dialog opens automatically after mock stream completes.
    await waitFor(
      () => {
        expect(screen.getByTestId('approval-dialog')).toBeInTheDocument();
      },
      { timeout: 2500 },
    );

    // Approve action and verify audit log records execution.
    await user.click(screen.getByTestId('btn-approve-approval'));
    await waitFor(() => {
      expect(screen.queryByTestId('approval-dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('approval-audit-list')).toHaveTextContent('Executed');

    // Pause, resume, and stop session.
    await user.click(screen.getByTestId('btn-pause-session'));
    expect(screen.getByTestId('audio-state-badge')).toHaveTextContent('PAUSED');

    await user.click(screen.getByTestId('btn-resume-session'));
    expect(screen.getByTestId('audio-state-badge')).toHaveTextContent('Recording Active');

    await user.click(screen.getByTestId('btn-stop-session'));
    expect(screen.getByTestId('audio-state-badge')).toHaveTextContent('STOPPED');
  });

  it('rejects approval safely without executing the action', async () => {
    const user = userEvent.setup();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('btn-start-session')).toBeEnabled();
    });

    await user.click(screen.getByRole('button', { name: 'Grant Mic Permission' }));
    await user.click(screen.getByTestId('btn-start-session'));

    await waitFor(
      () => {
        expect(screen.getByTestId('approval-dialog')).toBeInTheDocument();
      },
      { timeout: 2500 },
    );

    await user.click(screen.getByTestId('btn-reject-approval'));
    await waitFor(() => {
      expect(screen.queryByTestId('approval-dialog')).not.toBeInTheDocument();
    });

    expect(screen.getByTestId('approval-audit-list')).toHaveTextContent(
      'Not Executed (Rejected)',
    );
    expect(screen.getByTestId('workflow-status-step-complete')).toHaveTextContent(
      'Rejected',
    );
  });

  it('handles timeout recovery, reconnection replay deduplication, and offline state', async () => {
    const user = userEvent.setup();
    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('btn-start-session')).toBeEnabled();
    });

    await user.click(screen.getByRole('button', { name: 'Grant Mic Permission' }));
    await user.click(screen.getByTestId('btn-start-session'));

    await waitFor(
      () => {
        expect(screen.getByTestId('transcript-item-chunk-001')).toBeInTheDocument();
      },
      { timeout: 1500 },
    );

    // Replay duplicate events and confirm deduplication counter increments without duplicating rows.
    await user.click(screen.getByTestId('sim-duplicate-replay'));
    expect(screen.getByTestId('dedup-counter-badge')).toHaveTextContent(
      '2 replay duplicates ignored',
    );
    expect(screen.getAllByTestId('transcript-item-chunk-001')).toHaveLength(1);

    // Simulate timeout error and recover via retry button.
    await user.click(screen.getByTestId('sim-timeout-error'));
    expect(screen.getByTestId('error-banner')).toHaveTextContent('TIMEOUT');
    expect(screen.getByTestId('workflow-status-step-transcribe')).toHaveTextContent(
      'Timed Out',
    );

    await user.click(screen.getByTestId('btn-banner-retry'));
    await waitFor(() => {
      expect(screen.queryByTestId('error-banner')).not.toBeInTheDocument();
    });
    expect(screen.getByTestId('workflow-status-step-transcribe')).toHaveTextContent(
      'Completed',
    );

    // Simulate offline banner.
    await user.click(screen.getByTestId('sim-toggle-offline'));
    expect(screen.getByTestId('offline-banner')).toBeInTheDocument();
    expect(screen.getByTestId('header-connection-badge')).toHaveTextContent('offline');
  });
});
