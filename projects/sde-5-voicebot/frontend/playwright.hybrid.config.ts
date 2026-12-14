import { defineConfig } from '@playwright/test';
import path from 'node:path';

const namedReminder = process.env.NAMED_REMINDER_WAV;
const wav = namedReminder || process.env.WHISPER_TEST_WAV;
if (!wav) throw new Error('Set WHISPER_TEST_WAV to the synthetic reminder WAV.');

export default defineConfig({
  metadata: {
    listingWav: process.env.LIST_REMINDERS_WAV ? path.resolve(process.env.LIST_REMINDERS_WAV) : null,
  },
  testDir: namedReminder ? './named-reminder' : './hybrid',
  timeout: 120000,
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:5190',
    channel: 'chromium',
    permissions: ['microphone'],
    launchOptions: { args: [
      '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
      '--use-file-for-fake-audio-capture=' + path.resolve(wav) + '%noloop',
    ] },
  },
  webServer: [
    {
      command: 'python -B -m uvicorn tests.browser_hybrid:app --app-dir .. --port 8190 --ws-max-size 1024',
      env: { VOICEBOT_ORIGINS: 'http://127.0.0.1:5190', GROQ_API_KEY: '' },
      url: 'http://127.0.0.1:8190/health',
    },
    {
      command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5190 --strictPort',
      env: {
        VITE_ENABLE_HYBRID: 'true', VITE_USE_MOCK_ADAPTER: 'false', VITE_ENABLE_MICROPHONE: 'true',
        VITE_API_BASE_URL: 'http://127.0.0.1:8190',
      },
      url: 'http://127.0.0.1:5190',
    },
  ],
});
