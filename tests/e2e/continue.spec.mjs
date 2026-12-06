import { test, expect } from 'playwright/test';

// Continue-panel restoration: an audio-to-audio + inpaint generation, then
// "continue" from History must restore BOTH the archived reference-audio copy
// and the inpaint range, and regeneration must succeed through them.
//
// Ordering: file name sorts between boot.spec and generate.spec — this spec
// runs second and MUST leave zero files/records behind, because generate.spec
// asserts exact library checkbox counts on what it assumes is a clean dir.
test.describe('continue restores reference audio / inpaint', () => {
  test('a2a+inpaint generation continues with restored inputs', async ({ page }) => {
    const marker = `cont_${Date.now()}`;
    await page.goto('/');
    await expect(page.getByRole('tab', { name: 'Generate' })).toBeVisible({ timeout: 30_000 });

    // --- generate with reference audio + inpaint, batch 1 ---
    await page.getByText('進階設定').first().click(); // open advanced (first sub-tab)
    await page.locator('textarea').first().fill(`${marker} a2a piano`);
    const numbers = page.locator('input[type="number"]');
    await numbers.nth(0).fill('3'); // seconds
    await numbers.nth(1).fill('1'); // batch

    // reference audio upload: first file input belongs to the first sub-tab's
    // gr.Audio. Gradio keeps its <audio> element permanently hidden behind a
    // waveform UI — upload completion is signaled by the Clear button instead.
    await page.locator('input[type="file"]').first().setInputFiles('assets/audio/sa3_sm_music_10s.wav');
    await expect(page.getByRole('button', { name: 'Clear' }).first()).toBeVisible({ timeout: 15_000 });

    // inpaint range "0,1" — inside the advanced accordion of the generate tab
    await page.locator('[placeholder*="4,7"]').first().fill('0,1');

    await page.getByRole('button', { name: '生成', exact: true }).click();
    await expect(page.getByText(/完成\s*1\s*個檔案/).first()).toBeVisible({ timeout: 90_000 });

    // --- history: select the record, continue panel restores inputs ---
    await page.getByRole('tab', { name: 'History' }).click();
    const histPanel = page.locator('[role="tabpanel"]').filter({ hasText: '接續使用' }).first();
    await histPanel.locator('input[aria-label*="歷程"]').first().pressSequentially(marker);
    await page.keyboard.press('Enter');

    // open the continue accordion and verify restoration — must match the
    // accordion BUTTON, not the history description paragraph, which also
    // contains the text 接續使用
    await histPanel.getByRole('button', { name: /接續使用/ }).click();
    const inpaintBox = histPanel.locator('[placeholder*="4,7"]').first();
    await expect(inpaintBox).toHaveValue('0,1', { timeout: 10_000 });
    // the restored reference audio loads into the continue panel's gr.Audio —
    // same signal as the upload: a Clear button appears once it has a value
    await expect(histPanel.getByRole('button', { name: 'Clear' }).first()).toBeVisible({ timeout: 10_000 });

    // --- regenerate through the restored inputs ---
    // Proof chain: inpaint is non-empty, and generate() rejects inpaint
    // without reference audio — so a successful finish implies BOTH the
    // inpaint range and the reference audio flowed through regen → generate.
    await histPanel.getByRole('button', { name: '從歷程生成' }).click();
    await expect(histPanel.getByText(/完成\s*1\s*個檔案/).first()).toBeVisible({ timeout: 90_000 });

    // --- cleanup: batch-delete everything so later specs see a clean dir ---
    await page.getByRole('tab', { name: 'Library' }).click();
    const checkboxes = page.locator('input[type="checkbox"]');
    await expect(checkboxes.first()).toBeVisible({ timeout: 20_000 });
    const n = await checkboxes.count();
    expect(n).toBe(2); // one file per generation round
    for (let i = 0; i < n; i++) {
      await checkboxes.nth(i).check();
    }
    page.on('dialog', (d) => d.accept());
    await page.getByRole('button', { name: '批次刪除' }).click();
    await expect(page.getByText(/已刪除\s*2\s*個檔案/)).toBeVisible({ timeout: 20_000 });
    await expect(page.locator('input[type="checkbox"]')).toHaveCount(0, { timeout: 10_000 });
  });
});
