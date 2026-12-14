import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './capture',
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:5189',
    channel: 'chromium',
    actionTimeout: 8000,
    permissions: ['microphone'],
    launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] },
  },
  webServer: [
    {
      command: 'python -B -m uvicorn backend.app:app --app-dir .. --port 8189 --ws-max-size 1024',
      env: { VOICEBOT_ORIGINS: 'http://127.0.0.1:5189' },
      url: 'http://127.0.0.1:8189/health',
    },
    {
      command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5189 --strictPort',
      env: {
        VITE_ENABLE_HYBRID: 'false', VITE_USE_MOCK_ADAPTER: 'false', VITE_ENABLE_MICROPHONE: 'true',
        VITE_API_BASE_URL: 'http://127.0.0.1:8189',
      },
      url: 'http://127.0.0.1:5189',
    },
  ],
});
