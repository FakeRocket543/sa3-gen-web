import { defineConfig } from 'playwright/test';

const PORT = 7862;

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
    command: `SA3_REPO=${process.env.SA3_REPO || `${process.env.HOME}/projets/ace-step/bench/sa3_repo/optimized/mlx`} ` +
      `SA3_PYTHON=${process.env.SA3_PYTHON || `${process.env.HOME}/projets/ace-step/bench/sa3_repo/optimized/mlx/.venv/bin/python`} ` +
      `SA3_DATA_DIR=${process.env.SA3_E2E_DATA_DIR || `/tmp/sa3_pw_e2e_${Date.now()}`} ` +
      `GRADIO_SERVER_PORT=${PORT} ` +
      `${process.env.SA3_PYTHON || `${process.env.HOME}/projets/ace-step/bench/sa3_repo/optimized/mlx/.venv/bin/python`} ui/sa3_template_ui.py`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
  outputDir: 'test-results',
});
