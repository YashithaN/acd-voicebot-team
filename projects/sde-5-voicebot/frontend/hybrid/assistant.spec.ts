import { expect, test } from '@playwright/test';

test('real local recognition, simulated Groq, explicit approval and synthesized reply dispatch',
  async ({ page, request }) => {
    await page.addInitScript(() => {
      const output = Object.assign(new EventTarget(), {
        getVoices: () => [{}],
        speak: (utterance: SpeechSynthesisUtterance) => {
          document.title = utterance.text;
          utterance.dispatchEvent(new Event('end'));
        },
        cancel: () => {},
      });
      Object.defineProperty(window, 'speechSynthesis', { value: output });
    });
    const count = async () => (await request.get('http://127.0.0.1:8190/test/count')).json();
    await page.goto('/');
    await page.getByLabel('Speak replies').check();
    await page.getByText('Grant Mic Permission').click();
    await page.getByTestId('btn-start-session').click();
    await expect(page.getByTestId('transcript-segment-list')).toContainText(/reminder/i, { timeout: 60000 });
    await expect(page.getByTestId('approval-dialog')).toContainText('Study');
    await expect(page).toHaveTitle(/Please check the reminder/);
    expect(await count()).toBe(0);
    await page.getByTestId('btn-approve-approval').click();
    await expect(page.getByTestId('approval-audit-list')).toContainText('Executed');
    await expect(page).toHaveTitle(/Reminder #1 created/);
    expect(await count()).toBe(1);
    await page.getByTestId('btn-stop-session').click();
    await expect(page.getByTestId('btn-reset-session')).toBeVisible();
  });
