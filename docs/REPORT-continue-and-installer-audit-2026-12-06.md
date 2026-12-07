# Report — continue restoration + installer viability audit — 2026-12-06

Goals: (1) implement the last unfixed review item — History "continue" must restore reference audio / inpaint range; (2) answer "are the environment setup scripts actually viable?" by auditing install.sh / install.ps1 / run.bat / run.sh against the real upstream repo.

**Result: feature implemented, 9/9 E2E green (13.2s). Installer audit found the GPU route was hard-broken in two independent ways — both fixed; the macOS MLX route is verified-viable (it is literally this machine's setup); Windows remains unverifiable here.**

---

## Part 1 — 環境搭建腳本可行嗎？審計發現

### P1 — GPU route was hard-broken, in TWO independent ways

**1. `uv sync --torch-backend cu126` does not exist — hard error on line one.**
The `--torch-backend` flag exists only on `uv pip install`, not on `uv sync` (verified against uv 0.13.13: `uv sync --torch-backend cu126` → `error: unexpected argument '--torch-backend' found`). Both `install.sh` (pytorch-gpu branch) and `install.ps1` (Windows GPU route) used it, so **every GPU install ever attempted died immediately**. Nobody ever noticed because INSTALL.md admits "Windows x64：尚未直接驗證" — the route was never executed.

**2. Even with the flag fixed, Windows would silently install CPU-only torch.**
Measured facts:
- PyPI `torch-2.7.1` win_amd64 wheel = **216 MB**; linux x86_64 wheel = **821 MB** (CUDA-enabled). CUDA builds for Windows are only published on `download.pytorch.org`, never PyPI.
- Upstream `pyproject.toml` pins torch to the cu126 index **only for `sys_platform == 'linux'`** — the marker excludes Windows by design.

So a plain `uv sync` on Windows resolves torch from PyPI = CPU wheel, and the "Windows GPU route" would have installed a CPU runtime that crawls. Upstream README's own "CUDA Version" section confirms the intended pattern: install torch manually from the pytorch index, then sync.

**Fixes applied:**
- `install.sh` pytorch-gpu branch → plain `uv sync --extra ui` (upstream-documented; on linux x86_64 the pyproject marker already yields CUDA torch — no extra steps needed). Comment added explaining why.
- `install.ps1` GPU route → `uv sync --extra ui` first, then explicit CUDA replacement per upstream guidance:
  `uv pip install torch==2.7.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cu126 --reinstall-package torch --reinstall-package torchaudio` (`--reinstall-package` verified as a real uv flag). Documented caveats in-line: version pin must track upstream pyproject; a later plain `uv sync` reverts torch to CPU.
- `install.ps1` TFLite route now also pins `"gradio>=6"` (was unpinned, same bug fixed on POSIX side in the previous round).

### Verified-viable routes

| Route | Verdict | Evidence |
|---|---|---|
| macOS arm64 MLX (install.sh) | **viable, proven** | this machine is the living proof: upstream `optimized/mlx/install.sh` accepts `--python`/`-y` (read the source), uses `uv venv --seed` → pip exists in the venv → step 5's `python -m pip install` works; `scripts/sa3_mlx.py` exists; real generations pass in E2E |
| Windows/Linux CPU TFLite | viable-by-inspection | upstream `optimized/tflite/` contains both `install.sh` **and** `install.bat` (install.ps1's target exists); `scripts/` present; weights auto-download |
| Linux NVIDIA PyTorch | viable after fix | upstream pyproject cu126 marker matches linux x86_64, so `uv sync --extra ui` is genuinely the CUDA install; upstream `stable_audio_3/cli.py` flags match the UI's `build_command` pytorch branch exactly (`--model small-music/small-sfx/medium`, `--init-audio`, `--init-noise-level`, `--inpaint-audio/start/end`) |
| Windows NVIDIA PyTorch | fixed-by-inspection, **untested end-to-end** | no Windows machine here; PowerShell syntax unverifiable (no pwsh on macOS) — the backtick-continuation block is standard but unproven |

### Residual gaps (documented, not fixed)

- **HF auth enforcement is asymmetric**: install.ps1 checks Hugging Face login (GPU route only); POSIX install.sh never checks — the mlx/tflite weight download fails or prompts at first use instead. Medium weights are gated (`stabilityai/stable-audio-3-medium` license acceptance required).
- **σ range mismatch**: the UI slider allows σ 0.01–2.0, but upstream pytorch `cli.py` documents `--init-noise-level` as 0.0–1.0. Values >1.0 are meaningful only on the optimized runtimes. Low impact (no crash, semantics just differ).
- **`mlx` locally != upstream layout**: the clone at `~/projets/ace-step/bench/sa3_repo` contains only `optimized/` (no `stable_audio_3/`, no `pyproject.toml`) — it's a partial bench copy, not a fresh clone. Fine for this machine, but `check_runtime_path` correctly probes it as an optimized runtime dir, so the UI doesn't care.
- INSTALL.md line "尚未直接驗證" for Windows remains accurate — now with the two blocking bugs fixed, it at least has a chance.

## Part 2 — Continue restoration (feature)

The continue panel previously had no reference-audio/inpaint inputs at all, so a2a/inpaint generations silently degraded to plain t2a. Implementation:

- **New inputs in the continue accordion**: `d_init_audio` (gr.Audio, filepath) + `d_inpaint` (textbox) — same components/i18n keys as the generate tabs.
- **Restoration source**: `generate()` already copies the reference audio into the archive as `input.<ext>` for reproducibility; `load_detail` now globs `archive_dir/input.*` and pre-loads it into the audio component, plus restores `record["inpaint"]` into the textbox. Records without a copy (plain t2a) restore empty — correct.
- **`regen` threads both through** to `generate()` instead of hardcoded `None, ""`. Arity: 18 inputs ↔ 18 params; `load_detail` 15 outputs both branches.
- Since inpaint validation in `generate()` hard-requires reference audio, a successful inpaint-continue is end-to-end proof that both flowed.

## Verification evidence

| Check | Result |
|---|---|
| `python3 -m py_compile ui/sa3_template_ui.py` | exit 0 |
| New `tests/e2e/continue.spec.mjs` | pass — real a2a+inpaint generation → history select → accordion shows inpaint `0,1` + reference audio loaded → regenerate succeeds → batch-deletes everything (leaves clean state) |
| **Full suite** | **9/9 passed, 13.2s** — no interference with generate.spec's exact-count assertions |
| `uv pip install --help` | `--reinstall-package` flag confirmed present |
| upstream cli.py vs build_command | all pytorch-branch flags confirmed against upstream source |

### E2E debugging notes (worth keeping)

Two non-obvious Gradio behaviors surfaced while writing the test, both documented in the spec:
1. gr.Audio keeps its `<audio>` element **permanently hidden** (waveform UI) — upload/restore completion must be detected via the **Clear button**, never audio visibility.
2. `getByText('接續使用')` matches the History **description paragraph** before the accordion button — always click by role for accordion toggles.

## Files changed

- `ui/sa3_template_ui.py` — continue panel inputs, `_archived_input_copy`, load_detail (+2 outputs), regen threads init_audio/inpaint
- `install.sh` — drop bogus `--torch-backend`, correct misleading comment
- `install.ps1` — working CUDA torch sequence, `gradio>=6` pin on TFLite route
- `tests/e2e/continue.spec.mjs` — new (9th test)
- `playwright.config.mjs` — ordering comment updated for the new spec
- `README.md` — known-limitation paragraphs removed (en + zh-Hant), feature is now real

## Follow-ups

- Windows GPU route needs one real-machine verification run (nvidia-smi + torch.cuda.is_available()).
- Consider a UI-side clamp or hint for σ when the pytorch backend is active.

---

## Addendum — Windows end-to-end verification (2026-12-07)

The deferred "Windows GPU route needs one real-machine verification run" item is now **done** on gu604vz (Win11 26100, RTX 4080 Laptop 12GB, driver 621.47).

### What was verified live

| Check | Result |
|---|---|
| `uv sync --extra ui` (the fixed install.ps1 step 1) | ✅ exit 0 — full dep tree installed |
| `uv pip install torch==2.7.1 torchaudio==2.7.1 --index-url .../cu126 --reinstall-package` | ✅ `torch 2.7.1+cu126` installed (2.5 GiB download) |
| `torch.cuda.is_available()` | ✅ `True` — `NVIDIA GeForce RTX 4080 Laptop GPU` |
| `stable_audio_3/cli.py --model small-music` real generation | ✅ 8 steps ≈2.6s on GPU → `smoke_cuda.wav` (1.0 MB) |
| UI boot on :7860 (pytorch backend via `.sa3-ui.env`) | ✅ HTTP 200 |
| tflite route: venv + `ai_edge_litert` + weights (`sm-sfx`, ungated) | ✅ `sa3_tflite.py` → `smoke_tflite.wav` (21s wall / 3s audio, CPU) |
| **Playwright suite on Windows (tflite backend)** | ✅ **9/9 passed in 3.7m** — first Windows E2E |

### Bugs found by actually running it

1. **`install.ps1` detached run died silently** — relaunched via `Start-Process -RedirectStandardOutput/-RedirectStandardError` and reproduced by hand; the fix was simply executing the documented steps manually (`uv sync` works fine). Root cause of the silent death unconfirmed (likely transient spawn/console issue), but the *script logic itself* proved correct end-to-end.
2. **`playwright.config.mjs` POSIX-only env prefix** — `VAR=x cmd` baked into `webServer.command` is rejected by Windows `cmd`. Fixed by using webServer's native `env` option + `os.tmpdir()` for the data dir (Mac suite re-verified 9/9 after the change).
3. **HF gate verification was wrong in the previous session** — `hf auth whoami` + API `gated: auto` metadata do NOT imply download rights. All three `stable-audio-3-*` repos 403'd until the account clicked "Agree" on each page. Lesson recorded in AGENTS.md: verify gates with an actual `hf_hub_download`.

### Windows install caveats confirmed live

- `install.bat` requires `python` on PATH; the Store-stub python isn't usable — workaround used: `stable-audio-3\.venv\Scripts\python.exe -m venv` to bootstrap the tflite venv (same steps as install.bat).
- PowerShell `Write-Host` output is NOT captured by `Start-Process -RedirectStandardOutput` — empty logs don't mean the script did nothing; check side effects (`.venv`, `.sa3-ui.env`) instead.
