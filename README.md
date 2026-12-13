# sa3-gen-web — SA3 Simple Generator

A template-first web UI for [Stable Audio 3](https://github.com/Stability-AI/stable-audio-3), built for people who don't know what "steps", "CFG" or "σmax" mean — pick a template, describe what you need, press generate.

English | [繁體中文](#繁體中文)

---

## Why this exists

Every other Stable Audio 3 UI is parameter-first: they assume you already understand diffusion sampler settings. This one is **task-first**:

- **Templates for real use cases** — corporate video, podcast intro, documentary interview, footsteps, rain ambience… each carries recommended parameters and a one-line hint explaining what it's for.
- **10-language UI** — English, 繁體中文, हिन्दी, Español, Français, العربية, বাংলা, Português, Русский, اردو (the world's 10 most-spoken languages by total speakers), switchable live in Settings (the only zh-Hant SA3 UI we know of).
- **History & Library** — every generation is archived with its full parameter set, replayable, continuable, batch-downloadable as zip, batch-deletable.
- **Local & private** — runs against your own Stable Audio 3 install on Apple Silicon (MLX, Metal GPU) or Windows/Linux (TFLite CPU). No cloud, no API keys.

Companions: the research/tutorial page [`index.html`](index.html) (zh-Hant) explains the underlying pipeline, parameters, prompt engineering and benchmark data in depth — open it in any browser.

## Install

See [INSTALL.md](INSTALL.md) (humans) or [AGENTS.md](AGENTS.md) (AI-agent bootstrap: non-interactive paths, auth matrix, verification commands, known traps). Short version:

```bash
# macOS / Linux
./install.sh    # clones upstream stable-audio-3, sets up runtime + this UI
./run.sh

# Windows (PowerShell)
.\install.ps1
.\run.bat
```

Then open http://127.0.0.1:7860

Requirements: Python 3.11, uv, ~8 GB disk for model weights. Apple Silicon uses the MLX runtime; Windows/Linux use the TFLite runtime. Medium model weights require a Hugging Face account and accepting the `stabilityai/stable-audio-3-medium` license.

## Features

**Generate** — three sub-tabs (fast music / sound FX / high-quality music). Templates auto-fill prompt + parameters. Advanced accordion exposes decoder, steps, CFG, σmax, seed, negative prompt, reference audio (audio-to-audio) and inpaint range. Batch generation up to 8 variations with reproducible seeds.

**History** — filterable table of every generation; select a record to play its files and inspect full parameters; "continue" reloads every parameter (including length and seed) into a generator panel.

**Library** — file-centric view with per-file preview, batch zip download, batch delete (deletion also prunes history records and their archive folders).

**Settings** — interface language (10 languages incl. English / 繁體中文, live switch), color theme (4 palettes, live preview), SA3 runtime path.

## Configuration

Runtime resolution order:

1. `SA3_REPO` / `SA3_PYTHON` environment variables (the `run` scripts set these via `.sa3-ui.env`)
2. `settings.json` (writable from the Settings tab)
3. `~/stable-audio-3/optimized/<mlx|tflite>` platform default

Generated audio lands in `output/archive/<timestamp>_<slug>/` together with `prompt.txt` and `meta.json`, so every clip is reproducible. `output/` and `settings.json` are gitignored.

## Development

E2E tests (Playwright 1.64) live in `tests/e2e`:

```bash
npm install && npx playwright install chromium
npm test
```

Tests boot the UI against an isolated data dir (fresh `SA3_DATA_DIR` in `/tmp` per run) — your real `output/` and `settings.json` are never touched. The generation test needs a working SA3 runtime (resolved from `SA3_REPO`/`SA3_PYTHON`, `settings.json`, or `~/stable-audio-3/optimized/mlx` — see `playwright.config.mjs`); boot/visual tests pass without one. Tests are order-dependent and run single-worker against one shared server.

## License stack — read before use

This repository (UI, templates, docs) is **MIT-licensed** (see [LICENSE](LICENSE)). The components it drives are not:

| Layer | Terms |
|---|---|
| This repo (UI code, templates, tutorial page) | MIT |
| Upstream inference code ([Stability-AI/stable-audio-3](https://github.com/Stability-AI/stable-audio-3)) | MIT, © Stability AI |
| Model weights | [Stability AI Community License](https://stability.ai/license) — free below US$1M annual revenue, commercial use requires registration; you own your outputs to the extent permitted by law, provided AS IS with no warranties |
| T5Gemma text encoder | [Gemma Terms of Use](https://ai.google.dev/gemma/terms), incl. use restrictions |

The sample WAVs in `assets/audio/` were generated locally with Stable Audio 3 and are included as model-output examples — prompt/seed provenance and the governing output terms are in [NOTICE](NOTICE). `index.html` contains material adapted from the upstream MIT-licensed README/docs (attribution in its appendix).

> ⚠️ **Security:** this UI has no authentication — keep it on `127.0.0.1`. See [SECURITY.md](SECURITY.md) before exposing it in any way.

## Structure

```
├── install.sh / install.ps1 / run.sh / run.bat   # cross-platform bootstrap
├── ui/sa3_template_ui.py   # the app (Gradio)
├── ui/i18n.py + ui/locales/                      # 10 languages: en, zh-Hant, hi, es, fr, ar, bn, pt, ru, ur
├── templates.json          # 10-language template library (music + sfx; prompts stay English)
├── index.html              # zh-Hant deep-dive tutorial page
├── prompts/prompt_library.md                     # prompt cheat sheet
└── assets/audio/           # locally generated sample clips
```

---

## 繁體中文

給**不會用的人**的 Stable Audio 3 模板產生器：選模板 → 寫需求 → 按生成，不需要懂 steps、CFG、σmax。

- **任務導向模板**：企業形象片、Podcast 片頭、紀錄片訪談、腳步聲、雨聲……每個模板自動帶入建議參數與用途提示。
- **雙語介面**：繁體中文 / English，Settings 即時切換。
- **History / Library**：每次生成完整留存參數，可播放、接續生成、批次 zip 下載、批次刪除。
- **本機執行**：Apple Silicon 走 MLX（Metal GPU），Windows/Linux 走 TFLite（CPU）。無雲端、無 API key。
- **佈景主題**：4 組色系即時切換。

安裝見 [INSTALL.md](INSTALL.md)；深度教學（管線、參數、prompt 工程、實測數據）請用瀏覽器開啟 [`index.html`](index.html)。

E2E 測試：`npm install && npx playwright install chromium`，然後 `npm test`（Playwright 1.64）。測試使用隔離資料目錄，不會動到真正的 `output/`；生成測試需要可用的 SA3 runtime。

授權注意：本 repo 為 MIT，但模型權重受 [Stability AI Community License](https://stability.ai/license) 約束（年營收 US$1M 以下免費、商用需註冊），T5Gemma 另有 [Gemma 條款](https://ai.google.dev/gemma/terms)。
