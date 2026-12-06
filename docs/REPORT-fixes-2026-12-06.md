# Fix Report — workspace review findings — 2026-12-06

Goal: fix every actionable finding from `docs/REVIEW-workspace-2026-12-06.md`, verify with the real E2E suite, no regressions.

**Result: all 10 findings resolved or documented; 8/8 Playwright tests green (10.1s, incl. real 3-file MLX generation through the UI).**

## Changes

### Moderate findings

1. **Gradio version pinning** — `requirements.txt` → `gradio>=6`; `install.sh` → `pip install -q "gradio>=6" pillow soundfile` (quoted against globbing). The app hard-depends on Gradio 6 (`/gradio_api/file=` player URLs, no `Blocks(css=...)`); a Gradio 5 resolve no longer silently breaks playback.
2. **`MODE_APPLY_JS` string surgery removed** — shared body extracted to `MODE_BODY_JS`; `MODE_APPLY_JS` and the boot-wiring JS both compose from it. Byte-identical output verified by string comparison, but no longer dependent on literal prefix/suffix lengths.
3. **Portable `playwright.config.mjs`** — runtime resolution order: `SA3_REPO`/`SA3_PYTHON` env → repo `settings.json` `sa3_repo` key (python derived as `.venv/bin/python`, `.venv/Scripts/python.exe` on win32) → `~/stable-audio-3/optimized/mlx` if present. Missing runtime now warns loudly and still boots the UI (boot/visual tests pass; generation test fails with a clear cause) instead of depending on one machine's hardcoded paths. Test-ordering and zh-Hant-default coupling documented in a header comment.

### Minor findings

4. **`run.sh` platform-aware fallback** — Darwin/arm64 defaults to `optimized/mlx` (mirroring install.sh), everything else `optimized/tflite`; only fires when neither `.sa3-ui.env` nor env vars provide `SA3_REPO`.
5. **"Continue" restores batch count** — `load_detail` now returns `batch_count` from the record (clamped 1..8) instead of hardcoded 1. Reference audio / inpaint range remain unrestorable by design — documented as a **known limitation** in README (en + zh-Hant) rather than fixed: the continue panel has no reference-audio input at all, adding one is a feature, not a fix.
6. **Server-global language documented** — one-line comment at `change_language`: single-user local app, one active language at a time.
7. **History filters survive generation** — the generate buttons and the continue-panel regenerate button now take the history filter row as inputs and recompute all history outputs (table, dropdown, state) through `apply_filters`. Active filters no longer silently reset.
8. **E2E coupling documented** — order-dependency (boot → generate → visual, single worker, shared server) and the zh-Hant fresh-data-dir assumption are now in the config header; README gained a Development section with exact test-run instructions.
9. **Zip collisions fixed** — arcname is now `<archive-dir>/<filename>`, so same-named files from different batches no longer overwrite each other.
10. **Nits cleaned** — `_filter_row()` unused param dropped; `record_choices` computed once in `refresh_history_filters`.

### Self-improvement round (2 items, both P2, found during integration review)

- **A. `delete_files` ignored history filters** (surfaced by subagent A, pre-existing): deleting from Library refreshed the history tab unfiltered. Now takes the history filter row as inputs and honors it; library outputs keep using library filters.
- **B. Dead computation in `generate()`** — after fix 7, callers recomputed history outputs themselves but `generate()` still computed its own unfiltered history table/dropdown via the `refresh` lambda and returned them to be ignored. `generate()` now returns a 5-tuple `(players, files, status, log, library_update)` with a comment explaining the contract: history outputs are the caller's job because only callers know the active filters. Net-negative lines, one less redundant `read_history()` per generation.

## Verification evidence

| Check | Result |
|---|---|
| `python3 -m py_compile ui/sa3_template_ui.py` | exit 0 |
| `bash -n run.sh install.sh` | pass |
| `node -e "import('./playwright.config.mjs')"` | `config ok` |
| Arity audit (AST + manual) | generate-btn 17 inputs↔17 params, regen 16↔16, delete_files 9↔9, load_detail 13↔13 outputs |
| `run.sh` runtime resolution on Darwin/arm64 | resolves to `mlx` ✓ |
| playwright.config resolution on this machine | resolves settings.json path, no hardcoded user paths left ✓ |
| **Playwright E2E (final code)** | **8/8 passed, 10.1s** — boot/layout ×2, real batch generation of 3 playable wavs (2.8s on MLX), history row + seed detail, library batch-delete cleanup, croq-matcha theme persistence across reload, bidirectional language switch with zero stale labels, dark mode |

Note: the E2E run exercises the generate button (new 17-input wiring) and library delete (new 9-input wiring) end-to-end. The continue-panel regenerate path (`regen`, 16-input) is not covered by an automated test — verified by arity/order inspection only; its wiring pattern is identical to the generate button's, which is covered.

## Limitations / not fixed (deliberate)

- **Reference audio / inpaint continuation** — documented limitation, would be a feature (new UI inputs in the continue panel).
- **`output/archive/test_player/test.wav`** (1.7 MB) — dev leftover in the real output dir; not deleted because deleting user data requires explicit confirmation. Safe to remove manually.
- **`mock/` screenshots** — dev scaffolding kept intentionally as design reference.
- **Windows test harness** — webServer command uses POSIX env-prefix syntax (`VAR=value cmd`); portable-config work was POSIX-only, same as before.

## Follow-ups (optional)

- Consider an automated test for the continue/regenerate path.
- If multi-user access ever matters, language needs per-session state.
