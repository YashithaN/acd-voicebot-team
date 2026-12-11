/**
 * Mirrors Python `audio/device.py` -> `PermissionState`.
 */
export type PermissionState = 'unknown' | 'granted' | 'denied';

/**
 * Mirrors Python `audio/lifecycle.py` -> `AudioState`.
 */
export type AudioState = 'idle' | 'running' | 'paused' | 'stopped';

export interface AudioDeviceInfo {
  id: string;
  name: string;
  isMock: boolean;
}
