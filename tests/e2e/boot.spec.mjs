import { test, expect } from 'playwright/test';

// Gradio sub-tab accessible names can carry hidden whitespace; match loosely.
const SUBTABS = [/音樂（快速）/, /音效/, /高品質音樂/];

test.describe('boot & layout', () => {
  test('app hydrates with all tabs and no skeletons', async ({ page }) => {
    await page.goto('/');
    // Gradio shows a 1.4s skeleton placeholder before hydration
    await expect(page.getByRole('tab', { name: 'Generate' })).toBeVisible({ timeout: 30_000 });
    for (const name of ['History', 'Library', 'Settings']) {
      await expect(page.getByRole('tab', { name })).toBeVisible();
    }
    for (const re of SUBTABS) {
      await expect(page.getByRole('tab', { name: re })).toBeVisible();
    }
    // prompt textarea present on Generate tab
    await expect(page.locator('textarea').first()).toBeVisible();
    // no skeleton placeholders left
    await expect(page.getByText('1.4s')).toHaveCount(0);
  });

  test('batch defaults to 3, seconds slider exists', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: 'Generate' })).toBeVisible({ timeout: 30_000 });
    const numbers = page.locator('input[type="number"]');
    await expect(numbers).toHaveCount(2);
    await expect(numbers.nth(0)).toHaveValue(/^\d+$/); // seconds
    await expect(numbers.nth(1)).toHaveValue('3'); // batch default
  });
});
