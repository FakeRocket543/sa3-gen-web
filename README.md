# sa3-gen-web — SA3 Simple Generator

A template-first web UI for [Stable Audio 3](https://github.com/Stability-AI/stable-audio-3), built for people who don't know what "steps", "CFG" or "σmax" mean — pick a template, describe what you need, press generate.

English | [繁體中文](README.zh-Hant.md)

![Generate tab](assets/screenshots/en/generate.png)

## Why this exists

Most other Stable Audio 3 UIs are parameter-first: they assume you already understand diffusion sampler settings. This one is **task-first**:

- **Templates for real use cases** — corporate video, podcast intro, documentary interview, footsteps, rain ambience… each carries recommended parameters and a one-line hint explaining what it's for.
- **10-language UI** — English, 繁體中文, हिन्दी, Español, Français, العربية, বাংলা, Português, Русский, اردو (top languages by total speakers), switchable live in Settings (the only zh-Hant SA3 UI we know of). A fresh install starts in 繁體中文.
- **History & Library** — every generation is archived with its full parameter set, replayable, continuable, batch-downloadable as zip, batch-deletable.
- **Agent-ready MCP server** — the same template catalog and generation engine over stdio JSON-RPC for agent harnesses, plus a persisted job queue (see [docs/MCP.md](docs/MCP.md)).
- **Local & private** — runs against your own Stable Audio 3 install on Apple Silicon (MLX, Metal GPU) or Windows/Linux (TFLite CPU, or PyTorch CUDA on NVIDIA). No cloud, no API keys.

Companions: the research/tutorial page [`index.html`](index.html) (zh-Hant) explains the underlying pipeline, parameters, prompt engineering and benchmark data in depth — open it in any browser.

## Install

See [INSTALL.md](INSTALL.md) (humans) or [AGENTS.md](AGENTS.md) (AI-agent bootstrap: non-interactive paths, auth matrix, verification commands, known traps). Short version:

```bash
# macOS / Linux
./install.sh    # clones upstream stable-audio-3, sets up runtime + this UI, then launches it
./run.sh        # restart the UI later

# Windows (PowerShell)
.\install.ps1
.\run.bat        # restart the UI later
```

Then open http://127.0.0.1:7860

Requirements: Python 3.11, uv, ~8 GB disk for model weights. Apple Silicon uses the MLX runtime; Windows/Linux use the TFLite runtime on CPU (a machine with an NVIDIA GPU, on Windows or Linux, can use the PyTorch CUDA route instead).

### Model downloads & Hugging Face access

Weights are downloaded automatically on first use. Whether that download needs a Hugging Face account depends on the runtime:

| Runtime | Typical platform | HF account needed? |
|---|---|---|
| MLX (`optimized/mlx`) | macOS Apple Silicon | **No** |
| TFLite (`optimized/tflite`) | Windows / Linux, CPU | **No** |
| PyTorch (upstream `stable-audio-3`) | NVIDIA GPU | **Yes** |

Why: the MLX/TFLite runtimes use the *optimized* weights in `stabilityai/stable-audio-3-optimized`, which are public — anonymous downloads work. The original PyTorch SA3 weights (`stable-audio-3-medium`, `stable-audio-3-small-music`, `stable-audio-3-small-sfx`) are **gated**: you need an HF account, you must click **Agree and access repository** on each model page, and the machine must be logged in (`HF_TOKEN` or `hf auth login`).

#### Windows: which route needs what

- **CPU route (TFLite, default):** no Hugging Face account. `.\install.ps1` sets up the runtime; on first generation the weights download anonymously from the public optimized repo (~8 GB). Just let it finish.
- **NVIDIA GPU route (PyTorch/CUDA):** the HF gate applies. `install.ps1` detects the GPU and asks for a token; if you skip that:
  1. Create an account at https://huggingface.co
  2. Open https://huggingface.co/stabilityai/stable-audio-3-medium and click **Agree and access repository** (do the same for `stable-audio-3-small-music` if you use it)
  3. Run `uvx --from huggingface_hub hf auth login` (or set `HF_TOKEN`)
  4. Re-run `.\install.ps1`
- Note: logging in is not enough by itself — without the "Agree" click, downloads return 403.
- Also note: PyPI's Windows torch wheel is CPU-only; `install.ps1` reinstalls the CUDA build. Don't run a plain `uv sync` afterwards or you'll silently fall back to CPU.

## Usage

The app has four tabs: **Generate**, **History**, **Library** and **Settings**. Everything below also applies to the 繁體中文 interface, which mirrors it one-to-one.

### 1. Pick a generator

The **Generate** tab has three sub-tabs, one per model:

| Sub-tab | Model | Good for |
|---|---|---|
| Music (fast) | `sm-music` | quick background music, loops, beds |
| Sound FX | `sm-sfx` | short effects, foley, ambience |
| Music (high quality) | `medium` | final music when quality matters (slower) |

### 2. Pick a template, then edit the prompt

Choose a **Template** (corporate film, podcast intro, rain ambience…) and it fills in the prompt, the length and the recommended parameters, plus a one-line hint. The prompt field stays editable: the template is a starting point, not a cage.

### 3. Set length and batch count

- **Length (seconds)** — 3–120 s. Defaults depend on the sub-tab (10 s music, 5 s SFX).
- **Batch count** — 1–8 variations per run. Each variation gets its own seed, so you can keep the one you like and reproduce it later.

### 4. Press Generate

Progress streams into the status line below the button. Finished variations appear as players with a download box; **Cancel** stops the batch immediately — the variation in progress is discarded, already-finished ones stay. Every result is written to `output/archive/<timestamp>_<slug>/` with `prompt.txt` and `meta.json`, so it is reproducible.

### 5. Advanced settings (optional)

Open the **Advanced settings** accordion when you need more control:

- **Decoder** — `same-s` (fast) / `same-l` (finer).
- **Steps** (1–16) — higher = slower, potentially more detail.
- **CFG** (0–10) — how strictly the prompt is followed; 1.0 is a good default.
- **σmax** (0.01–2.0) — initial noise level.
- **Seed** — random, or fixed for reproducibility (the seed actually used is shown after each run).
- **Negative prompt** — things you *don't* want ("no vocals", "no drums").
- **Reference audio** (A2A) — upload a 44.1 kHz WAV to transform/extend it.
- **Inpaint range** — `start,end` in seconds (e.g. `4,7`), to regenerate only part of the reference audio.

![Advanced settings](assets/screenshots/en/advanced.png)

### 6. History

Every generation is a row: time, prompt, template, model, length, file count. Filter by style / model / length / keyword, select a record to replay its files and inspect its summary; the **Continue (load parameters)** panel holds the full parameter set (including negative prompt, batch count, inpaint and reference audio) and loads it back into a generator panel to generate more variations from it.

![History tab](assets/screenshots/en/history.png)

### 7. Library

The file-centric view: every generated file with its metadata. Check a single file to preview it, download the selection as a zip, or delete it (deletion also prunes the matching history records and archive folders).

![Library tab](assets/screenshots/en/library.png)

### 8. Settings

- **Interface language** — 10 languages, switched live.
- **Color theme** — 7 palettes with a live preview, plus appearance mode (system / light / dark).
- **Runtime path** — point the UI at your SA3 runtime (`optimized/mlx`, `optimized/tflite`, or the upstream repo root); **Save & check** validates it.
- Also shows the HF note, the output directory, and the runtime path currently in effect.

![Settings tab](assets/screenshots/en/settings.png)

## Configuration

Runtime resolution order:

1. `SA3_REPO` / `SA3_PYTHON` environment variables (the `run` scripts set these via `.sa3-ui.env`)
2. `settings.json` (writable from the Settings tab)
3. `~/stable-audio-3/optimized/<mlx|tflite>` platform default

Generated audio lands in `output/archive/<timestamp>_<slug>/` together with `prompt.txt` and `meta.json`, so every clip is reproducible. `output/` and `settings.json` are gitignored. Set `SA3_DATA_DIR` to relocate `output/`, history and settings in one move (portable installs, tests).

## Development

E2E tests (Playwright 1.64) live in `tests/e2e`:

```bash
npm install && npx playwright install chromium
npm test
```

Tests boot the UI against an isolated data dir (fresh `SA3_DATA_DIR` in the OS temp directory per run) — your real `output/` and `settings.json` are never touched. The generation test needs a working SA3 runtime (resolved from `SA3_REPO`/`SA3_PYTHON`, `settings.json`, or `~/stable-audio-3/optimized/mlx` — see `playwright.config.mjs`); boot/visual tests pass without one. Tests are order-dependent and run single-worker against one shared server. The UI requires Gradio >= 6 (`requirements.txt`) — on Gradio 5 it boots but audio players silently 404.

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
├── ui/sa3_mcp.py + ui/sa3_core.py                # stdio MCP server for agents + shared non-Gradio core
├── ui/i18n.py + ui/locales/                      # 10 languages: en, zh-Hant, hi, es, fr, ar, bn, pt, ru, ur
├── templates.json          # 10-language template library (music + sfx; prompts stay English)
├── index.html              # zh-Hant deep-dive tutorial page
├── prompts/prompt_library.md                     # prompt cheat sheet
└── assets/
    ├── audio/              # locally generated sample clips
    └── screenshots/        # README screenshots (en / zh-Hant)
```
