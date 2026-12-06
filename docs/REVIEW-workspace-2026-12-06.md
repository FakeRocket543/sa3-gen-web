# Workspace Review — 2026-12-06

Review of the sa3-medium workspace (SA3 template-first Gradio UI). Verdict: ship-quality for a local personal tool; findings below ranked by severity. Fix status tracked in `docs/REPORT-fixes-2026-12-06.md`.

## Moderate

| # | Finding | Location |
|---|---------|----------|
| 1 | `requirements.txt` says `gradio>=5.0` and install.sh installs unpinned `gradio`, but the app hard-depends on Gradio 6 (players use `/gradio_api/file=` URLs; `Blocks(css=...)` was dropped in 6). A Gradio 5 install silently breaks audio playback. | requirements.txt, install.sh, ui/sa3_template_ui.py:457 |
| 2 | `MODE_APPLY_JS` body is reverse-engineered by string slicing (`len('(m) => {')` …) in the boot wiring — any formatting edit to the constant silently corrupts boot-time JS. | ui/sa3_template_ui.py:~1302 |
| 3 | `playwright.config.mjs` hardcodes user-specific paths (`~/projets/ace-step/bench/sa3_repo/...`) — tests can't run anywhere else. | playwright.config.mjs:22-26 |

## Minor

| # | Finding | Location |
|---|---------|----------|
| 4 | `run.sh` falls back to `optimized/tflite` even on Apple Silicon, contradicting install.sh which picks `mlx` on arm64. | run.sh:11 |
| 5 | "Continue" from History doesn't fully continue: batch count is hardcoded to 1 despite `batch_count` being recorded; reference audio / inpaint range are dropped — audio-to-audio and inpaint generations can't actually be continued. | ui/sa3_template_ui.py load_detail, regen |
| 6 | UI language is server-global module state — multi-browser concurrency would race. Acceptable by design (single-user local app) but undocumented. | ui/i18n.py |
| 7 | Active history filters are silently reset when a generation completes (`read_history()` unfiltered overwrites `h_filtered_state`). | ui/sa3_template_ui.py make_gen_fn, regen |
| 8 | E2E language coupling is fragile: generate.spec relies on zh-Hant being the fresh-data-dir default, and correctness depends on alphabetical file ordering (boot → generate → visual) since visual.spec mutates shared server language. | tests/e2e/* |
| 9 | `make_zip` uses bare `arcname=p.name` — same-named files from different archive dirs overwrite each other in the zip. | ui/sa3_template_ui.py:808 |
| 10 | Cleanup nits: `_filter_row(state_key)` param unused; `record_choices(recs)` called 3× in `refresh_history_filters`; leftover `output/archive/test_player/test.wav` (1.7 MB) dev artifact; `mock/` holds ~9 committed PNG screenshots of dev scaffolding. | various |

## Strengths noted

- Path-containment guards (`_safe_output_path`) before delete/zip/preview; HTML escaping throughout generated markup.
- Careful license-stack documentation (MIT repo vs. Stability Community License vs. Gemma terms).
- Real E2E suite: actual 3-file generation through the UI, history verification, batch-delete cleanup, isolated `SA3_DATA_DIR`.
- Locale parity verified: en/zh-Hant both exactly 86 keys, no drift.
- Defensive details: CR-stripping env sourcing, crash-proof templates.json loading, input clamping.
