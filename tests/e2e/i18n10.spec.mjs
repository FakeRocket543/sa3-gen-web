import { test, expect } from 'playwright/test';

// Ten-language smoke: every locale in ui/locales/ must be selectable from
// Settings and actually flip the UI (app title changes). New locales are
// added by dropping a <lang>.json file — available_languages() scans the
// directory — so this loops over a fixed expectation list that must match
// the shipped files; keep it in sync when adding/removing a language.
const EXPECTED = [
  ['English', '🎵 SA3 Simple Generator'],
  ['हिन्दी', '🎵 SA3 सरल जेनरेटर'],
  ['Español', '🎵 Generador SA3 sencillo'],
  ['Français', '🎵 Générateur SA3 simple'],
  ['العربية', '🎵 مولّد SA3 البسيط'],
  ['বাংলা', '🎵 SA3 সহজ জেনারেটর'],
  ['Português', '🎵 Gerador SA3 simples'],
  ['Русский', '🎵 Простой генератор SA3'],
  ['اردو', '🎵 SA3 سادہ جنریٹر'],
  ['繁體中文', '🎵 SA3 簡易生成器'],
];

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
  test('all 10 locales selectable and flip the app title', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab', { name: '設定' })).toBeVisible({ timeout: 30_000 });
    await page.getByRole('tab', { name: '設定' }).click();

    await pickDropdown(page, '介面語言', 'English');
    await expect(page.getByText('🎵 SA3 Simple Generator')).toBeVisible({ timeout: 20_000 });

    let current = 'English';
    for (const [name, title] of EXPECTED.slice(1)) {
      await pickLanguage(page, current, name);
      await expect(page.getByText(title)).toBeVisible({ timeout: 20_000 });
      current = name;
    }
  });
});
