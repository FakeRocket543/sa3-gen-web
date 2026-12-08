import { test, expect } from 'playwright/test';
import fs from 'node:fs';
import path from 'node:path';

// Regression guard for the settings-corruption bug: merely loading the page
// or visiting the Settings tab used to rewrite settings.json with first-choice
// values (hydration race in radio groups — fixed by dropdown conversion +
// .input-only persistence wiring). This test plants canary NON-first-choice
// values, then stresses every former trigger and asserts the file never moves.
test.describe('settings persistence anti-corruption', () => {
  test('load / tab visits / reloads never rewrite settings.json', async ({ page }) => {
    test.setTimeout(90_000);
    await page.goto('/');
    await expect(page.getByRole('tab', { name: '設定' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: '設定' }).click();

    // locate settings.json via the output dir rendered in the Settings tab
    const outdir = await page.evaluate(() => {
      const code = [...document.querySelectorAll('code')].map((e) => e.textContent.trim());
      return code.find((x) => x.endsWith('/output') || x.endsWith('\\output') || x.includes('output'));
    });
    expect(outdir).toBeTruthy();
    const settingsPath = path.join(outdir, '..', 'settings.json');
    const readTheme = () => {
      try {
        return JSON.parse(fs.readFileSync(settingsPath, 'utf8'))?.theme;
      } catch {
        return undefined;
      }
    };

    // plant canary: 抹茶拿鐵 is the THIRD choice — corruption always snapped to first
    await page.getByRole('combobox', { name: '色系' }).click();
    await page.getByRole('option', { name: '抹茶拿鐵' }).first().click();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'croq-matcha');
    await expect.poll(() => readTheme(), { timeout: 15_000 }).toBe('croq-matcha');

    // stress every former corruption trigger: reload, hydration settling,
    // settings tab visits, other-tab round-trips
    for (let round = 0; round < 3; round++) {
      await page.reload();
      await expect(page.getByRole('tab', { name: '設定' })).toBeVisible({ timeout: 30_000 });
      // click settings FAST after reload — inside the hydration race window
      await page.getByRole('tab', { name: '設定' }).click();
      await page.getByRole('tab', { name: '生成' }).click();
      await page.getByRole('tab', { name: '歷程' }).click();
      await page.getByRole('tab', { name: '音檔庫' }).click();
      await page.getByRole('tab', { name: '設定' }).click();
      expect(readTheme()).toBe('croq-matcha');
    }

    // final consistency: persisted value, boot theme and dropdown display agree
    expect(readTheme()).toBe('croq-matcha');
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'croq-matcha');

    // restore the default so visual.spec's own theme selection stays meaningful
    await page.getByRole('combobox', { name: '色系' }).click();
    await page.getByRole('option', { name: '經典紅' }).first().click();
    await expect.poll(() => readTheme(), { timeout: 15_000 }).toBe('croq-red');
  });
});
