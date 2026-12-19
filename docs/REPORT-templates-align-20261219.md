# Self-report — template library aligned with sa3gen-mlx

Date: 2026-12-19. Repo: `sa3-medium` (`felix/sa3-gen-web`). Branch: `main`.

## 1. Goal

`../swift-mlx-sa3-medium` (the macOS/MLX app) now carries the consolidated
template catalog: it was expanded to 71 entries with facet metadata and 21
locales in `960f2f9` (`docs/REPORT-templates-l10n-20261217.md` there), and it
had already cherry-picked this repo's original 16 music templates and 10
languages. This change pulls that catalog back into the Gradio web UI and
ships it.

## 2. Changes

### `templates.json`

- 37 → **72 entries**: **39 music + 33 sfx** (was 17 + 20).
- The 71 entries of `Sources/SA3App/Resources/Templates.json` were ported
  verbatim except for locale filtering:
  - `label` / `hint` keep exactly the **10 locales this UI ships**
    (`ui/locales/`: `en zh-Hant hi es fr ar bn pt ru ur`); the 11
    Swift-only locales (`zh-Hans id de ja ko mr vi te tr sw ha`) are
    dropped until the UI ships them.
  - Facet keys (`category`, `mood`, `genre`, `bpm`, `loop`, `vocals`) are
    kept even though this UI does not read them yet: they are shared
    catalog metadata, and dropping them would fork the file.
  - Swift entries carry no `negative` field; `apply_template` reads it via
    `.get("negative", "")`, so behavior is unchanged (all old values were
    empty strings anyway).
- The sfx `custom` starter (5 s) is retained from the old file and placed
  first: the sfx tab builds `gr.Dropdown(..., value="custom")`
  (`ui/sa3_template_ui.py:966`) and its initial hint comes from
  `TEMPLATES[kind][0]`, so both need `custom` at index 0. Without it Gradio
  warns that the value is not among the choices (observed in the first e2e
  run; gone after the fix).
- Legacy sfx ids are superseded by the Swift `sfx-*` scheme
  (`ocean` → `sfx-ocean`, `bird` → `sfx-birds`, `laser` → `sfx-sci-fi-laser`,
  `ui-beep`/`mouse-click` → `sfx-ui-click`, `explosion` → `sfx-impact-boom`,
  …). The Swift catalog covers 32 sfx; a few old sounds with no direct
  equivalent (`campfire`, `water-pour`, `dog-bark`, `phone-ring`, `wind`)
  are no longer offered.

### `CHANGELOG.md`

- New `Changed` entry under `[Unreleased]`.

## 3. Verification

| Check | Result |
|---|---|
| JSON schema/range assertions (jq): unique ids per section, 10 non-empty locales per `label`/`hint`, `seconds` integer 3-120, `steps` 1-16, `cfg` 0-10, non-empty prompt except `custom` | pass |
| Parity diff vs the Swift catalog (ids + `prompt`/`seconds`/`steps`/`cfg`, all non-label fields) | identical for all 71 entries; only `sfx:custom` added |
| Playwright e2e, full order-dependent suite (`npm test`, real generations on the local MLX runtime) | **12 passed** (2 boot, 1 continue/a2a+inpaint, 3 generate/history/library, 2 i18n, 1 settings, 3 visual), 33.8 s |
| Independent self-review subagent on the diff | no P0/P1/P2; one P3 (CHANGELOG counts said 32 sfx and "every entry" had facets) — fixed |

Runtime for e2e: `sa3_repo` from `settings.json`
(`/Users/fl/projets/ace-step/bench/sa3_repo/optimized/mlx`), isolated
`SA3_DATA_DIR` in `/tmp`, nothing written to real `output/`.

## 4. Known limits

- Existing history records that reference a retired sfx id will fall back
  to `custom` / show the raw id (`tpl_label_by_id`), since the old ids no
  longer exist.
- Facet metadata is inert in this UI until a filter/search surface reads it.
- The 11 Swift-only locales stay out until corresponding
  `ui/locales/<lang>.json` files exist.

## 5. Files

- `templates.json`
- `CHANGELOG.md`
- `docs/REPORT-templates-align-20261219.md` (this report)
