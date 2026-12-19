# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
this project has no tagged releases yet — entries are grouped by date
from the commit history (`git log`).

## [Unreleased]

### Changed
- **Template library aligned with the sa3gen-mlx app (2026-12-19)** —
  `templates.json` now carries the Swift app's consolidated catalog:
  `39` music + `33` sfx (up from 17 + 20; the Swift 71 entries plus the
  sfx `custom` starter the sfx tab's dropdown needs). Ported entries keep
  their 10 UI languages and carry the shared facet metadata (`category`,
  `mood`, `genre`, `bpm`, `loop`, `vocals`); legacy sfx ids were
  superseded by the `sfx-*` scheme (e.g. `ocean` → `sfx-ocean`,
  `bird` → `sfx-birds`).

### Fixed
- **MCP server review findings (2026-12-19)** — export onto the source file
  is guarded; a dotted `out_stem` no longer collapses every variant onto one
  path; library copies never inherit or overwrite a same-stem sidecar; an
  invalid queued entry fails instead of crashing startup in a loop; the
  queue dir is locked against a second server; restored jobs keep
  `created_at`; fractional seconds are truncated before inpaint validation;
  stdin EOF cancels the running job instead of orphaning its subprocess.

### Added
- **MCP server `sa3-mcp` (2026-12-19)** — `ui/sa3_mcp.py` exposes the
  template catalog, background generation (serial FIFO queue persisted to
  `generation-queue.json`), job status/cancel/retry, the audio library and
  export over stdio JSON-RPC, aligned with the sa3gen-mlx server where this
  repo can back it (weights and cloud tools are not ported). The non-Gradio
  core moved to `ui/sa3_core.py` so the UI and the server share it; tests:
  `npm run test:mcp`; reference: `docs/MCP.md`.
- **10-language UI (2026-12-14)** — eight new locales (`hi`, `es`, `fr`,
  `ar`, `bn`, `pt`, `ru`, `ur`) join `en` + `zh-Hant` (top languages by
  total speakers): 102 UI keys per locale with
  placeholder parity, theme/mode labels migrated from hardcoded en/zh
  dicts to `theme.*`/`mode.*` keys, and all 37 template labels+hints
  localized (prompts stay English — best model input). `language_names()`
  lists self-names for all 10; fallback chain unchanged (lang → en → key).
- **Open-source release prep (2026-12-14, `b7df60b`)** — `SECURITY.md`
  (no-auth localhost warning, abuse surface, disclosure channel) and
  `NOTICE` (license stack + sample-WAV provenance under Stability
  Community output terms); personal paths scrubbed from docs.

## 2026-12-08

### Fixed
- Settings corruption P0: Gradio 6 radio hydration races overwrote
  `settings.json`; settings controls switched to Dropdown + `.input`
  (`57dc81d`).
- Inputs hardened, atomic settings writes, kind-aware templates —
  external review triage (`a6ebaf4`).

### Added
- Live generation progress (subprocess log tail), theme redesign
  (`57dc81d`).

## 2026-12-07

### Added
- Windows GPU route (PyTorch CUDA) verified end-to-end on RTX 4080
  Laptop; Playwright config made cross-platform (`7d370c4`).
- Windows options matrix in `AGENTS.md`: tflite CPU / PyTorch CUDA /
  ComfyUI / SeasonAudio / HOT-Step-CPP / TensorRT (`735cef1`).

### Investigated
- ONNX-route field test (SeasonAudio broken: decoder latent-length bug,
  medium DiT external-data rejected) and retry with official ONNX
  weights (`8d74c8e`, `2227e5c`); verdicts in
  `docs/REPORT-onnx-cpu-2026-12-07.md`.

## 2026-12-06

### Fixed
- `gradio>=6` pin (Gradio 5 silently 404s audio), portable test config,
  filter-preserving History refresh (`7dc6dd7`).
- Reference audio + inpaint restored in History "continue"; hard-broken
  GPU install route fixed (`42bc9d2`).

### Added
- `AGENTS.md` — machine-oriented install/operate guide for unattended
  agents (`dcd37f0`).

## 2026-12-05

### Added
- Playwright E2E suite (boot / generate→history→library / continue /
  settings / visual) against an isolated data dir (`48876bb`).

### Fixed
- API-level input hardening: clamp seconds/seed, tolerate broken
  `templates.json`, pre-check init audio, CR-proof env sourcing
  (`d9e9f37`); unreadable `templates.json` warns on stderr (`4bda07b`).
- Localized Download labels, library empty state, dead i18n keys
  dropped (`626cdb3`).

## 2026-12-04 — initial release

### Added
- Template-first bilingual (en / zh-Hant) SA3 UI: Generate / History /
  Library / Settings, cross-platform installers (`install.sh`,
  `install.ps1`, `run.sh`, `run.bat`), prompt library, research
  tutorial page (`index.html`), sample WAVs (`8d12bab`, `96371d4`).
- Themes (croq palettes, light/dark/system), batch default 3, stale
  boot-state fix, Library checkbox label localized (`7586b50`, `a6cd301`,
  `51ed351`, `bcb6c7c`, `16c3d83`).

---

Untagged history: commits before 2026-12-04 originated the UI, i18n,
history/library, themes, and research docs (`344f461`).
