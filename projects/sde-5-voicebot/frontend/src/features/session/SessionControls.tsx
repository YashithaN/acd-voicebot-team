import { Badge, type BadgeTone } from '../../components/Badge';
import type {
  AudioDeviceInfo,
  AudioState,
  ConnectionState,
  DemoScenario,
  PermissionState,
} from '../../types';

interface SessionControlsProps {
  audioState: AudioState;
  permissionState: PermissionState;
  connectionState: ConnectionState;
  reconnectAttempts: number;
  vadActive: boolean;
  devices: AudioDeviceInfo[];
  selectedDevice: string;
  isActionPending: boolean;
  isOffline: boolean;
  scenario: DemoScenario;
  onSelectDevice: (deviceName: string) => void;
  onSelectScenario: (scenario: DemoScenario) => void;
  onRequestPermission: (state?: PermissionState) => void;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onReset: () => void;
}

function getPermissionTone(state: PermissionState): BadgeTone {
  if (state === 'granted') return 'success';
  if (state === 'denied') return 'danger';
  return 'warning';
}

function getPermissionLabel(state: PermissionState): string {
  if (state === 'granted') return 'Granted';
  if (state === 'denied') return 'Denied';
  return 'Unknown (Not Requested)';
}

function getAudioStateTone(state: AudioState): BadgeTone {
  if (state === 'running') return 'success';
  if (state === 'paused') return 'warning';
  if (state === 'stopped') return 'neutral';
  return 'brand';
}

function getConnectionTone(state: ConnectionState): BadgeTone {
  if (state === 'connected') return 'success';
  if (state === 'reconnecting' || state === 'connecting') return 'warning';
  if (state === 'offline' || state === 'error') return 'danger';
  return 'neutral';
}

export function SessionControls({
  audioState,
  permissionState,
  connectionState,
  reconnectAttempts,
  vadActive,
  devices,
  selectedDevice,
  isActionPending,
  isOffline,
  scenario,
  onSelectDevice,
  onSelectScenario,
  onRequestPermission,
  onStart,
  onPause,
  onResume,
  onStop,
  onReset,
}: SessionControlsProps) {
  const browser = devices.some(device => !device.isMock);
  const canStart = (!browser || permissionState === 'granted') && audioState === 'idle' && !isActionPending;
  const canPause = audioState === 'running' && !isActionPending;
  const canResume = audioState === 'paused' && !isActionPending && !isOffline;
  const canStop =
    (audioState === 'running' || audioState === 'paused') && !isActionPending;

  return (
    <section
      id="session-controls"
      className="card"
      aria-labelledby="session-controls-title"
    >
      <div className="card-header">
        <h2 id="session-controls-title" className="card-title">
          Session &amp; Audio Controls
        </h2>
        <Badge
          tone={getAudioStateTone(audioState)}
          pulse={audioState === 'running'}
          testId="audio-state-badge"
        >
          {audioState === 'running'
            ? 'Recording Active'
            : `State: ${audioState.toUpperCase()}`}
        </Badge>
      </div>

      <div className="meta-grid">
        <div className="meta-item">
          <span className="meta-label">Microphone Permission</span>
          <span className="meta-value" data-testid="permission-status-value">
            <Badge tone={getPermissionTone(permissionState)} testId="permission-badge">
              {getPermissionLabel(permissionState)}
            </Badge>
          </span>
        </div>

        <div className="meta-item">
          <span className="meta-label">Stream Connection</span>
          <span className="meta-value" data-testid="connection-status-value">
            <Badge tone={getConnectionTone(connectionState)} testId="connection-badge">
              {connectionState}
              {reconnectAttempts > 0 ? ` (${reconnectAttempts} retries)` : ''}
            </Badge>
          </span>
        </div>

        <div className="meta-item">
          <span className="meta-label">Voice Activity (VAD)</span>
          <span className="meta-value" data-testid="vad-status-value">
            {browser ? (import.meta.env.VITE_ENABLE_HYBRID === 'true' ? 'Automatic' : 'Disabled') : vadActive ? 'Speech Detected' : 'Idle / Silence'}
          </span>
        </div>

        <div className="meta-item">
          <span className="meta-label">Capture Format</span>
          <span className="meta-value">16kHz Mono PCM</span>
        </div>
      </div>

      <div className="form-field">
        <label htmlFor="audio-device-select" className="form-label">
          Audio Input Device
        </label>
        <select
          id="audio-device-select"
          className="select-input"
          value={selectedDevice}
          disabled={audioState === 'running' || audioState === 'paused'}
          onChange={(e) => onSelectDevice(e.target.value)}
        >
          {devices.map((device) => (
            <option key={device.id} value={device.name}>
              {device.name}
            </option>
          ))}
        </select>
      </div>

      {!browser && <div className="form-field">
        <label htmlFor="demo-scenario-select" className="form-label">
          Mock Session Scenario
        </label>
        <select
          id="demo-scenario-select"
          className="select-input"
          value={scenario}
          disabled={audioState === 'running' || audioState === 'paused'}
          onChange={(e) => onSelectScenario(e.target.value as DemoScenario)}
        >
          <option value="normal">Normal Workflow (Transcript + Approval)</option>
          <option value="interim_to_final">Interim to Final Transcript Revisions</option>
          <option value="reconnection_replay">Reconnect &amp; Replay Deduplication</option>
          <option value="timeout_recovery">Timeout &amp; Retry Recovery</option>
          <option value="high_risk_approval">High-Risk Action Approval Gate</option>
        </select>
      </div>}

      <div className="form-field">
        <span className="form-label">{browser ? 'Browser permission' : 'Permission Simulation'}</span>
        <div className="btn-group" role="group" aria-label="Microphone permission controls">
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => onRequestPermission('granted')}
            disabled={isActionPending || audioState === 'running' || (browser && audioState === 'paused')}
          >
            Grant Mic Permission
          </button>
          {!browser && <><button
            type="button"
            className="btn btn-sm"
            onClick={() => onRequestPermission('denied')}
            disabled={isActionPending || audioState === 'running'}
          >
            Simulate Denied
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => onRequestPermission('unknown')}
            disabled={isActionPending || audioState === 'running'}
          >
            Reset Unknown
          </button></>}
        </div>
      </div>

      {permissionState === 'unknown' ? (
        <p className="card-description" role="note" data-testid="permission-guidance">
          Microphone permission is currently unknown. Grant permission before starting capture.
        </p>
      ) : null}

      {permissionState === 'denied' ? (
        <p className="card-description" role="note" data-testid="permission-guidance">
          Microphone access is denied. Grant permission above to start a voice session.
        </p>
      ) : null}

      <div className="btn-group" role="group" aria-label="Session lifecycle controls">
        <button
          type="button"
          className="btn btn-primary"
          onClick={onStart}
          disabled={!canStart}
          data-testid="btn-start-session"
        >
          Start Session
        </button>

        <button
          type="button"
          className="btn"
          onClick={onPause}
          disabled={!canPause}
          data-testid="btn-pause-session"
        >
          Pause
        </button>

        <button
          type="button"
          className="btn"
          onClick={onResume}
          disabled={!canResume}
          data-testid="btn-resume-session"
        >
          Resume
        </button>

        <button
          type="button"
          className="btn btn-danger"
          onClick={onStop}
          disabled={!canStop}
          data-testid="btn-stop-session"
        >
          Stop
        </button>

        {audioState === 'stopped' ? (
          <button
            type="button"
            className="btn"
            onClick={onReset}
            data-testid="btn-reset-session"
          >
            New Session
          </button>
        ) : null}
      </div>
    </section>
  );
}
