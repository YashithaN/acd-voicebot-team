import type { AudioState } from '../../types';

interface SimulationToolbarProps {
  isMockMode: boolean;
  audioState: AudioState;
  isSimulatedOffline: boolean;
  onToggleOffline: () => void;
  onRunSimulation: (
    kind:
      | 'interim_revision'
      | 'duplicate_replay'
      | 'timeout_error'
      | 'approval_request'
      | 'connection_drop',
  ) => void;
}

export function SimulationToolbar({
  isMockMode,
  audioState,
  isSimulatedOffline,
  onToggleOffline,
  onRunSimulation,
}: SimulationToolbarProps) {
  if (!isMockMode) {
    return null;
  }

  const hasActiveSession = audioState === 'running' || audioState === 'paused';

  return (
    <section
      className="sim-toolbar"
      aria-label="Mock simulation controls"
      data-testid="simulation-toolbar"
    >
      <div>
        <strong style={{ fontSize: '0.875rem' }}>Mock Simulation Controls</strong>
        <span className="item-body" style={{ marginLeft: '0.5rem' }}>
          Test edge cases deterministically without a live backend.
        </span>
      </div>

      <div className="btn-group">
        <button
          type="button"
          className="btn btn-sm"
          disabled={!hasActiveSession}
          onClick={() => onRunSimulation('interim_revision')}
          data-testid="sim-interim-revision"
        >
          Simulate Interim → Final
        </button>
        <button
          type="button"
          className="btn btn-sm"
          disabled={!hasActiveSession}
          onClick={() => onRunSimulation('duplicate_replay')}
          data-testid="sim-duplicate-replay"
        >
          Replay Duplicate Event
        </button>
        <button
          type="button"
          className="btn btn-sm"
          disabled={!hasActiveSession}
          onClick={() => onRunSimulation('connection_drop')}
          data-testid="sim-connection-drop"
        >
          Simulate Reconnect + Replay
        </button>
        <button
          type="button"
          className="btn btn-sm"
          disabled={!hasActiveSession}
          onClick={() => onRunSimulation('timeout_error')}
          data-testid="sim-timeout-error"
        >
          Simulate Timeout
        </button>
        <button
          type="button"
          className="btn btn-sm"
          disabled={!hasActiveSession}
          onClick={() => onRunSimulation('approval_request')}
          data-testid="sim-approval-request"
        >
          Trigger Approval Dialog
        </button>
        <button
          type="button"
          className="btn btn-sm"
          onClick={onToggleOffline}
          aria-pressed={isSimulatedOffline}
          data-testid="sim-toggle-offline"
        >
          {isSimulatedOffline ? 'Go Online' : 'Simulate Offline'}
        </button>
      </div>
    </section>
  );
}
