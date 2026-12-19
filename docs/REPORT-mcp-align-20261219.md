# Self-report — MCP alignment with sa3gen-mlx

Date: 2026-12-19. Repo: `sa3-medium` (`felix/sa3-gen-web`). Branch: `main`.

## 1. Goal and scope

The user asked to align this repo with `../swift-mlx-sa3-medium` where it
makes sense: templates for music generation (done in
`REPORT-templates-align-20261219.md`), MCP functionality and anything
else that can be aligned; **UI and framework are explicitly out of
scope**.

The macOS app ships a stdio MCP server (`sa3-mcp`, 14 tools, a serial
job queue persisted to `generation-queue.json`). This repo had no MCP
surface at all, so "align MCP" means adding one with the same tool names
and semantics wherever this app can back them.

## 2. What was built

### 2.1 Shared core (`ui/sa3_core.py`)

The non-Gradio half of `sa3_template_ui.py` moved into a new module:
paths, settings, runtime resolution, the template catalog, the history
store, `build_command`, `slugify`/`tail_line`, `prepare_archive`,
`library_entries`, and a new `SeedRun` subprocess runner (log-to-file,
poll, timeout, cancel). The UI imports it, and the MCP server uses it
without importing Gradio. `SA3_TEMPLATES_JSON` overrides the catalog path
(shared by both).

### 2.2 MCP server (`ui/sa3_mcp.py`)

Hand-rolled stdio MCP server (no SDK dependency): newline-delimited
JSON-RPC 2.0, the same protocol versions as the Swift server, tools only,
stdout carries protocol frames only.

Aligned tools (11 of 14): `sa3_templates_list`, `sa3_generate_submit`,
`sa3_batch_submit`, `sa3_job_status`, `sa3_queue_status`,
`sa3_job_cancel`, `sa3_job_retry`, `sa3_library_list`,
`sa3_library_import`, `sa3_library_save`, `sa3_export`.

Shared semantics with the Swift server: job ids returned immediately, one
job at a time (FIFO), the same persisted queue schema
(`SA3QueuedJob`: id/batch_id/prompt/out_path/seconds/steps/cfg/seed/
model/init audio/inpaint/state/stage/progress/error/variant fields/
ISO8601 timestamps), restart reconciliation (`running` → failed
"interrupted by restart", queued resubmitted with original ids), the same
model names (`medium`/`small-music`/`small-sfx`, mapped to the runtime's
`medium`/`sm-music`/`sm-sfx`), the same batch naming and seed derivation
(`(seed + i*7919) mod 2^31-1`), and the same parameter resolution
(explicit > template > constants 20/8/1.0, seed 42).

Differences forced by this stack, all documented in `docs/MCP.md`:

- `sa3_weights_status`, `sa3_download_weights`, `sa3_cloud_status` are
  **not ported**: weights belong to the external SA3 runtime and there is
  no cloud backend.
- No `precision`/`backend`/`confirmCost` arguments (no int8 packs, no
  cloud). `negative_prompt` is an extra the web runtime supports.
- Range validation uses the runtime's real bounds (seconds 3-120, steps
  1-16, cfg 0-10) instead of the Swift CLI's wider ones.
- Running jobs are actually killable (the subprocess is ours), while the
  observable contract stays the Swift one: `cancel requested`, failed.

### 2.3 Tests and docs

- `tests/mcp/test_sa3_mcp.py`: 21 unittest cases over the protocol, the
  tool surface, templates, fake generations, batch seeds/naming, queue
  persistence and counts, cancel/retry, restart reconciliation, library
  import/save/list, WAV range export, and a subprocess stdout-purity check.
- `npm run test:mcp` script, `docs/MCP.md` reference, README/AGENTS
  pointers, CHANGELOG entry.

## 3. Verification

| Check | Result |
|---|---|
| `npm run test:mcp` (21 tests, fake generation seam) | **21 passed** |
| Real generation through the MCP (`sa3_generate_submit` → `sa3_job_status` on the local MLX runtime) | **completed**, `out_path` WAV 529,244 bytes |
| Protocol smoke over a real subprocess (`initialize`, `tools/list`, unknown tool) | correct frames, 11 tools, logs only on stderr |
| Playwright e2e after the core extraction (`npm test`) | **12 passed** |
| `npm run test:mcp` after the review fixes (27 tests) | **27 passed** |
| Self-review pass (schema parity, lock discipline, path validation, dispatch hardening) | 4 issues found and fixed: persisted entries carried non-schema `total_steps`/null fields, a crashing tool could kill the server, batch payload typing, stale `t0`/call-site leftovers |
| Independent reviewer subagent on the full diff | 11 findings (5 P2, 6 P3), **all fixed**: export-onto-source guard, dotted `out_stem` path collapse, same-stem sidecar collisions, crash-loop on a queued entry without `out_path`, missing inter-process queue lock, unclamped export range, restored `created_at`, fractional-seconds inpaint mismatch, `count` schema/default mismatch, template-count doc, orphaned subprocess on stdin EOF |

## 4. Known limits

- Stage/progress are parsed from the runtime's log; the MLX runtime prints
  `[n/5]` stage markers but no per-step lines, so `step` stays unknown.
- MCP outputs go to `output/mcp` and are separate from the UI history;
  `sa3_library_save` imports one into the library (and the UI).
- The library in this app is history-derived, so imports/saves append a
  history record to make the file visible in the UI library tab.

## 5. Files

- `ui/sa3_core.py` (new), `ui/sa3_mcp.py` (new)
- `ui/sa3_template_ui.py` (rewired onto the core)
- `tests/mcp/test_sa3_mcp.py`, `docs/MCP.md`
- `README.md`, `README.zh-Hant.md`, `AGENTS.md`, `package.json`, `CHANGELOG.md`
