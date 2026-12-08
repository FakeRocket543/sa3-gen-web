# UI/UX Pro-Max Review + Improvements — 2026-12-08

Scope: full behavioral + visual + code review of `ui/sa3_template_ui.py` on macOS
(Gradio 6.33.0, mlx runtime), with live browser-driven verification (bladebro)
and the Playwright suite as regression harness. Method note: subagent isolation
was unavailable in this environment (`no API providers`); all work was self-driven
with iterative Ralph-style review loops.

## Verdicts at a glance

| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | settings.json corruption on mere page load / tab visit | P0 data-loss | FIXED + regression test |
| 2 | Theme system: single-hue scales, fuchsia default, structural magenta leak | P1 design | FIXED (redesigned) |
| 3 | No generation progress feedback; multi-minute blocking silence | P1 UX | FIXED (live progress + cancel) |
| 4 | Dark mode: native audio players glaring white | P1 visual | FIXED |
| 5 | i18n gaps: English tabs in zh-Hant, player empty-state stuck, hardcoded Seed | P2 | FIXED |
| 6 | Seed number input editable but dead in random mode | P2 UX | FIXED |
| 7 | Batch delete one-click destructive, no confirm | P2 safety | FIXED |
| 8 | Jargon walls for non-technical users (steps/CFG/σ/decoder) | P2 copy | PARTIAL (plain-language hint added) |

## 1. P0 — settings corruption (the headline bug)

**Symptom (reproduced live):** opening the UI — no clicks — rewrote settings.json:
`theme` snapped to the first radio choice, `language` flipped. Observed values
before/after in the same session; mtime correlated with the Settings tab click.

**Mechanism:** Gradio 6 radio groups inside lazily-mounted tabs can settle to
first-choice during hydration races and emit spurious events carrying that wrong
value. The wiring used `.change`, which fires for *any* value mutation including
those client-side resets — so the noise was persisted straight into settings.json.
The race is intermittent: stress loops sometimes pass clean, which is exactly why
it survived.

**Fix (three layers):**
1. Settings controls converted Radio → Dropdown. A dropdown is a single-value
   control — no multi-input group dynamics, no reset-to-first failure mode. Even
   if a spurious event ever fired, it could only carry the correct value.
2. Persistence wiring uses `.input` (genuine user interaction) instead of `.change`.
3. Registry re-renders include full state (choices + value) for all three controls.

**Regression guard:** `tests/e2e/settings.spec.mjs` plants a non-first-choice
canary theme, then stress-loops reloads + fast tab visits ×3 and asserts the file
never moves. Passing.

**Lesson recorded in AGENTS.md** — this class of bug is invisible to static
inspection and to most test writes because it is timing-dependent.

## 2. Theme system redesign (user-driven: 「品紅不舒服，比 croq.date 少很多」)

Diagnosis: fuchsia was both the default AND baked into the launch base theme
(`gr.themes.Soft(primary_hue="fuchsia")`), so label chips and accents the
data-theme overrides don't reach stayed permanently magenta. Old themes were
single-hue 50–950 scales — flat compared to croq.date's multi-hue token families
(extracted live from croq.date CSS: `--primary 202 64 83`, `--primary-2 184 86 60`,
`--primary-tint`, `--accent 61 214 195`).

Redesign:
- **Dual-hue families**: every theme = primary base + shifted secondary base,
  scales derived. Secondary scale now actually emitted as `--secondary-*` vars
  (previously always the launch cyan regardless of theme).
- **Lineup**: croq-red (new default — IS the croq.date primary + terracotta),
  croq-honey, croq-matcha, croq-teal (Celadon/青瓷), croq-clay (new), ocean,
  sunset (last two desaturated a notch). **fuchsia and forest removed**;
  stale settings values fall back to croq-red automatically.
- Launch base hue aligned to the default family (red/orange) — kills the
  structural leak class.
- Theme preview in Settings now shows both scales per family.

## 3. Generation progress + cancel

Before: click Generate → total silence for minutes (medium: ~2 min/seed on CUDA,
mostly model reload). Now:

- `generate()` is a **generator**: polls each seed's subprocess every 2s and
  yields live status `⏳ 正在生成第 i/N 個（seed … · Xs）<live tail>`.
- The subprocess log goes to a file (`run_<i>.log` in the archive dir), not a
  pipe — pipes nobody drains deadlock the child at 64k, and the file doubles as
  the live progress source (tqdm `\r` fragments handled). Command line is
  appended *after* the run so pre-output tails never show the ugly cmd echo.
- **Progressive publish**: each finished seed's player+download appear
  immediately while later seeds still render.
- **Cancel button** (both Generate tabs and History-continue): Gradio `cancels=`
  closes the generator; the `finally` kills the in-flight subprocess.
  Verified deterministically (sleep-60 swap-in): child dead ≤1s after close.
  Partial batches are still written to history (they are real output).
- Ralph-loop catch: the first implementation recomputed history dropdowns every
  2s tick, which would reset user selections mid-browse — intermediate ticks now
  carry an `is_final` flag and touch only player/files/status/log; history and
  library refresh exactly once at the end.

## 4. Dark mode

- `body.dark { color-scheme: dark }` — native `<audio>` players now follow
  (verified via computed style `colorScheme: dark`); previously glaring white.
- Screenshot-audited: croq-teal theme propagates correctly into chips in dark
  mode, no magenta residue anywhere.

## 5/6/7. i18n + P2 batch

- zh-Hant tab labels actually translated (生成/歷程/音檔庫/設定 — were English);
  `library.title` aligned. Tests updated accordingly.
- `player.empty` registered in the i18n registry (was stuck in boot language).
- Hardcoded `label="Seed"` replaced with a locale key; seed Number input starts
  disabled and only enables in fixed mode (dead input invite removed).
- Advanced accordion gained a plain-language hint line about steps/CFG/σ.
- Batch delete now passes through a `window.confirm` first; cancel swaps in a
  sentinel the server no-ops on (no undocumented js-abort reliance). E2E proof:
  Playwright auto-dismisses unhandled dialogs — deletion succeeding in the suite
  means the confirm dialog really fires.

## Verification matrix

| Check | Result |
|---|---|
| Playwright suite (boot/continue/generate/settings/visual) | **10/10 green** — incl. new anti-corruption spec |
| Live: page load + Settings-tab visits ×3 stress, probes armed | zero spurious persistence events; canary intact |
| Live: genuine dropdown selection persists + applies dataset.theme | ✅ |
| Live: per-seed progress tick visible mid-generation | ✅ `⏳ Generating 2/3 …` |
| Cancel kill mechanics | ✅ deterministic unit (sleep-60) |
| End-to-end generation through refactored generator | ✅ 2-file batch, players, history, archive logs |
| Dark mode computed colorScheme on `<audio>` | ✅ dark |

## Known limitations / future candidates (not blocking)

- Cancel mid-generation leaves the last progress line frozen — no explicit
  "cancelled" completion message (Gradio cancel kills the stream; finished seeds
  remain playable, partial batch is in history).
- `_tail_line` reads the child log while it is still open for writing — fine on
  POSIX; on Windows sharing modes may make the detail line empty (graceful
  degradation: seed/elapsed still show). Not yet verified on Windows.
- Template hint markdown does not re-translate on language switch until the
  template is re-picked (registry renders can't read other components' values).
- hf_note is still a technical wall of text; filters still need an Apply click;
  history record identification is timestamp+truncated-prompt only.
- Double-clicking Generate queues a second run (Gradio serializes per-event) —
  button is not disabled during generation.
