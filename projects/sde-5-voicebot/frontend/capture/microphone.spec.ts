import { expect, test } from '@playwright/test';

test('browser frames, lifecycle, server counts and cleanup', async ({ page }) => {
  const frames: number[] = [];
  const counts: number[] = [];
  page.on('websocket', socket => {
    if (!socket.url().endsWith('/audio')) return;
    socket.on('framesent', ({ payload }) => {
      if (typeof payload !== 'string') frames.push(payload.length);
    });
    socket.on('framereceived', ({ payload }) => {
      if (typeof payload === 'string') counts.push(JSON.parse(payload).framesReceived);
    });
  });
  await page.goto('/');
  await expect(page.getByText('Simulate Denied')).toHaveCount(0);
  await page.getByText('Grant Mic Permission').click();
  await page.getByTestId('btn-start-session').click();
  await expect.poll(() => frames.length).toBeGreaterThan(3);
  await page.getByTestId('btn-pause-session').click();
  await expect(page.getByTestId('btn-resume-session')).toBeEnabled();
  const paused = frames.length;
  expect(counts.at(-1)).toBe(paused);
  await page.waitForTimeout(200);
  expect(frames.length).toBe(paused);
  await page.getByTestId('btn-resume-session').click();
  await expect.poll(() => frames.length).toBeGreaterThan(paused);
  await page.getByTestId('btn-stop-session').click();
  await expect(page.getByTestId('btn-reset-session')).toBeVisible();
  expect(counts.at(-1)).toBe(frames.length);
  expect(new Set(frames)).toEqual(new Set([640]));
  await expect(page.getByTestId('approval-dialog')).toHaveCount(0);
});

test('permission rejection keeps capture off', async ({ page }) => {
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('', 'NotAllowedError'); };
  });
  await page.goto('/');
  await page.getByText('Grant Mic Permission').click();
  await expect(page.getByTestId('permission-badge')).toHaveText('Denied');
  await expect(page.getByTestId('btn-start-session')).toBeDisabled();
});

for (const failure of ['track', 'socket']) {
  test(failure + ' loss releases input', async ({ page }) => {
    await page.addInitScript(() => {
      const open = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = async options => {
        const stream = await open(options);
        const track = stream.getAudioTracks()[0];
        window.addEventListener('lose-track', () => track.dispatchEvent(new Event('ended')));
        window.addEventListener('check-track', () => { document.title = track.readyState; });
        return stream;
      };
      const Base = WebSocket;
      window.WebSocket = class extends Base {
        constructor(url: string | URL, protocols?: string | string[]) {
          super(url, protocols);
          if (String(url).endsWith('/audio')) window.addEventListener('lose-socket', () => this.close());
        }
      };
    });
    await page.goto('/');
    await page.getByText('Grant Mic Permission').click();
    await page.getByTestId('btn-start-session').click();
    await expect(page.getByTestId('btn-pause-session')).toBeEnabled();
    await page.evaluate(kind => window.dispatchEvent(new Event('lose-' + kind)), failure);
    await expect(page.getByTestId('error-banner')).toContainText('CAPTURE_LOST');
    await expect(page.getByTestId('btn-reset-session')).toBeVisible();
    await page.evaluate(() => window.dispatchEvent(new Event('check-track')));
    await expect(page).toHaveTitle('ended');
  });
}
