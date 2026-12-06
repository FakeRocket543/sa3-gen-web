import { defineConfig } from 'playwright/test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Tests are ORDER-DEPENDENT: boot.spec → continue.spec → generate.spec →
// visual.spec run in declaration order (alphabetical file order) with a
// single worker against ONE shared Gradio server,
// whose state (history records, library files, settings) accumulates across
// specs. visual.spec switches the UI language last, after the other specs
// have run — and continue.spec/generate.spec rely on zh-Hant being the
// default language of a fresh data dir (they match zh-Hant strings like
// 生成 / 完成 N 個檔案).
// Do not reorder the specs or parallelize.

const PORT = 7862;
const CONFIG_DIR = path.dirname(fileURLToPath(import.meta.url));

// --- SA3 runtime resolution ----------------------------------------------
// (a) SA3_REPO / SA3_PYTHON env vars, else
// (b) the "sa3_repo" key of the repo's own settings.json (the file the
//     Settings tab writes — the isolated SA3_DATA_DIR below hides it from
//     the UI, so it has to be read here and passed in as env), with python
//     derived as <sa3_repo>/.venv/bin/python, else
// (c) ~/stable-audio-3/optimized/mlx, if that directory exists.
function repoFromSettings() {
  try {
    const settings = JSON.parse(fs.readFileSync(path.join(CONFIG_DIR, 'settings.json'), 'utf8'));
    const repo = settings?.sa3_repo;
    return typeof repo === 'string' && repo.trim() ? repo.trim() : null;
  } catch {
    return null; // missing or invalid settings.json is fine — fall through
  }
}

function venvPython(repo) {
  const bits = process.platform === 'win32' ? ['Scripts', 'python.exe'] : ['bin', 'python'];
  return path.join(repo, '.venv', ...bits);
}

function resolveRuntime() {
  let repo = process.env.SA3_REPO || repoFromSettings();
  if (!repo) {
    const fallback = path.join(os.homedir(), 'stable-audio-3', 'optimized', 'mlx');
    if (fs.existsSync(fallback)) repo = fallback;
  }
  const python = process.env.SA3_PYTHON || (repo ? venvPython(repo) : null);
  return { repo, python };
}

const { repo, python } = resolveRuntime();

// The UI itself boots without a working runtime (only generation needs one),
// so a missing runtime python must not abort the whole run — boot/visual
// tests can still pass. Warn loudly instead and launch with system python3
// as a best effort; the generation test WILL fail in that case.
let launchPython = python;
if (!python || !fs.existsSync(python)) {
  console.warn(
    `[playwright] WARNING: no SA3 runtime python found${python ? ` at "${python}"` : ''} — ` +
      'booting the UI with system "python3" instead. Boot/visual tests may still pass, ' +
      'but the generation test WILL FAIL. Point the SA3_REPO/SA3_PYTHON env vars or the ' +
      '"sa3_repo" key in settings.json at a runtime with a .venv.'
  );
  launchPython = 'python3';
}

const quote = (p) => `"${String(p).replace(/"/g, '\\"')}"`;

const dataDir = process.env.SA3_E2E_DATA_DIR || `/tmp/sa3_pw_e2e_${Date.now()}`;

const envPrefix = [
  repo ? `SA3_REPO=${quote(repo)}` : null,
  python ? `SA3_PYTHON=${quote(python)}` : null,
  `SA3_DATA_DIR=${quote(dataDir)}`,
  `GRADIO_SERVER_PORT=${PORT}`,
].filter(Boolean).join(' ');

export default defineConfig({
  testDir: 'tests/e2e',
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: false, // one shared Gradio instance, stateful history
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    viewport: { width: 1365, height: 768 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
  webServer: {
    // Isolated data dir: tests never touch the real output/, history.jsonl,
    // or settings.json. Fresh dir per run.
    command: `${envPrefix} ${quote(launchPython)} ui/sa3_template_ui.py`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
  outputDir: 'test-results',
});
