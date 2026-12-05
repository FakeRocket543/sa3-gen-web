import { test, expect } from 'playwright/test';

// Gradio radios hide their <input>; synthetic clicks on the input work for
// theme/mode, the visible label is needed for language. Pick by VALUE so the
// tests are language-agnostic, and poll the checked state as ground truth.
async function pickRadio(page, value) {
  // Gradio radios hide their <input>; synthetic clicks set checked but never
  // fire Gradio's handlers (untrusted events). A real mouse click on the
  // visible span inside the label is what actually toggles the component.
  const label = page.locator('label', { has: page.locator(`input[value="${value}"]`) });
  await label.locator('span').first().click({ force: true });
  await page.waitForFunction(
    (v) => [...document.querySelectorAll('input[type="radio"]')].find((r) => r.value === v)?.checked === true,
    value,
    { timeout: 15_000 }
  );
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
    await expect(page.getByRole('tab', { name: 'Settings' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: 'Settings' }).click();

    await pickRadio(page, 'croq-matcha');
    await pickRadio(page, 'light');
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
    await expect(page.getByRole('tab', { name: 'Settings' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: 'Settings' }).click();

    // zh-Hant → English
    await pickRadio(page, 'en');
    // true flip signal: the zh submit button disappears (top tabs read the
    // same in both languages, so they are useless here)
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
      // the language option itself shows its native name by design
      return texts.filter((s) => /[\u4e00-\u9fff]/.test(s) && s !== '繁體中文');
    });
    expect(cjkLeftover).toEqual([]);

    // English → zh-Hant
    await pickRadio(page, 'zh-Hant');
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
      const allowed = ['Generate', 'History', 'Library', 'Settings', 'English', 'Use via API', 'Stop Recording'];
      return texts.filter((s) => /^[A-Za-z0-9 ,.()%（）→↺▼-]+$/.test(s) && !allowed.includes(s));
    });
    expect(enLeftover).toEqual([]);
  });

  test('dark mode applies and body background flips dark', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: 'Settings' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: 'Settings' }).click();

    await pickRadio(page, 'dark');
    await expect(page.locator('body')).toHaveClass(/dark/, { timeout: 15_000 });
    await page.waitForTimeout(600);
    await page.screenshot({ path: 'test-artifacts/visual-dark.png' });

    // Gradio paints the page on the gradio-app element, not body — body's
    // computed color stays light even with .dark applied.
    const bg = await page.evaluate(() => getComputedStyle(document.querySelector('gradio-app')).backgroundColor);
    const [r, g, b] = bg.match(/\d+/g).map(Number);
    expect(r + g + b).toBeLessThan(150);
  });
});
