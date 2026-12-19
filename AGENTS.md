# AGENTS.md — agent install & operate guide

Machine-oriented bootstrap guide for this repo (SA3 template-first Gradio UI). Written for AI agents performing unattended installation. Every claim here was verified against the upstream repo or this machine on 2026-12-06 — see `docs/REPORT-continue-and-installer-audit-2026-12-06.md` for evidence.

## 1. What you are installing

A Gradio web UI (`ui/sa3_template_ui.py`) that shells out to a **separately installed** Stable Audio 3 runtime. This repo contains no model code and no weights. The UI **requires Gradio >= 6** — on Gradio 5 it boots but audio players silently 404 (`/gradio_api/file=` URLs).

## 2. Platform decision tree

```
macOS arm64  → optimized/mlx       (Metal GPU)   — verified working
Linux+nvidia → upstream pytorch    (CUDA)        — viable after the fix below
Windows+nvidia → upstream pytorch  (CUDA)        — VERIFIED 2026-12-07: RTX 4080
 Laptop, torch 2.7.1+cu126, real generation OK
anything else → optimized/tflite   (CPU)         — viable by inspection
```

### Windows options matrix (researched 2026-12-06)

| Route | Accelerator | Status | Wired into this UI? |
|---|---|---|---|
| tflite CPU (official) | CPU/XNNPACK | native Windows x64, py 3.10–3.13 wheels | ✅ yes |
| pytorch CUDA (official) | NVIDIA | ✅ verified end-to-end 2026-12-07 | ✅ yes |
| ComfyUI | NVIDIA (PyTorch) | community mainline — `Comfy-Org/stable-audio-3` repack has ~6× the downloads of the official repo | no — separate ecosystem |
| SeasonAudio (.NET/ONNX) | CPU / **DirectML** / CUDA | ❌ tested 2026-12-07 on i9-13900H: broken — small-* decoder latent-length bug, medium DiT external-data rejected by ORT (see `docs/REPORT-onnx-cpu-2026-12-07.md`) | no — .NET lib, needs a host |
| HOT-Step-CPP (GGUF/ONNX, C++) | CUDA/Vulkan/CPU | author measured GGUF faster + smaller than ONNX/TRT (5.8 vs 10.9 GB); it is a post-processing app, not a tool | no |
| tensorRT (official) | NVIDIA | upstream runtime is Linux-only | no |

Key facts: official ONNX weights DO exist in `stabilityai/stable-audio-3-optimized/onnx/` (23.5 GB, incl. fp8lin) but ship as **tensorRT build feedstock** — there is no official ONNX-Runtime inference implementation, "ONNX version" is half a product. **Windows-on-ARM is a vacuum**: tflite ships x64 wheels only and no other official route applies.

**Hugging Face auth is only needed for the pytorch route.** Facts verified 2026-12-06:

- `stabilityai/stable-audio-3-optimized` (weights for mlx/tflite) — **NOT gated**, anonymous download works
- `stabilityai/stable-audio-3-medium` / `-small-music` (pytorch route) — **gated: auto**; user must click "Agree" on the HF page, then auth via `HF_TOKEN` env var or `uvx --from huggingface_hub hf auth login`

## 3. Install

### macOS arm64 (the verified path)

```bash
./install.sh    # clones upstream to ~/stable-audio-3, runs optimized/mlx/install.sh, writes .sa3-ui.env
./run.sh        # serves http://127.0.0.1:7860
```

Non-interactive-safety notes for agents:

