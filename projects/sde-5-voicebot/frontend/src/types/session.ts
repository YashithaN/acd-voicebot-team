import type { AudioState, PermissionState } from './audio';
import type { ConnectionState } from './workflow';

export interface VoiceSession {
  sessionId: string;
  audioState: AudioState;
  permissionState: PermissionState;
  selectedDevice: string;
  connectionState: ConnectionState;
  isMockMode: boolean;
  startedAtMs: number | null;
  pausedAtMs: number | null;
  stoppedAtMs: number | null;
  reconnectAttempts: number;
  bufferDroppedChunks: number;
  vadActive: boolean;
}

export type DemoScenario =
  | 'normal'
  | 'interim_to_final'
  | 'reconnection_replay'
  | 'timeout_recovery'
  | 'high_risk_approval';
