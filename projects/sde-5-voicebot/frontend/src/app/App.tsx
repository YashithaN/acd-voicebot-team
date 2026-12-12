import { Badge } from '../components/Badge';
import { Banner } from '../components/Banner';
import { LoadingState } from '../components/LoadingState';
import { ContextPanel } from '../features/context/ContextPanel';
import { SimulationToolbar } from '../features/demo/SimulationToolbar';
import { PrivacyPanel } from '../features/privacy/PrivacyPanel';
import { SessionControls } from '../features/session/SessionControls';
import { TranscriptTimeline } from '../features/transcript/TranscriptTimeline';
import { ApprovalDialog } from '../features/workflow/ApprovalDialog';
import { WorkflowPanel } from '../features/workflow/WorkflowPanel';
import { useVoicebotSession } from '../hooks/useVoicebotSession';
import type { VoicebotService } from '../services/voicebotService';

interface AppProps {
  service?: VoicebotService;
}

export function App({ service }: AppProps) {
  const vm = useVoicebotSession(service);

  return (
    <div className="app-shell">
      <a href="#main-workspace" className="skip-link">
        Skip to main workspace
      </a>

      {/* Accessible screen-reader announcements */}
      <div className="sr-only" aria-live="polite" aria-atomic="true" data-testid="live-region-polite">
        {vm.announcement.priority === 'polite' ? vm.announcement.message : ''}
      </div>
      <div className="sr-only" aria-live="assertive" aria-atomic="true" data-testid="live-region-assertive">
        {vm.announcement.priority === 'assertive' ? vm.announcement.message : ''}
      </div>

      <header className="app-header">
        <div className="header-inner">
          <div className="brand-group">
            <div className="brand-mark" aria-hidden="true">
              AI
            </div>
            <div>
              <h1 className="brand-title">Academia AI Voice Bot</h1>
              <p className="brand-subtitle">SDE-5 Assistant Dashboard (W6)</p>
            </div>
          </div>

          <nav className="top-nav" aria-label="Workspace sections">
            <a className="nav-link" href="#session-controls">
              Session
            </a>
            <a className="nav-link" href="#transcript-timeline">
              Transcript
            </a>
            <a className="nav-link" href="#context-panel">
              Context
            </a>
            <a className="nav-link" href="#workflow-panel">
              Workflow
            </a>
            <a className="nav-link" href="#privacy-panel">
              Privacy
            </a>
          </nav>

          <div className="header-status-strip">
            <Badge
              tone={vm.isMockMode ? 'brand' : 'neutral'}
              testId="header-mode-badge"
            >
              {vm.isMockMode ? 'Mock Mode' : 'Live Boundary'}
            </Badge>
            <Badge
              tone={
                vm.connectionState === 'connected'
                  ? 'success'
                  : vm.connectionState === 'offline' || vm.connectionState === 'error'
                    ? 'danger'
                    : vm.connectionState === 'reconnecting' || vm.connectionState === 'connecting'
                      ? 'warning'
                      : 'neutral'
              }
              testId="header-connection-badge"
            >
              {vm.connectionState}
            </Badge>
          </div>
        </div>
      </header>

      <main id="main-workspace" className="app-main" tabIndex={-1}>
        <div className="banners-stack">
          {vm.isMockMode ? (
            <Banner
              tone="info"
              title="Mock Mode Active"
              description="Running deterministic local fixtures and simulated audio lifecycle without a real microphone, API key, or live backend."
              testId="mock-mode-banner"
            />
          ) : null}

          {vm.isOffline ? (
            <Banner
              tone="warning"
              title="Offline Mode"
              description="Network connectivity is unavailable. Live capture and retries are paused until online."
              role="alert"
              testId="offline-banner"
            />
          ) : null}

          {vm.error ? (
            <Banner
              tone="error"
              title={`Error (${vm.error.code})`}
              description={vm.error.message}
              role="alert"
              testId="error-banner"
              actions={
                <>
                  {vm.error.retryable && vm.session ? (
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={vm.retryPendingStep}
                      disabled={vm.isActionPending || vm.isOffline}
                      data-testid="btn-banner-retry"
                    >
                      Retry
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={vm.dismissError}
                    data-testid="btn-banner-dismiss"
                  >
                    Dismiss
                  </button>
                </>
              }
            />
          ) : null}
        </div>

        <SimulationToolbar
          isMockMode={vm.isMockMode}
          audioState={vm.audioState}
          isSimulatedOffline={vm.isSimulatedOffline}
          onToggleOffline={vm.toggleSimulatedOffline}
          onRunSimulation={vm.runSimulation}
        />

        {vm.isInitializing ? (
          <LoadingState
            title="Initializing Academia AI Workspace…"
            description="Loading mock audio devices and academic context sources."
            testId="app-loading-state"
          />
        ) : (
          <div className="dashboard-grid">
            <div className="dashboard-column">
              <SessionControls
                audioState={vm.audioState}
                permissionState={vm.permissionState}
                connectionState={vm.connectionState}
                reconnectAttempts={vm.reconnectAttempts}
                vadActive={vm.vadActive}
                devices={vm.devices}
                selectedDevice={vm.selectedDevice}
                isActionPending={vm.isActionPending}
                isOffline={vm.isOffline}
                scenario={vm.scenario}
                onSelectDevice={vm.setSelectedDevice}
                onSelectScenario={vm.setScenario}
                onRequestPermission={vm.requestPermission}
                onStart={vm.startSession}
                onPause={vm.pauseSession}
                onResume={vm.resumeSession}
                onStop={vm.stopSession}
                onReset={vm.resetSession}
              />

              <PrivacyPanel
                settings={vm.privacySettings}
                onToggleScreenContext={vm.toggleScreenContext}
                onUpdateSetting={vm.updatePrivacySetting}
                onClearData={vm.clearTranscriptHistory}
              />
            </div>

            <div className="dashboard-column">
              <TranscriptTimeline
                segments={vm.transcriptState.segments}
                errors={vm.transcriptState.errors}
                duplicateEventsIgnored={vm.transcriptState.duplicateEventsIgnored}
                fullTranscript={vm.transcriptState.fullTranscript}
                audioState={vm.audioState}
                isActionPending={vm.isActionPending}
                onClearHistory={vm.clearTranscriptHistory}
                onRetryError={vm.retryPendingStep}
              />
            </div>

            <aside className="dashboard-column dashboard-column-right" aria-label="Context and workflow panels">
              <WorkflowPanel
                steps={vm.workflowSteps}
                pendingApproval={vm.pendingApproval}
                approvalHistory={vm.approvalHistory}
                onOpenApprovalDialog={vm.reopenApprovalDialog}
                onRetryStep={vm.retryPendingStep}
              />

              <ContextPanel
                sources={vm.contextSources}
                screenContextOptIn={vm.privacySettings.screenContextOptIn}
                onToggleScreenContext={vm.toggleScreenContext}
              />
            </aside>
          </div>
        )}
      </main>

      <footer className="app-footer">
        Academia AI Voice Bot &bull; SDE-5 W6 Frontend &bull; Adapter: {vm.adapterLabel}
      </footer>

      <ApprovalDialog
        approval={vm.pendingApproval}
        isOpen={vm.isApprovalDialogOpen}
        isSubmitting={vm.isActionPending}
        onApprove={() => void vm.submitApproval('approved')}
        onReject={() => void vm.submitApproval('rejected')}
        onDismiss={vm.dismissApprovalDialog}
      />
    </div>
  );
}
