import { test, expect } from 'playwright/test';

// Real end-to-end: one short mlx generation through the UI, verified in
// History and Library, then removed through the Library batch-delete flow.
// Tests share one server and run in declaration order.
test.describe('generate → history → library', () => {
  let marker;

  test.beforeAll(() => {
    marker = `e2e_${Date.now()}`;
  });

  test('batch generation produces 3 playable files', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: 'Generate' })).toBeVisible({ timeout: 30_000 });

    const promptBox = page.locator('textarea').first();
    await promptBox.fill(`${marker} lofi piano loop`);

    const numbers = page.locator('input[type="number"]');
    await numbers.nth(0).fill('3'); // seconds
    await expect(numbers.nth(1)).toHaveValue('3'); // batch default 3

    await page.getByRole('button', { name: '生成', exact: true }).click();

    // status + 3 audio players
    await expect(page.getByText(/完成\s*3\s*個檔案/)).toBeVisible({ timeout: 90_000 });
    const players = page.locator('audio');
    await expect(players).toHaveCount(3);

    // playback works
    const src = await players.first().evaluate((a) => a.src);
    expect(src).toContain('.wav');
  });

  test('history row shows file count 3 and detail switches seeds', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: 'History' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: 'History' }).click();
    // newest row is ours
    const row = page.locator('table tbody tr').first();
    await expect(row).toContainText(marker);
    await expect(row).toContainText('3'); // file count column

    // detail dropdown: pick our record, seeds listed
    await page.locator('input[aria-label*="歷程"]').first().pressSequentially('e2e_');
    await page.keyboard.press('Enter');
    await expect(page.getByText(/seed\s*\d+/).first()).toBeVisible();
  });

  test('library lists the 3 files and batch-delete cleans up', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: 'Library' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: 'Library' }).click();

    // demo.load refreshes choices asynchronously after hydration — wait for
    // the generated batch (exactly 3 files exist in the isolated data dir).
    await expect(page.locator('input[type="checkbox"]')).toHaveCount(3, { timeout: 20_000 });

    const labels = page.locator('label:has(input[type="checkbox"])');
    const n = await labels.count();
    let checked = 0;
    for (let i = 0; i < n; i++) {
      const text = await labels.nth(i).innerText();
      if (text.includes(marker)) {
        await labels.nth(i).locator('input[type="checkbox"]').check();
        checked++;
      }
    }
    expect(checked).toBe(3);

    page.on('dialog', (d) => d.accept());
    await page.getByRole('button', { name: '批次刪除' }).click();
    await expect(page.getByText(/已刪除/)).toBeVisible({ timeout: 20_000 });

    // empty filter state message appears for our now-removed marker
    const libPanel = page
      .locator('[role="tabpanel"]')
      .filter({ hasText: '批次下載' })
      .first();
    await libPanel.locator('textarea').last().fill(marker);
    await page.getByRole('button', { name: '套用篩選' }).click();
    await expect(page.getByText('沒有符合條件的檔案。')).toBeVisible();
  });
});
