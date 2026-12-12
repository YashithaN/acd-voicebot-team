import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

test.describe('Accessibility (WCAG 2.1 A/AA)', () => {
  test('main application page has no WCAG 2.1 A/AA violations', async ({
    page,
  }) => {
    await page.goto('/');
    await expect(page.getByTestId('mock-mode-banner')).toBeVisible();

    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze();

    expect(
      results.violations,
      results.violations
        .map(
          (v) =>
            `${v.id} (${v.impact ?? 'unknown'}): ${v.help} -> ${v.nodes
              .map((n) => n.target.join(' '))
              .join(', ')}`,
        )
        .join('\n'),
    ).toEqual([]);
  });

  test('open approval dialog has no WCAG 2.1 A/AA violations', async ({
    page,
  }) => {
    await page.goto('/');
    await page.getByRole('button', { name: 'Grant Mic Permission' }).click();
    await page.getByTestId('btn-start-session').click();
    await expect(page.getByTestId('approval-dialog')).toBeVisible();

    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
      .analyze();

    expect(
      results.violations,
      results.violations
        .map(
          (v) =>
            `${v.id} (${v.impact ?? 'unknown'}): ${v.help} -> ${v.nodes
              .map((n) => n.target.join(' '))
              .join(', ')}`,
        )
        .join('\n'),
    ).toEqual([]);
  });
});
