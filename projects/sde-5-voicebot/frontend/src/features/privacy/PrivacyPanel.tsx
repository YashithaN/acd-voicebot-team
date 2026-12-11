import type { PrivacySettings } from '../../types';

interface PrivacyPanelProps {
  settings: PrivacySettings;
  onToggleScreenContext: (optIn: boolean) => void;
  onUpdateSetting: <K extends keyof Omit<PrivacySettings, 'screenContextOptIn'>>(
    key: K,
    value: PrivacySettings[K],
  ) => void;
  onClearData: () => void;
}

export function PrivacyPanel({
  settings,
  onToggleScreenContext,
  onUpdateSetting,
  onClearData,
}: PrivacyPanelProps) {
  return (
    <section
      id="privacy-panel"
      className="card"
      aria-labelledby="privacy-panel-title"
    >
      <div className="card-header">
        <h2 id="privacy-panel-title" className="card-title">
          Privacy &amp; Safety Controls
        </h2>
      </div>

      <div>
        <div className="toggle-row">
          <div>
            <label htmlFor="privacy-screen-context" className="item-title">
              Screen Context Opt-In
            </label>
            <p className="item-body">
              Disabled by default. Requires explicit user opt-in to share screen metadata.
            </p>
          </div>
          <input
            id="privacy-screen-context"
            type="checkbox"
            checked={settings.screenContextOptIn}
            onChange={(e) => onToggleScreenContext(e.target.checked)}
            data-testid="privacy-toggle-screen"
          />
        </div>

        <div className="toggle-row">
          <div>
            <label htmlFor="privacy-retain-history" className="item-title">
              Retain Local Transcript on Reset
            </label>
            <p className="item-body">
              Keep in-memory transcript segments visible after resetting a session.
            </p>
          </div>
          <input
            id="privacy-retain-history"
            type="checkbox"
            checked={settings.retainTranscriptHistory}
            onChange={(e) =>
              onUpdateSetting('retainTranscriptHistory', e.target.checked)
            }
            data-testid="privacy-toggle-retain"
          />
        </div>

        <div className="toggle-row">
          <div>
            <label htmlFor="privacy-redact-logs" className="item-title">
              Redact Sensitive Fields in Diagnostics
            </label>
            <p className="item-body">
              Automatically scrub tokens, credentials, and screen payloads from logs.
            </p>
          </div>
          <input
            id="privacy-redact-logs"
            type="checkbox"
            checked={settings.redactPiiInLogs}
            onChange={(e) => onUpdateSetting('redactPiiInLogs', e.target.checked)}
            data-testid="privacy-toggle-redact"
          />
        </div>

        <div className="toggle-row">
          <div>
            <label htmlFor="privacy-telemetry" className="item-title">
              Optional Usage Telemetry
            </label>
            <p className="item-body">
              Disabled by default in mock/demo mode.
            </p>
          </div>
          <input
            id="privacy-telemetry"
            type="checkbox"
            checked={settings.telemetryEnabled}
            onChange={(e) => onUpdateSetting('telemetryEnabled', e.target.checked)}
            data-testid="privacy-toggle-telemetry"
          />
        </div>
      </div>

      <div style={{ marginTop: '0.85rem' }}>
        <button
          type="button"
          className="btn btn-sm"
          onClick={onClearData}
          data-testid="btn-privacy-clear-data"
        >
          Clear Local Transcript Data
        </button>
      </div>
    </section>
  );
}
