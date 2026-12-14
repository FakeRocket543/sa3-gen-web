import { test, expect } from 'playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Ten-language smoke: every locale in ui/locales/ must be selectable from
// Settings and actually flip the UI (app title changes). Expectations are
// generated from the shipped locale files, so adding a <lang>.json (which
// available_languages() picks up automatically) extends coverage with no
// test edits — but the per-language display name / label / dir below must
// gain an entry, and the sanity test fails loudly until it does.
const LOCALES_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..', 'ui', 'locales');
const LANG_CODES = fs.readdirSync(LOCALES_DIR)
  .filter((f) => f.endsWith('.json'))
  .map((f) => f.slice(0, -5))
  .sort();

// English first (the boot switch target), then the rest in file order.
const EXPECTED = [
  ['en', 'English', '🎵 SA3 Simple Generator', 'ltr'],
  ['hi', 'हिन्दी', '🎵 SA3 सरल जेनरेटर', 'ltr'],
  ['es', 'Español', '🎵 Generador SA3 sencillo', 'ltr'],
  ['fr', 'Français', '🎵 Générateur SA3 simple', 'ltr'],
  ['ar', 'العربية', '🎵 مولّد SA3 البسيط', 'rtl'],
  ['bn', 'বাংলা', '🎵 SA3 সহজ জেনারেটর', 'ltr'],
  ['pt', 'Português', '🎵 Gerador SA3 simples', 'ltr'],
  ['ru', 'Русский', '🎵 Простой генератор SA3', 'ltr'],
  ['ur', 'اردو', '🎵 SA3 سادہ جنریٹر', 'rtl'],
  ['zh-Hant', '繁體中文', '🎵 SA3 簡易生成器', 'ltr'],
];
const BY_CODE = Object.fromEntries(EXPECTED.map((e) => [e[0], e]));

async function pickDropdown(page, comboboxName, optionName) {
  await page.getByRole('combobox', { name: comboboxName }).click();
  const opt = page.getByRole('option', { name: optionName }).first();
  await opt.click();
}

// The language dropdown's accessible name is the localized settings.language
// label, so re-locate it by that label each time (same pattern as
// visual.spec.mjs); the label text changes with the active language.
const LANG_LABEL = {
  'English': 'Interface language',
  'हिन्दी': 'इंटरफ़ेस भाषा',
  'Español': 'Idioma de la interfaz',
  'Français': "Langue de l'interface",
  'العربية': 'لغة الواجهة',
  'বাংলা': 'ইন্টারফেস ভাষা',
  'Português': 'Idioma da interface',
  'Русский': 'Язык интерфейса',
  'اردو': 'انٹرفیس زبان',
  '繁體中文': '介面語言',
};

async function pickLanguage(page, currentSelfName, nextSelfName) {
  await page.getByRole('combobox', { name: LANG_LABEL[currentSelfName] }).click();
  await page.getByRole('option', { name: nextSelfName }).first().click();
}

test.describe('i18n: ten-language switch', () => {
  test('expectation list covers every shipped locale file', () => {
    expect(LANG_CODES).toEqual(EXPECTED.map((e) => e[0]).sort());
    for (const code of LANG_CODES) {
      expect(BY_CODE[code], `missing display-name/label/dir entry for ${code}`).toBeTruthy();
      expect(LANG_LABEL[BY_CODE[code][1]], `missing settings.language label for ${code}`).toBeTruthy();
    }
  });

  test('all locales selectable and flip the app title + dir', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: '設定' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: '設定' }).click();

    await pickDropdown(page, '介面語言', 'English');
    await expect(page.getByText('🎵 SA3 Simple Generator')).toBeVisible({ timeout: 20_000 });

    let current = 'English';
    for (const [, name, title, dir] of EXPECTED.slice(1)) {
      await pickLanguage(page, current, name);
      await expect(page.getByText(title)).toBeVisible({ timeout: 20_000 });
      await expect(page.locator('html')).toHaveAttribute('dir', dir);
      current = name;
    }
  });
});
