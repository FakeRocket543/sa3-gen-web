import { test, expect } from 'playwright/test';

// Settings controls are DROPDOWNS (combobox role) — radio groups were replaced
// because Gradio 6 radios in lazily-mounted tabs could settle to first-choice
// during hydration races and persist that wrong value over the user's real
// settings. Dropdowns are single-value controls without that failure mode.
// Option labels are localized; the suite's fresh data dir boots in zh-Hant.
async function pickDropdown(page, comboboxName, optionName) {
  await page.getByRole('combobox', { name: comboboxName }).click();
  const opt = page.getByRole('option', { name: optionName }).first();
  await opt.click();
}

test.describe('visual: theme / mode / language', () => {
  test.beforeEach(async ({ page }, testInfo) => {
    page.on('console', (m) => {
      if (m.type() === 'error') console.log(`[${testInfo.title}] CONSOLE-ERR:`, m.text().slice(0, 150));
    });
    page.on('pageerror', (e) => console.log(`[${testInfo.title}] PAGE-ERR:`, String(e).slice(0, 150)));
  });

  test('croq-matcha + light mode recolors live and persists across reload', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: '設定' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: '設定' }).click();

    await pickDropdown(page, '色系', '抹茶拿鐵');
    await pickDropdown(page, '外觀模式', '淺色');
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'croq-matcha');
    await expect(page.locator('body')).not.toHaveClass(/dark/);
    const primary500 = await page.evaluate(() =>
      getComputedStyle(document.body).getPropertyValue('--primary-500').trim()
    );
    expect(primary500.toLowerCase()).toBe('#4f824f');

    await page.screenshot({ path: 'test-artifacts/visual-light-matcha.png' });

    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'croq-matcha', { timeout: 30_000 });
    await expect(page.locator('body')).not.toHaveClass(/dark/);
  });

  test('language switch leaves no stale labels (bidirectional scan)', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: '設定' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: '設定' }).click();

    // zh-Hant → English
    await pickDropdown(page, '介面語言', 'English');
    // true flip signal: the zh submit button disappears
    await expect
      .poll(
        () => page.evaluate(() =>
          [...document.querySelectorAll('button')].some((b) => b.textContent.trim() === 'Generate') &&
          ![...document.querySelectorAll('button')].some((b) => b.textContent.trim() === '生成')),
        { timeout: 20_000 }
      )
      .toBe(true);
    const cjkLeftover = await page.evaluate(() => {
      const texts = [...document.querySelectorAll('label span, label, button, [role="tab"]')]
        .map((e) => e.textContent?.trim())
        .filter((x) => x && x.length > 0 && x.length < 40);
      // language option names are self-named by design (繁體中文 stays)
      return texts.filter((s) => /[一-鿿]/.test(s) && s !== '繁體中文');
    });
    expect(cjkLeftover).toEqual([]);

    // English → zh-Hant
    await pickDropdown(page, 'Interface language', '繁體中文');
    await expect
      .poll(
        () => page.evaluate(() => [...document.querySelectorAll('button')].some((b) => b.textContent.trim() === '生成')),
        { timeout: 20_000 }
      )
      .toBe(true);
    const enLeftover = await page.evaluate(() => {
      const texts = [...document.querySelectorAll('label span, label, button, [role="tab"]')]
        .map((e) => e.textContent?.trim())
        .filter((x) => x && x.length > 2 && x.length < 40);
      // 'Settings' is Gradio's own footer chrome (framework UI, not app i18n)
      const allowed = ['English', 'Use via API', 'Stop Recording', 'Seed', 'Settings'];
      return texts.filter((s) => /^[A-Za-z0-9 ,.()%（）→↺▼-]+$/.test(s) && !allowed.includes(s));
    });
    expect(enLeftover).toEqual([]);
  });

  test('dark mode applies and body background flips dark', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: '設定' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: '設定' }).click();

    await pickDropdown(page, '外觀模式', '深色');
    await expect(page.locator('body')).toHaveClass(/dark/, { timeout: 15_000 });
    await page.waitForTimeout(600);
    await page.screenshot({ path: 'test-artifacts/visual-dark.png' });

    // Gradio paints the page on the gradio-app element, not body — body's
    // computed color stays light even with .dark applied.
    const bg = await page.evaluate(() => getComputedStyle(document.querySelector('gradio-app')).backgroundColor);
    const [r, g, b] = bg.match(/\d+/g).map(Number);
    expect(r + g + b).toBeLessThan(150);

    // restore light mode for any later visual consumers
    await pickDropdown(page, '外觀模式', '淺色');
    await expect(page.locator('body')).not.toHaveClass(/dark/, { timeout: 15_000 });
  });
});
