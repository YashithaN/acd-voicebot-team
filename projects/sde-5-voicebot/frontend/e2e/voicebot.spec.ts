import { expect, test } from '@playwright/test';

test.describe('Academia AI Voice Bot E2E (Mock Mode)', () => {
  test('normal workflow: permission, transcript stream, pause/resume, approval, stop', async ({
    page,
  }) => {
    await page.goto('/');

    await expect(page.getByTestId('mock-mode-banner')).toBeVisible();
    await expect(page.getByTestId('screen-context-badge')).toContainText('OFF');

    await page.getByRole('button', { name: 'Grant Mic Permission' }).click();
    await page.getByTestId('btn-start-session').click();

    await expect(page.getByTestId('audio-state-badge')).toContainText(
      'Recording Active',
    );
    await expect(page.getByTestId('transcript-item-chunk-002')).toContainText(
      'Today we are learning about artificial intelligence',
    );
    await expect(page.getByTestId('segment-status-chunk-002')).toContainText(
      'Final',
    );

    await expect(page.getByTestId('approval-dialog')).toBeVisible();
    await expect(page.getByTestId('approval-risk-explanation')).toBeVisible();

    await page.getByTestId('btn-approve-approval').click();
    await expect(page.getByTestId('approval-dialog')).toBeHidden();
    await expect(page.getByTestId('approval-audit-list')).toContainText(
      'Executed',
    );

    await page.getByTestId('btn-pause-session').click();
    await expect(page.getByTestId('audio-state-badge')).toContainText('PAUSED');

    await page.getByTestId('btn-resume-session').click();
    await expect(page.getByTestId('audio-state-badge')).toContainText(
      'Recording Active',
    );

    await page.getByTestId('btn-stop-session').click();
    await expect(page.getByTestId('audio-state-badge')).toContainText('STOPPED');
  });

  test('rejected approval never executes the proposed action', async ({
    page,
  }) => {
    await page.goto('/');

    await page.getByRole('button', { name: 'Grant Mic Permission' }).click();
    await page.getByTestId('btn-start-session').click();

    await expect(page.getByTestId('approval-dialog')).toBeVisible();
    await page.getByTestId('btn-reject-approval').click();

    await expect(page.getByTestId('approval-dialog')).toBeHidden();
    await expect(page.getByTestId('approval-audit-list')).toContainText(
      'Not Executed (Rejected)',
    );
    await expect(page.getByTestId('workflow-status-step-complete')).toContainText(
      'Rejected',
    );
  });

  test('timeout recovery flow recovers safely via retry', async ({ page }) => {
    await page.goto('/');

    await page.getByRole('button', { name: 'Grant Mic Permission' }).click();
    await page.getByLabel('Mock Session Scenario').selectOption('timeout_recovery');
    await page.getByTestId('btn-start-session').click();

    await expect(page.getByTestId('error-banner')).toContainText('TIMEOUT');
    await expect(
      page.getByTestId('workflow-status-step-transcribe'),
    ).toContainText('Timed Out');

    await page.getByTestId('btn-banner-retry').click();

    await expect(page.getByTestId('error-banner')).toBeHidden();
    await expect(
      page.getByTestId('workflow-status-step-transcribe'),
    ).toContainText('Completed');
    await expect(page.getByTestId('accumulated-transcript')).toContainText(
      'Thank you for using our voice assistant',
    );
  });

  test('reconnection and duplicate-event replay suppresses duplicates', async ({
    page,
  }) => {
    await page.goto('/');

    await page.getByRole('button', { name: 'Grant Mic Permission' }).click();
    await page
      .getByLabel('Mock Session Scenario')
      .selectOption('reconnection_replay');
    await page.getByTestId('btn-start-session').click();

    await expect(page.getByTestId('dedup-counter-badge')).toContainText(
      '1 replay duplicate ignored',
    );
    await expect(page.getByTestId('transcript-item-chunk-001')).toHaveCount(1);
    await expect(page.getByTestId('connection-badge')).toContainText(
      'connected (1 retries)',
    );
  });

  test('keyboard focus trap in approval dialog and responsive mobile/desktop layout', async ({
    page,
  }) => {
    // Desktop layout check
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto('/');
    await page.getByRole('button', { name: 'Grant Mic Permission' }).click();
    await page.getByTestId('btn-start-session').click();

    await expect(page.getByTestId('approval-dialog')).toBeVisible();

    // Verify Tab wraps cleanly inside dialog
    const deferBtn = page.getByTestId('btn-defer-approval');
    const rejectBtn = page.getByTestId('btn-reject-approval');
    const approveBtn = page.getByTestId('btn-approve-approval');

    await approveBtn.focus();
    await page.keyboard.press('Tab');
    await expect(deferBtn).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(rejectBtn).toBeFocused();

    // Escape closes without approving
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('approval-dialog')).toBeHidden();
    await expect(page.getByTestId('approval-audit-list')).toHaveCount(0);

    // Mobile layout check: no horizontal overflow
    await page.setViewportSize({ width: 390, height: 844 });
    const hasOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(hasOverflow).toBe(false);
  });
});
