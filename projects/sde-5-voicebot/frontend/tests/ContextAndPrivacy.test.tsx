import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ContextPanel } from '../src/features/context/ContextPanel';
import { PrivacyPanel } from '../src/features/privacy/PrivacyPanel';
import { INITIAL_CONTEXT_SOURCES } from '../src/mocks/fixtures';

describe('ContextPanel and PrivacyPanel', () => {
  it('keeps screen-context sharing OFF by default and requires explicit opt-in', async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();

    render(
      <ContextPanel
        sources={INITIAL_CONTEXT_SOURCES}
        screenContextOptIn={false}
        onToggleScreenContext={onToggle}
      />,
    );

    const toggle = screen.getByTestId('toggle-screen-context') as HTMLInputElement;
    expect(toggle.checked).toBe(false);
    expect(screen.getByTestId('screen-context-badge')).toHaveTextContent(
      'Screen Context: OFF',
    );
    expect(screen.queryByTestId('context-source-ctx-screen-capture')).not.toBeInTheDocument();

    await user.click(toggle);
    expect(onToggle).toHaveBeenCalledWith(true);
  });

  it('renders privacy toggles and triggers data clear action', async () => {
    const user = userEvent.setup();
    const onUpdate = vi.fn();
    const onClear = vi.fn();

    render(
      <PrivacyPanel
        settings={{
          screenContextOptIn: false,
          retainTranscriptHistory: true,
          redactPiiInLogs: true,
          telemetryEnabled: false,
        }}
        onToggleScreenContext={vi.fn()}
        onUpdateSetting={onUpdate}
        onClearData={onClear}
      />,
    );

    expect(
      (screen.getByTestId('privacy-toggle-screen') as HTMLInputElement).checked,
    ).toBe(false);

    await user.click(screen.getByTestId('privacy-toggle-telemetry'));
    expect(onUpdate).toHaveBeenCalledWith('telemetryEnabled', true);

    await user.click(screen.getByTestId('btn-privacy-clear-data'));
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});
