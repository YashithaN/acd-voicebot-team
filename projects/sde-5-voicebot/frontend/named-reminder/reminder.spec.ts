import { chromium, expect, test } from '@playwright/test';

test('transcribed named reminder is saved only on approval', async ({ page, request }) => {
  const count = async () => (await request.get('http://127.0.0.1:8190/test/count')).json();
  await page.goto('/');
  await page.getByText('Grant Mic Permission').click();
  await page.getByTestId('btn-start-session').click();
  await expect(page.getByTestId('transcript-segment-list')).toContainText(/AI project review/i,
    { timeout: 60000 });
  const dialog = page.getByTestId('approval-dialog');
  await expect(dialog).toContainText('Create reminder');
  await expect(dialog).toContainText('AI project review');
  const tomorrow = new Date(Date.now() + (24 + 5.5) * 3600000).toISOString().slice(0, 10);
  await expect(dialog).toContainText(tomorrow + 'T10:00:00+05:30');
  expect(await count()).toBe(0);
  await page.getByTestId('btn-approve-approval').click();
  await expect(page.getByTestId('approval-audit-list')).toContainText('Reminder #1 created.');
  expect(await count()).toBe(1);
  await page.getByTestId('btn-stop-session').click();
  await expect(page.getByTestId('btn-reset-session')).toBeVisible();

  const listingWav = test.info().project.metadata.listingWav;
  if (listingWav) {
    await test.step('retrieve the approved item through a new microphone session', async () => {
      // The fake audio input file is selected at Chromium launch. A second
      // browser also proves the answer cannot come from React session state.
      const browser = await chromium.launch({
        channel: 'chromium',
        args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
          '--use-file-for-fake-audio-capture=' + listingWav + '%noloop'],
      });
      try {
        const reader = await browser.newPage({ permissions: ['microphone'] });
        await reader.goto(page.url());
        await reader.getByText('Grant Mic Permission').click();
        await reader.getByTestId('btn-start-session').click();
        await expect(reader.getByTestId('transcript-segment-list')).toContainText(
          /list my reminders/i, { timeout: 60000 },
        );
        const output = reader.getByRole('region', { name: 'Assistant voice' }).getByRole('status');
        await expect(output).toContainText('AI project review');
        await expect(output).toContainText(tomorrow + ' at 10:00 AM IST');
        await expect(output).toContainText('scheduled');
        await expect(reader.getByTestId('approval-dialog')).toHaveCount(0);
        await reader.getByTestId('btn-stop-session').click();
        expect(await count()).toBe(1);
      } finally {
        await browser.close();
      }
    });
  }
});