- `install.sh` passes `-y` to the upstream installer (answers its uv prompt); the bundle "picker" is **non-blocking** — without `--download` it prints a note and weights auto-download on first generation instead.
- Upstream venv is created with `uv venv --seed`, so `pip` exists inside it (the UI's step 5 depends on this).
- To pre-download weights instead of first-use download (~8 GB): after install, run
  `cd ~/stable-audio-3/optimized/mlx && ./install.sh --python 3.11 -y --download medium,sm-music,sm-sfx`

### Linux + NVIDIA GPU

```bash
git clone https://github.com/Stability-AI/stable-audio-3.git ~/stable-audio-3
cd ~/stable-audio-3 && uv sync --extra ui     # cu126 torch is the default on linux x86_64
```

then write `.sa3-ui.env` pointing at the repo root (see §5).

**Never pass `--torch-backend` to `uv sync` — the flag does not exist there** (it belongs to `uv pip install`); it hard-errors. This repo's installers used to do exactly that and the GPU route never once ran. Already fixed in `install.sh`/`install.ps1` — do not reintroduce.

### Windows

`.\install.ps1` handles both routes. GPU-route caveats the agent must know:

- PyPI's Windows torch wheel is **CPU-only** (216 MB vs 821 MB on Linux). `install.ps1` reinstalls torch/torchaudio from `https://download.pytorch.org/whl/cu126` after `uv sync` — without that step the "GPU route" is a CPU route.
- A later plain `uv sync` **reverts** torch to the CPU wheel; the cu126 reinstall must be re-applied.
- torch version pins (`==2.7.1`) must track upstream `pyproject.toml` — check for drift if upstream bumped.
- **Verified end-to-end 2026-12-07** (Win11, RTX 4080 Laptop 12GB, driver 621.47): `torch.cuda.is_available()=True`, real `small-music` generation via `stable_audio_3/cli.py` produced a valid WAV in ~3s on GPU; UI boots on :7860. The tflite CPU route also passed the full Playwright suite (9/9) on the same machine.
- HF gate lesson: `hf auth whoami` succeeding does NOT prove repo access — all three `stable-audio-3-*` repos are `gated:auto` and 403 until the account clicks "Agree" on each repo page. Verify with an actual `hf_hub_download`, not the API metadata.

### TFLite (CPU fallback, all platforms)

`optimized/tflite/install.sh` (POSIX) and `install.bat` (Windows) both exist upstream; the repo installers invoke them. Nothing agent-specific beyond the above.

## 4. Runtime resolution (how the UI finds SA3)

Order: `SA3_REPO`/`SA3_PYTHON` env ← `.sa3-ui.env` sourced by run scripts → `settings.json` `sa3_repo` → `~/stable-audio-3/optimized/<mlx|tflite>` platform default. A valid runtime dir either directly contains `scripts/sa3_mlx.py` or `scripts/sa3_tflite.py` (optimized), or is the upstream repo root with `stable_audio_3/cli.py` (pytorch). `.sa3-ui.env` format:

```
SA3_REPO=/path/to/stable-audio-3/optimized/mlx
SA3_PYTHON=/path/to/stable-audio-3/optimized/mlx/.venv/bin/python
```

## 5. Verify the install (do all three)

```bash
# 1. boot check — server responds
./run.sh &  sleep 8;  curl -sf -o /dev/null -w "%{http_code}\n" http://127.0.0.1:7860   # expect 200

# 2. real generation smoke test (bypasses the UI, proves weights+runtime)
cd ~/stable-audio-3/optimized/mlx
.venv/bin/python scripts/sa3_mlx.py --prompt "test tone" --dit sm-music --decoder same-s \
  --seconds 3 --steps 8 --seed 1 --out /tmp/sa3_smoke.wav   # expect exit 0, wav exists
# (--dit choices are sm-music / sm-sfx / medium — the help text says "small" loosely)

# 3. full UI E2E (boots isolated instance, real generations, 10 tests)
cd <this repo> && npm install && npx playwright install chromium && npm test   # expect "10 passed"
```

E2E runtime resolution order for tests: `SA3_REPO`/`SA3_PYTHON` env → repo `settings.json` → `~/stable-audio-3/optimized/mlx`. Tests use an isolated `SA3_DATA_DIR` in /tmp — they never touch real `output/`. Tests are order-dependent (`boot → continue → generate → visual`, alphabetical, single worker) and the generation specs assume zh-Hant is the default UI language of a fresh data dir.

## 6. Traps already stepped on — do not repeat

- `uv sync --torch-backend` → hard error (see §3).
- Windows PyPI torch = CPU-only (see §3).
- `gradio>=6` is mandatory; `<6` degrades audio playback silently.
- inpaint range must satisfy `0 <= start < end <= seconds`; init audio is trimmed/zero-padded to `--seconds` on the mlx backend.
- σ (`--init-noise-level`) is spec'd 0.0–1.0 on the pytorch backend; the UI slider allows up to 2.0 for the optimized runtimes.
- `run.bat` parsing: `.sa3-ui.env` must stay LF-only or be CR-stripped (run.bat already strips; do not "fix" the file to CRLF).
- Backend probe: a directory containing only `optimized/` (a partial clone) is still a valid runtime for the UI — don't "repair" it by recloning.
- On Windows WDDM laptops `nvidia-smi` reports `0 MiB / 0%` even while PyTorch CUDA is actively computing — it cannot see WDDM compute apps. Verify GPU use via torch (`torch.cuda.is_available()`, tensor `.device`) or Windows `\GPU Engine(*)\Utilization Percentage` counters, never nvidia-smi alone.
- pytorch `cli.py` runs one process per output file — each seed pays full model-load + T5-encode cost again (~2 min/seed for medium on RTX 4080 Laptop; the 8-step DiT sampling itself is only ~2 s). Perceived "slow CUDA" is reload overhead, not compute.
- Gradio 6 radio groups in lazily-mounted tabs can settle to first-choice during hydration races and emit spurious events carrying that wrong value — wiring settings persistence to `.change` (or even `.input`, which is not user-gesture-only for radios) lets mere page loads overwrite settings.json. Settings controls in this UI are **Dropdowns + `.input`** for exactly this reason; do not convert them back to Radio, and keep the anti-corruption spec (`tests/e2e/settings.spec.mjs`) green.
- Generation subprocess output must go to a **file**, never an undrained PIPE — the child deadlocks at the 64k pipe buffer. The archive `run_<i>.log` files double as the live-progress source.

## 7. Data layout

```
output/archive/<epoch>_<slug>/   # per-generation: wavs + prompt.txt + meta.json + input.<ext> copy
output/history.jsonl             # one record per generation (template/params/seeds/files)
settings.json                    # theme/mode/language/sa3_repo — gitignored, per-machine
SA3_DATA_DIR                     # env var relocating all of the above (tests, portable installs)
```

## 8. MCP server (`sa3-mcp`)

`ui/sa3_mcp.py` is a standalone stdio MCP server for agent harnesses. It does
NOT import Gradio (system `python3` is enough) and shares everything with the
UI through `ui/sa3_core.py`. Protocol: newline-delimited JSON-RPC 2.0 on
stdin/stdout; stdout is protocol-only, logs go to stderr.

Mount (omp / Claude Code style, stdio):

```json
{"mcpServers": {"sa3": {"type": "stdio", "command": "python3",
  "args": ["/abs/path/to/sa3-medium/ui/sa3_mcp.py"], "enabled": true, "timeout": 60000}}}
```

Tools (aligned with the macOS app's `sa3-mcp` where this repo can back them):
`sa3_templates_list`, `sa3_generate_submit`, `sa3_batch_submit`,
`sa3_job_status`, `sa3_queue_status`, `sa3_job_cancel`, `sa3_job_retry`,
`sa3_library_list`, `sa3_library_import`, `sa3_library_save`, `sa3_export`.
Not ported: `sa3_weights_status`, `sa3_download_weights` (weights belong to
the external runtime) and `sa3_cloud_status` (no cloud backend). Full
reference: `docs/MCP.md`.

Configuration: `--out-dir`/`SA3_MCP_OUT_DIR` (default `output/mcp`),
`--queue-dir`/`SA3_QUEUE_DIR` (persisted `generation-queue.json`),
`SA3_LIBRARY_DIR` (default `output/library`), `SA3_TEMPLATES_JSON`,
`SA3_REPO`/`SA3_PYTHON`, and the test seam
`--fake-generate`/`SA3_MCP_FAKE_GENERATE=1` (silent WAVs, no runtime).

Verify:

```bash
npm run test:mcp    # python3 -m unittest discover -s tests/mcp -v
```
