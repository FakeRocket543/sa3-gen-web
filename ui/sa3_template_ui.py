"""SA3 template web UI — Generate / History / Library / Settings.

Template-first Stable Audio 3 generator for non-technical users:
- Pick a template → describe what you need → press generate
- Templates carry recommended parameters; advanced settings stay collapsed
- Supports T2A, CFG, audio-to-audio and inpainting on both the MLX
  (Apple Silicon) and TFLite (CPU/Windows/Linux) runtimes of the
  upstream stable-audio-3 repo.

Launch:
  ./run.sh            (macOS / Linux, after install.sh)
  run.bat             (Windows, after install.ps1)

Configuration is resolved in this order:
  1. SA3_REPO / SA3_PYTHON environment variables (the run scripts set these)
  2. settings.json in the project root (writable from the Settings tab)
  3. ~/stable-audio-3/optimized/<mlx|tflite> platform default
"""

from __future__ import annotations

import html as html_mod
import json
import os
import platform
import random
import sys
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import gradio as gr

from i18n import t, set_language, get_language, available_languages, language_names, dir_for

PROJECT_ROOT = Path(__file__).resolve().parents[1]
# SA3_DATA_DIR relocates output/history/settings (tests and portable installs);
# templates.json always ships with the code.
PROJECT_ROOT = Path(os.environ.get("SA3_DATA_DIR", PROJECT_ROOT)).resolve()
OUTPUT_DIR = (PROJECT_ROOT / "output").resolve()
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
TEMPLATES_FILE = Path(__file__).resolve().parents[1] / "templates.json"
SETTINGS_FILE = PROJECT_ROOT / "settings.json"
HISTORY_FILE = OUTPUT_DIR / "history.jsonl"
ARCHIVE_ROOT = OUTPUT_DIR / "archive"

RUNTIME_SCRIPTS = ("sa3_mlx.py", "sa3_tflite.py")
PYTORCH_SCRIPT = "cli.py"

# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------


def load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def save_settings(patch: dict) -> None:
    data = load_settings()
    data.update(patch)
    # atomic write: a crash mid-write must not leave a truncated settings.json
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)


set_language(load_settings().get("language") or "zh-Hant")


# ---------------------------------------------------------------------------
# runtime resolution
# ---------------------------------------------------------------------------


def _venv_python(repo: Path) -> str | None:
    for cand in (repo / ".venv" / "bin" / "python", repo / ".venv" / "Scripts" / "python.exe"):
        if cand.exists():
            return str(cand)
    return None


# ---------------------------------------------------------------------------
# themes — own palettes, applied as CSS variable overrides scoped to
# body[data-theme=...]. Injected via a <style> tag in a hidden gr.HTML
# (gradio 6 dropped Blocks(css=...)); switching is instant via JS and
# persisted in settings.json.
# ---------------------------------------------------------------------------

def _hexmix(base: str, target: tuple, frac: float) -> str:
    b = tuple(int(base[i:i + 2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{round(c + (t - c) * frac):02x}" for c, t in zip(b, target))


def _make_scale(base: str) -> list[str]:
    """Derive an 11-stop 50..950 scale from a single 500-level base color."""
    white, black = (255, 255, 255), (0, 0, 0)
    light = {50: .90, 100: .78, 200: .62, 300: .44, 400: .24}
    dark = {600: .16, 700: .32, 800: .48, 900: .62, 950: .74}
    out = []
    for step in (50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950):
        if step == 500:
            out.append(base.lower())
        elif step < 500:
            out.append(_hexmix(base, white, light[step]))
        else:
            out.append(_hexmix(base, black, dark[step]))
    return out


# Dual-hue theme families: each theme carries a primary base plus a shifted
# secondary base (the croq.date pattern — primary × terracotta × tint × accent
# conversing instead of one flat hue everywhere). Scales are derived, so a
# theme is two hex values of hand-tuned intent.
def _theme(base, secondary):
    return {
        "scale": _make_scale(base),
        "secondary_scale": _make_scale(secondary),
    }


# Label text lives in locales as theme.<key> / mode.<key>; unset langs fall
# back to en via t(), so themes no longer need per-language dicts here.
THEMES = {
    # croq editorial family — muted, warm, sophisticated; croq-red IS the
    # croq.date primary (202 64 83) with its terracotta primary-2 (184 86 60).
    "croq-red": _theme("#ca4053", "#b8563c"),
    "croq-honey": _theme("#b16315", "#8a6d3b"),
    "croq-matcha": _theme("#4f824f", "#8a6d3b"),
    "croq-teal": _theme("#2f9e8f", "#3d7a8c"),
    "croq-clay": _theme("#b8563c", "#ca4053"),
    # brighter generic pair, desaturated one notch from the old tailwind scales
    "ocean": _theme("#2563eb", "#0891b2"),
    "sunset": _theme("#d97706", "#c2410c"),
}
DEFAULT_THEME = "croq-red"
_SCALE_STEPS = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950]


def current_theme() -> str:
    theme = load_settings().get("theme")
    return theme if theme in THEMES else DEFAULT_THEME


MODES = ("system", "light", "dark")
DEFAULT_MODE = "system"

# shared client-side applier: Gradio keys every brightness variable off
# body.dark, so toggling the class is the whole job. Explicit modes win over
# the system preference; "system" defers to it.
MODE_BODY_JS = (
    " const sysDark = window.matchMedia('(prefers-color-scheme: dark)').matches;"
    " document.body.classList.toggle('dark', m === 'dark' || (m !== 'light' && sysDark));"
)
MODE_APPLY_JS = "(m) => {" + MODE_BODY_JS + " return m; }"


def current_mode() -> str:
    mode = load_settings().get("mode")
    return mode if mode in MODES else DEFAULT_MODE


def mode_choices(lang: str | None = None) -> list[tuple[str, str]]:
    lang = lang or get_language()
    return [(t(f"mode.{key}", lang), key) for key in MODES]


def theme_css() -> str:
    # Gradio 6 defines --primary-* on :root and (specificity (0,2,0)) on
    # `:root .dark` — which matches <body class="dark"> directly. To win we
    # set data-theme on <html> and emit selectors with strictly higher
    # specificity at both levels.
    parts = []
    for key, spec in THEMES.items():
        decls = []
        for step, hexv in zip(_SCALE_STEPS, spec["scale"]):
            decls.append(f"--primary-{step}:{hexv}")
        for step, hexv in zip(_SCALE_STEPS, spec["secondary_scale"]):
            decls.append(f"--secondary-{step}:{hexv}")
        mid = spec["scale"][5]   # 500
        dark = spec["scale"][6]  # 600
        decls.append(f"--color-accent:{mid}")
        decls.append(f"--slider-color:{mid}")
        decls.append(f"--button-primary-background-fill:{mid}")
        decls.append(f"--button-primary-background-fill-hover:{dark}")
        body = ";".join(decls)
        parts.append(f'html[data-theme="{key}"], html[data-theme="{key}"] .dark{{{body}}}')
    # Native controls (especially the <audio> player) follow color-scheme;
    # without this they stay glaring white in dark mode.
    parts.append("body.dark{color-scheme:dark}")
    return "\n".join(parts)


def theme_choices(lang: str | None = None) -> list[tuple[str, str]]:
    lang = lang or get_language()
    return [(t(f"theme.{key}", lang), key) for key in THEMES]


def theme_preview_html(lang: str | None = None) -> str:
    chips_per = []
    for key, spec in THEMES.items():
        label = t(f"theme.{key}", lang)

        def chip(c):
            return (f'<div style="width:20px;height:20px;border-radius:6px;background:{c};'
                    f'border:1px solid rgba(127,127,127,.3)"></div>')

        primary = "".join(chip(c) for c in spec["scale"][3:9])
        secondary = "".join(chip(c) for c in spec["secondary_scale"][4:8])
        chips_per.append(
            f'<div style="display:flex;align-items:center;gap:6px;margin-bottom:6px">'
            f'<div style="min-width:82px;font-size:13px">{esc(label)}</div>{primary}'
            f'<div style="width:4px"></div>{secondary}</div>'
        )
    return "".join(chips_per)


def _probe_runtime_dir(repo: Path) -> dict | None:
    """Return runtime info if repo dir directly contains an inference script."""
    for script in RUNTIME_SCRIPTS:
        sp = repo / "scripts" / script
        if sp.exists():
            env_py = os.environ.get("SA3_PYTHON")
            py = None
            if env_py and Path(env_py).exists() and Path(env_py).is_relative_to(repo):
                py = env_py
            py = py or _venv_python(repo) or (env_py if env_py and Path(env_py).exists() else None)
            return {"repo": str(repo), "script": str(sp), "script_name": script, "python": py, "backend": "optimized"}
    # Upstream PyTorch / CUDA runtime (Windows GPU capable).
    sp = repo / "stable_audio_3" / PYTORCH_SCRIPT
    if sp.exists():
        env_py = os.environ.get("SA3_PYTHON")
        py = None
        if env_py and Path(env_py).exists() and Path(env_py).is_relative_to(repo):
            py = env_py
        venv_py = repo / ".venv" / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
        py = py or (str(venv_py) if venv_py.exists() else None) or (env_py if env_py and Path(env_py).exists() else None) or shutil.which("python") or shutil.which("python3")
        return {"repo": str(repo), "script": str(sp), "script_name": PYTORCH_SCRIPT, "python": py, "backend": "pytorch"}
    return None


def check_runtime_path(path: str | os.PathLike) -> dict | None:
    """Validate a user-supplied path as an SA3 runtime dir.

    Accepts either the runtime dir itself (optimized/mlx, optimized/tflite)
    or the upstream repo root (probes optimized/* subdirs).
    """
    if not path:
        return None
    repo = Path(path).expanduser()
    if not repo.is_dir():
        return None
    hit = _probe_runtime_dir(repo)
    if hit:
        return hit
    for sub in ("mlx", "tflite"):
        hit = _probe_runtime_dir(repo / "optimized" / sub)
        if hit:
            return hit
    # Upstream repo root may contain optimized/*; already covered above.
    return None


def resolve_runtime() -> dict | None:
    """First usable runtime from env, settings, then platform default."""
    candidates = []
    env_repo = os.environ.get("SA3_REPO")
    if env_repo:
        candidates.append(env_repo)
    settings_repo = load_settings().get("sa3_repo")
    if settings_repo:
        candidates.append(settings_repo)
    system = platform.system()
    machine = platform.machine()
    if system == "Darwin" and machine == "arm64":
        prefer, other = "mlx", "tflite"
    else:
        prefer, other = "tflite", "mlx"

    # Windows GPU path: prefer upstream PyTorch/CUDA when available.
    if system == "Windows":
        candidates.append(str(Path.home() / "stable-audio-3"))
    candidates.append(str(Path.home() / "stable-audio-3" / "optimized" / prefer))
    candidates.append(str(Path.home() / "stable-audio-3" / "optimized" / other))
    if system != "Windows":
        candidates.append(str(Path.home() / "stable-audio-3"))
    for cand in candidates:
        rt = check_runtime_path(cand)
        if rt:
            return rt
    return None


# ---------------------------------------------------------------------------
# templates
# ---------------------------------------------------------------------------


def load_templates() -> dict:
    # A broken templates.json must not take the whole app down: degrade to an
    # empty library instead of crashing at import time.
    try:
        raw = json.loads(TEMPLATES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        # Say so on stderr: a silent empty library is indistinguishable from
        # "no templates installed" during troubleshooting.
        print(f"WARNING: {TEMPLATES_FILE}: {exc} — continuing with no templates", file=sys.stderr)
        raw = {}
    return {"music": list(raw.get("music", [])), "sfx": list(raw.get("sfx", []))}


TEMPLATES = load_templates()
TEMPLATE_BY_ID = {}
TEMPLATE_BY_KIND_ID = {}
for _kind, _tpls in TEMPLATES.items():
    for _tpl in _tpls:
        TEMPLATE_BY_ID.setdefault(_tpl["id"], _tpl)
        TEMPLATE_BY_KIND_ID[(_kind, _tpl["id"])] = _tpl


def tpl_label(tpl: dict, lang: str | None = None) -> str:
    lang = lang or get_language()
    labels = tpl.get("label", {})
    return labels.get(lang) or labels.get("en") or tpl.get("id", "?")


def tpl_hint(tpl: dict, lang: str | None = None) -> str:
    lang = lang or get_language()
    hints = tpl.get("hint", {})
    return hints.get(lang) or hints.get("en") or ""


def tpl_label_by_id(tpl_id: str, lang: str | None = None) -> str:
    tpl = TEMPLATE_BY_ID.get(tpl_id)
    return tpl_label(tpl, lang) if tpl else (tpl_id or "—")


def template_choices(kind: str, lang: str | None = None) -> list[tuple[str, str]]:
    return [(tpl_label(tpl, lang), tpl["id"]) for tpl in TEMPLATES[kind]]


# ---------------------------------------------------------------------------
# i18n component registry — every translatable component registers a render
# function here; the language switcher re-renders all of them in one shot.
# ---------------------------------------------------------------------------

I18N_REGISTRY: list[tuple[gr.Component, object]] = []


def reg(comp, render):
    """render(lang) -> kwargs dict for gr.update."""
    I18N_REGISTRY.append((comp, render))
    return comp


def il(comp, key):
    return reg(comp, lambda lang, k=key: {"label": t(k, lang)})


def iv(comp, key):
    return reg(comp, lambda lang, k=key: {"value": t(k, lang)})


def ivl(comp, label_key=None, value_key=None, ph_key=None):
    def render(lang):
        d = {}
        if label_key:
            d["label"] = t(label_key, lang)
        if value_key:
            d["value"] = t(value_key, lang)
        if ph_key:
            d["placeholder"] = t(ph_key, lang)
        return d
    return reg(comp, render)


# ---------------------------------------------------------------------------
# history store
# ---------------------------------------------------------------------------


def read_history() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    rows = []
    with HISTORY_FILE.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


def append_history(record: dict) -> None:
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with HISTORY_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_history(rows: list[dict]) -> None:
    HISTORY_FILE.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# filters / rendering
# ---------------------------------------------------------------------------

ALL = "__all__"


def bucket_len(seconds) -> str:
    s = float(seconds or 0)
    if s <= 5:
        return "≤5s"
    if s <= 15:
        return "6–15s"
    if s <= 30:
        return "16–30s"
    return "＞30s"


LENGTH_BUCKETS = ["≤5s", "6–15s", "16–30s", "＞30s"]


def apply_filters(records, style, model, length, keyword):
    out = []
    kw = (keyword or "").strip().lower()
    for r in records:
        if style and style != ALL and r.get("template") != style:
            continue
        if model and model != ALL and r.get("model") != model:
            continue
        if length and length != ALL and bucket_len(r.get("seconds")) != length:
            continue
        if kw and kw not in (r.get("prompt") or "").lower() and not any(
            kw in Path(p).name.lower() for p in r.get("files", [])
        ):
            continue
        out.append(r)
    return out


def esc(x) -> str:
    return html_mod.escape(str(x or ""))


def _audio_player(path: str) -> str:
    name = esc(Path(path).name)
    url = "/gradio_api/file=" + esc(str(path))
    return (
        f'<div style="margin-bottom:10px">'
        f'<div style="font-size:12px;opacity:.7;margin-bottom:4px">{name}</div>'
        f'<audio controls preload="metadata" src="{url}" style="width:100%"></audio></div>'
    )


def players_html(files: list) -> str:
    return "".join(_audio_player(str(f)) for f in files)


def history_table_html(records=None, lang=None) -> str:
    lang = lang or get_language()
    if records is None:
        records = read_history()
    rows = list(reversed(records))  # newest first
    if not rows:
        return f'<div style="padding:16px;color:#888">{esc(t("history.empty", lang))}</div>'
    head = "".join(
        f"<th>{esc(t(k, lang))}</th>"
        for k in ("table.time", "table.prompt", "table.template", "table.model", "table.length", "table.files")
    )
    body = []
    for r in rows:
        prompt = esc((r.get("prompt") or "")[:60])
        body.append(
            "<tr>"
            f"<td>{esc(r.get('ts'))}</td>"
            f"<td>{prompt}</td>"
            f"<td>{esc(tpl_label_by_id(r.get('template'), lang))}</td>"
            f"<td>{esc(r.get('model'))}</td>"
            f"<td>{esc(t('unit.seconds', lang, n=r.get('seconds', '')))}</td>"
            f"<td>{len(r.get('files', []))}</td>"
            "</tr>"
        )
    return (
        '<div style="overflow:auto;border:1px solid #e5e7eb;border-radius:12px">'
        '<table class="sa3-hist" style="width:100%;border-collapse:collapse;font-size:13px">'
        f'<thead><tr style="text-align:left;background:rgba(127,127,127,.08)">{head}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
        "<style>.sa3-hist td,.sa3-hist th{padding:8px 10px;border-bottom:1px solid rgba(127,127,127,.15)}</style>"
    )


def record_key(r: dict) -> str:
    return r.get("archive_dir") or f"{r.get('ts','')}|{r.get('prompt','')[:40]}"


def record_display(r: dict) -> str:
    return f"{r.get('ts','')} · {(r.get('prompt') or '')[:40]} · {r.get('model','')}"


def record_choices(records=None) -> list[tuple[str, str]]:
    if records is None:
        records = read_history()
    return [(record_display(r), record_key(r)) for r in reversed(records)]


def detail_html(record: dict | None, lang=None) -> str:
    lang = lang or get_language()
    if not record:
        return esc(t("history.no_selection", lang))
    params = (
        f"{esc(record.get('model'))} · {esc(record.get('decoder'))} · "
        f"{esc(t('unit.seconds', lang, n=record.get('seconds', '')))} · "
        f"{esc(record.get('steps'))} steps · cfg {esc(record.get('cfg'))} · σ {esc(record.get('sigma'))}"
    )
    seeds = record.get("seeds") or []
    if seeds:
        params += f" · seed {esc(','.join(str(s) for s in seeds))}"
    parts = [
        '<div style="padding:12px;border:1px solid #e5e7eb;border-radius:12px">',
        f'<div style="font-weight:700;margin-bottom:6px">{esc(record.get("ts"))} · {esc(tpl_label_by_id(record.get("template"), lang))}</div>',
        f'<div style="white-space:pre-wrap;font-size:14px;margin-bottom:6px">{esc(record.get("prompt"))}</div>',
        f'<div style="font-size:12px;opacity:.65;margin-bottom:10px">{params}</div>',
    ]
    files = [f for f in record.get("files", []) if Path(f).exists()]
    if files:
        parts.append(players_html(files))
    parts.append("</div>")
    return "".join(parts)


def library_entries(records=None) -> list[dict]:
    """Flatten history records into existing-file entries, newest first."""
    if records is None:
        records = read_history()
    out = []
    for r in reversed(records):
        for f in r.get("files", []):
            p = Path(f)
            if p.exists():
                try:
                    size_mb = p.stat().st_size / 1e6
                except OSError:
                    size_mb = 0
                out.append({
                    "path": str(p),
                    "ts": r.get("ts", ""),
                    "model": r.get("model", ""),
                    "seconds": r.get("seconds", ""),
                    "size_mb": size_mb,
                    "name": p.name,
                })
    return out


def library_choices(records=None) -> list[tuple[str, str]]:
    return [
        (f"{e['ts']} · {e['name']} · {e['model']} · {e['seconds']}s · {e['size_mb']:.1f} MB", e["path"])
        for e in library_entries(records)
    ]


def library_update(records=None):
    return gr.update(choices=library_choices(records), value=[])


# ---------------------------------------------------------------------------
# generation
# ---------------------------------------------------------------------------

INPAINT_RE = re.compile(r"^\s*\d+(?:\.\d+)?\s*,\s*\d+(?:\.\d+)?\s*$")


def build_command(runtime, prompt, model, decoder, seconds, steps, seed, cfg, negative, sigma,
                  out_path, init_audio=None, inpaint=None):
    backend = runtime.get("backend") or ("pytorch" if Path(runtime["script"]).name == "cli.py" else "optimized")
    if backend == "pytorch":
        model_map = {"sm-music": "small-music", "sm-sfx": "small-sfx", "medium": "medium"}
        cmd = [runtime["python"], str(runtime["script"]),
               "--model", model_map.get(model, model),
               "-p", prompt,
               "--duration", str(seconds),
               "--steps", str(int(steps)),
               "--cfg-scale", str(cfg),
               "--seed", str(int(seed)),
               "-o", str(out_path)]
        if negative and negative.strip():
            cmd += ["--negative-prompt", negative.strip()]
        if init_audio:
            cmd += ["--init-audio", str(init_audio)]
            if inpaint:
                start, end = [x.strip() for x in inpaint.split(",", 1)]
                cmd += ["--inpaint-audio", str(init_audio),
                        "--inpaint-start", start, "--inpaint-end", end]
            elif sigma != 1.0:
                cmd += ["--init-noise-level", str(sigma)]
        elif sigma != 1.0:
            cmd += ["--init-noise-level", str(sigma)]
        else:
            cmd += ["--init-noise-level", "1.0"]
        return cmd

    cmd = [runtime["python"], str(runtime["script"]),
           "--prompt", prompt,
           "--dit", model,
           "--decoder", decoder,
           "--seconds", str(seconds),
           "--steps", str(int(steps)),
           "--seed", str(int(seed)),
           "--out", str(out_path)]
    if cfg != 1.0:
        cmd += ["--cfg", str(cfg)]
    if negative and negative.strip():
        cmd += ["--negative-prompt", negative.strip()]
    if init_audio:
        cmd += ["--init-audio", str(init_audio)]
        if inpaint:
            cmd += ["--inpaint-range", inpaint.strip()]
        elif sigma != 1.0:
            cmd += ["--init-noise-level", str(sigma)]
    elif sigma != 1.0:
        cmd += ["--init-noise-level", str(sigma)]
    return cmd


def _slugify(text, limit=40):
    return "".join(c if c.isalnum() else "_" for c in text.lower())[:limit].strip("_") or "out"


def _tail_line(path, limit=110):
    """Last live fragment of a subprocess log — tqdm redraws with \\r, so the
    displayable progress is whatever follows the final carriage return."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 4096))
            data = f.read().decode("utf-8", "ignore")
    except OSError:
        return ""
    lines = [
        ln.strip()
        for ln in data.replace("\r", "\n").splitlines()
        # our own trailing metadata is archival, not progress — never display it
        if ln.strip() and not ln.startswith("# cmd:") and not ln.startswith("# exit code:")
    ]
    if not lines:
        return ""
    return lines[-1][:limit]


def generate(prompt, template_id, seconds, model, decoder, steps, seed_mode, seed, cfg,
             negative, sigma, init_audio, inpaint, batch_count=1):
    """Generator: yields (players, files, status, log, library update) —
    a live progress tuple per poll tick while each seed's subprocess runs,
    and the final result tuple at the end. Cancellation (client navigates
    away or the cancel event fires) closes this generator; the finally block
    then kills the in-flight subprocess so no orphan keeps burning GPU."""
    lang = get_language()
    runtime = resolve_runtime()
    # history outputs are the caller's job — only callers know the active filters.

    if runtime is None or not runtime.get("python"):
        yield "", [], t("status.not_configured", lang), "", library_update(), True
        return

    tpl = TEMPLATE_BY_ID.get(template_id)
    if tpl and tpl.get("prompt") and not (prompt or "").strip():
        prompt = tpl["prompt"]
    if not (prompt or "").strip():
        yield "", [], t("status.empty_prompt", lang), "", library_update(), True
        return

    batch_count = max(1, min(int(batch_count or 1), 8))
    seconds = 10 if seconds is None else max(3, min(int(seconds), 120))
    # clamp to the same bounds as the UI sliders — API callers bypass them
    steps = max(1, min(int(steps or 8), 16))
    cfg = max(0.0, min(float(cfg if cfg is not None else 1.0), 10.0))
    sigma = max(0.01, min(float(sigma if sigma is not None else 1.0), 2.0))

    inpaint = (inpaint or "").strip()
    if inpaint:
        if not INPAINT_RE.match(inpaint):
            yield "", [], t("status.bad_inpaint", lang), "", library_update(), True
            return
        start_s, end_s = (float(x) for x in inpaint.split(","))
        if not (0 <= start_s < end_s <= seconds):
            yield "", [], t("status.bad_inpaint_range", lang), "", library_update(), True
            return
        if not init_audio:
            yield "", [], t("status.inpaint_needs_audio", lang), "", library_update(), True
            return

    if init_audio and not Path(init_audio).is_file():
        yield "", [], t("gen.init_audio_missing", lang), "", library_update(), True
        return
    ts = int(time.time())
    slug = _slugify(prompt)
    archive_dir = OUTPUT_DIR / "archive" / f"{ts}_{slug}"
    n = 2
    while archive_dir.exists():
        archive_dir = OUTPUT_DIR / "archive" / f"{ts}_{slug}_{n}"
        n += 1
    archive_dir.mkdir(parents=True)
    (archive_dir / "prompt.txt").write_text(prompt.strip(), encoding="utf-8")

    # keep a copy of the reference audio so the archive stays reproducible
    init_audio_copy = None
    if init_audio:
        try:
            init_audio_copy = archive_dir / ("input" + Path(init_audio).suffix.lower())
            shutil.copy(init_audio, init_audio_copy)
        except Exception:
            init_audio_copy = None

    if seed_mode == "fixed":
        base_seed = max(0, min(int(seed), 2**31 - 1)) if seed is not None else 42
        seeds = [min(base_seed + i, 2**31 - 1) for i in range(batch_count)]
    else:
        seeds = [random.randint(0, 2**31 - 1) for _ in range(batch_count)]

    meta_info = {
        "template": template_id, "model": model, "decoder": decoder,
        "seconds": seconds, "steps": steps, "cfg": cfg, "negative": negative,
        "sigma": sigma, "batch_count": batch_count, "seed_mode": seed_mode,
        "seeds": seeds, "init_audio": init_audio_copy.name if init_audio_copy else None,
        "inpaint": inpaint or None,
    }
    (archive_dir / "meta.json").write_text(json.dumps(meta_info, ensure_ascii=False, indent=2), encoding="utf-8")

    files, logs, failed = [], [], 0
    timeout = max(600, float(seconds or 10) * 30)

    def progress_status(i, seed_i, elapsed):
        detail = _tail_line(archive_dir / f"run_{i + 1}.log")
        return t("status.progress", lang, i=i + 1, total=len(seeds), seed=seed_i,
                 elapsed=elapsed, detail=detail)

    try:
        for i, seed_i in enumerate(seeds):
            suffix = f"{slug}_{seed_i}_{ts}_{i+1}" if batch_count > 1 else f"{slug}_{seed_i}_{ts}"
            out_path = archive_dir / f"{suffix}.wav"
            cmd = build_command(runtime, prompt, model, decoder, seconds, steps, seed_i, cfg,
                                negative, sigma, out_path, init_audio, inpaint or None)
            # output goes to a file, not a pipe: a pipe nobody drains deadlocks
            # the child once the 64k buffer fills, and the file doubles as the
            # live progress source via _tail_line.
            log_path = archive_dir / f"run_{i + 1}.log"
            code = 1
            with log_path.open("w", encoding="utf-8") as lf:
                # note: the command line is intentionally NOT written up front —
                # before the subprocess produces output the tail would show the
                # ugly cmd echo instead of real progress. It is appended with
                # the exit code after the run instead.
                proc = subprocess.Popen(cmd, cwd=runtime["repo"], stdout=lf, stderr=subprocess.STDOUT)
                t0 = time.time()
                try:
                    while proc.poll() is None:
                        if time.time() - t0 > timeout:
                            proc.kill()
                            lf.write(f"\n[timeout after {timeout:.0f}s]\n")
                            break
                        yield (players_html(files), [str(f) for f in files],
                               progress_status(i, seed_i, int(time.time() - t0)),
                               "", gr.update(), False)
                        time.sleep(2)
                    code = proc.wait()
                finally:
                    # cancel path: GeneratorExit lands at the yield above —
                    # make sure the subprocess dies with us.
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                lf.write(f"\n# exit code: {proc.returncode}\n# cmd: {' '.join(cmd)}\n")
            try:
                logs.append(log_path.read_text(encoding="utf-8", errors="ignore"))
            except OSError:
                logs.append(f"cmd:\n{' '.join(cmd)}\n\n[log file missing]")
            if code != 0 or not out_path.exists():
                failed += 1
                continue
            files.append(out_path)
            # seed finished — publish it immediately so the user can press play
            # while the remaining seeds are still rendering.
            yield (players_html(files), [str(f) for f in files],
                   progress_status(i, seed_i, int(time.time() - t0)),
                   "", gr.update(), False)
    finally:
        # even a cancelled/partial batch is real output the user may want
        if files:
            append_history({
                "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)),
                "prompt": prompt,
                "template": template_id,
                "model": model, "decoder": decoder,
                "seconds": seconds, "steps": steps, "cfg": cfg,
                "negative": negative, "sigma": sigma,
                "seed_mode": seed_mode, "seeds": seeds[:len(files)] or seeds,
                "batch_count": batch_count,
                "inpaint": inpaint or None,
                "archive_dir": str(archive_dir),
                "files": [str(f) for f in files],
            })

    log_text = "\n\n".join(logs)
    if not files:
        yield "", [], t("status.failed", lang), log_text, library_update(), True
        return
    if failed:
        status = t("status.partial", lang, ok=len(files), total=batch_count, failed=failed)
    else:
        status = t("status.done", lang, n=len(files))
    yield players_html(files), [str(f) for f in files], status, log_text, library_update(), True


# ---------------------------------------------------------------------------
# library operations
# ---------------------------------------------------------------------------


def _safe_output_path(p) -> Path | None:
    """Resolve p and confirm it lives inside OUTPUT_DIR (anti path-injection)."""
    try:
        rp = Path(p).resolve()
        if rp.is_relative_to(OUTPUT_DIR) and rp.exists():
            return rp
    except Exception:
        pass
    return None


def delete_selected(paths):
    removed = []
    for p in paths or []:
        rp = _safe_output_path(p)
        if rp is None:
            continue
        try:
            rp.unlink()
            removed.append(str(rp))
        except Exception:
            pass
    if not removed:
        return removed
    # prune deleted files from history; drop records left empty, and remove
    # their archive dirs (prompt.txt/meta.json/wavs) entirely
    remaining, dropped = [], []
    for r in read_history():
        files = [f for f in r.get("files", []) if f not in removed]
        if files:
            r["files"] = files
            remaining.append(r)
        else:
            dropped.append(r)
    write_history(remaining)
    for r in dropped:
        adir = r.get("archive_dir")
        if adir:
            try:
                ap = Path(adir).resolve()
                if ap.is_relative_to(OUTPUT_DIR) and ap.is_dir():
                    shutil.rmtree(ap, ignore_errors=True)
            except Exception:
                pass
    return removed


def make_zip(paths) -> str | None:
    valid = [_safe_output_path(p) for p in paths or []]
    valid = [p for p in valid if p is not None]
    if not valid:
        return None
    zdir = OUTPUT_DIR / "zips"
    zdir.mkdir(parents=True, exist_ok=True)
    zpath = zdir / f"sa3_batch_{int(time.time() * 1000)}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in valid:
            z.write(p, arcname=f"{p.parent.name}/{p.name}")
    return str(zpath)


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

LANG = get_language()


def _filter_row():
    """Build one filter row; returns dict of components. Caller wires events."""
    lang = get_language()
    with gr.Row():
        style = gr.Dropdown(
            choices=[(t("filter.all"), ALL)] + template_choices("music") + template_choices("sfx"),
            value=ALL, label=t("filter.style"),
        )
        reg(style, lambda lang: {
            "label": t("filter.style", lang),
            "choices": [(t("filter.all", lang), ALL)] + template_choices("music", lang) + template_choices("sfx", lang),
        })
        model = gr.Dropdown(choices=[(t("filter.all"), ALL), ("sm-music", "sm-music"), ("sm-sfx", "sm-sfx"), ("medium", "medium")],
                            value=ALL, label=t("filter.model"))
        reg(model, lambda lang: {
            "label": t("filter.model", lang),
            "choices": [(t("filter.all", lang), ALL), ("sm-music", "sm-music"), ("sm-sfx", "sm-sfx"), ("medium", "medium")],
        })
        length = gr.Dropdown(choices=[(t("filter.all"), ALL)] + [(b, b) for b in LENGTH_BUCKETS],
                             value=ALL, label=t("filter.length"))
        reg(length, lambda lang: {
            "label": t("filter.length", lang),
            "choices": [(t("filter.all", lang), ALL)] + [(b, b) for b in LENGTH_BUCKETS],
        })
        keyword = gr.Textbox(label=t("filter.keyword"))
        il(keyword, "filter.keyword")
    apply_btn = gr.Button(t("filter.apply"))
    iv(apply_btn, "filter.apply")
    return {"style": style, "model": model, "length": length, "keyword": keyword, "apply": apply_btn}


def _seed_row():
    with gr.Row():
        seed_mode = gr.Radio(
            choices=[(t("gen.seed.random"), "random"), (t("gen.seed.fixed"), "fixed")],
            value="random", label=t("gen.seed"),
        )
        reg(seed_mode, lambda lang: {
            "label": t("gen.seed", lang),
            "choices": [(t("gen.seed.random", lang), "random"), (t("gen.seed.fixed", lang), "fixed")],
        })
        # the number box is a no-op in random mode — start disabled and only
        # enable while "fixed" is selected, so nobody types into a dead input
        seed = gr.Number(value=42, label=t("gen.seed_num"), precision=0, interactive=False)
        il(seed, "gen.seed_num")
    seed_mode.change(
        fn=lambda mode: gr.update(interactive=(mode == "fixed")),
        inputs=[seed_mode],
        outputs=[seed],
    )
    return seed_mode, seed


def build_generate_tab(model_key, tab_label_key, desc_key, kind, default_seconds):
    """Build one generator sub-tab; returns refs dict for wiring."""
    refs = {}
    lang = get_language()
    with gr.Tab(t(tab_label_key)) as tab:
        reg(tab, lambda lang: {"label": t(tab_label_key, lang)})
        md = gr.Markdown(f"### {t(desc_key)}\n\n{t('gen.instructions')}")
        reg(md, lambda lang: {"value": f"### {t(desc_key, lang)}\n\n{t('gen.instructions', lang)}"})

        with gr.Row():
            template = gr.Dropdown(choices=template_choices(kind), value="custom", label=t("gen.template"))
            reg(template, lambda lang: {"label": t("gen.template", lang), "choices": template_choices(kind, lang)})
            hint = gr.Markdown(tpl_hint(TEMPLATES[kind][0]) if TEMPLATES[kind] else "")
        refs["template"] = template
        refs["hint"] = hint

        prompt = gr.Textbox(label=t("gen.prompt_label"), lines=3, placeholder=t("gen.prompt_placeholder"))
        ivl(prompt, label_key="gen.prompt_label", ph_key="gen.prompt_placeholder")
        refs["prompt"] = prompt

        with gr.Row():
            seconds = gr.Slider(3, 120, value=default_seconds, step=1, label=t("gen.seconds"))
            il(seconds, "gen.seconds")
            batch = gr.Slider(1, 8, value=3, step=1, label=t("gen.batch"))
            il(batch, "gen.batch")
        refs["seconds"] = seconds
        refs["batch"] = batch

        with gr.Accordion(t("gen.advanced"), open=False) as adv:
            reg(adv, lambda lang: {"label": t("gen.advanced", lang)})
            adv_hint = gr.Markdown(f"<small>{t('gen.advanced_hint')}</small>")
            reg(adv_hint, lambda lang: {"value": f"<small>{t('gen.advanced_hint', lang)}</small>"})
            with gr.Row():
                decoder = gr.Dropdown(choices=["same-s", "same-l"],
                                      value="same-l" if model_key == "medium" else "same-s",
                                      label=t("gen.decoder"))
                il(decoder, "gen.decoder")
                steps = gr.Slider(1, 16, value=8, step=1, label=t("gen.steps"))
                il(steps, "gen.steps")
                cfg = gr.Slider(0, 10, value=1.0, step=0.1, label=t("gen.cfg"))
                il(cfg, "gen.cfg")
                sigma = gr.Slider(0.01, 2.0, value=1.0, step=0.01, label=t("gen.sigma"))
                il(sigma, "gen.sigma")
            refs["decoder"], refs["steps"], refs["cfg"], refs["sigma"] = decoder, steps, cfg, sigma

            seed_mode, seed = _seed_row()
            refs["seed_mode"], refs["seed"] = seed_mode, seed

            negative = gr.Textbox(label=t("gen.negative"), lines=2)
            il(negative, "gen.negative")
            refs["negative"] = negative

            with gr.Row():
                init_audio = gr.Audio(sources=["upload"], type="filepath", label=t("gen.init_audio"))
                il(init_audio, "gen.init_audio")
                inpaint = gr.Textbox(label=t("gen.inpaint"), placeholder=t("gen.inpaint_placeholder"), lines=1)
                ivl(inpaint, label_key="gen.inpaint", ph_key="gen.inpaint_placeholder")
            refs["init_audio"], refs["inpaint"] = init_audio, inpaint

        with gr.Row():
            btn = gr.Button(t("gen.button"), variant="primary", scale=3)
            iv(btn, "gen.button")
            cancel = gr.Button(t("gen.cancel"), variant="stop", scale=1)
            iv(cancel, "gen.cancel")
        refs["btn"] = btn
        refs["cancel"] = cancel

        status = gr.Markdown("")
        player = gr.HTML(value=t("player.empty"))
        # registered so the empty-state text follows language switches; the
        # cost is that a switch resets the player area, which is transient
        # content anyway (files survive in downloads/history)
        reg(player, lambda lang: {"value": t("player.empty", lang)})
        download = gr.Files(label=t("files.download"))
        il(download, "files.download")
        with gr.Accordion(t("gen.log"), open=False) as log_acc:
            reg(log_acc, lambda lang: {"label": t("gen.log", lang)})
            log = gr.Textbox(label=t("gen.log"), lines=10)
            il(log, "gen.log")
        refs["status"], refs["player"], refs["download"], refs["log"] = status, player, download, log
    refs["tpl_kind"] = kind
    return refs


def apply_template(template_id, kind=None):
    # kind-aware lookup: "custom" exists in both music (10s) and sfx (5s)
    tpl = (TEMPLATE_BY_KIND_ID.get((kind, template_id)) if kind else None) or TEMPLATE_BY_ID.get(template_id)
    if not tpl:
        return "", "", 10, 8, 1.0, ""
    return (tpl.get("prompt", ""), tpl_hint(tpl), tpl.get("seconds", 10),
            tpl.get("steps", 8), tpl.get("cfg", 1.0), tpl.get("negative", ""))


with gr.Blocks(title="SA3 Simple Generator") as demo:
    gr.HTML(f"<style>{theme_css()}</style>")

    header = gr.Markdown(f"### {t('app.title')}\n{t('app.subtitle')}")
    reg(header, lambda lang: {"value": f"### {t('app.title', lang)}\n{t('app.subtitle', lang)}"})

    # ---------- Generate ----------
    with gr.Tab(t("tab.generate")) as tab_gen:
        reg(tab_gen, lambda lang: {"label": t("tab.generate", lang)})
        gen_tabs = {
            "sm-music": build_generate_tab("sm-music", "gen.tab.music_fast", "gen.desc.music_fast", "music", 10),
            "sm-sfx": build_generate_tab("sm-sfx", "gen.tab.sfx", "gen.desc.sfx", "sfx", 5),
            "medium": build_generate_tab("medium", "gen.tab.music_hq", "gen.desc.music_hq", "music", 10),
        }

    # ---------- History ----------
    with gr.Tab(t("tab.history")) as tab_hist:
        reg(tab_hist, lambda lang: {"label": t("tab.history", lang)})
        htitle = gr.Markdown(f"### {t('history.title')}\n{t('history.desc')}")
        reg(htitle, lambda lang: {"value": f"### {t('history.title', lang)}\n{t('history.desc', lang)}"})

        hf = _filter_row()
        history_view = gr.HTML(history_table_html())
        reg(history_view, lambda lang: {"value": history_table_html(lang=lang)})  # history_table_html() re-reads file at call time

        record_dd = gr.Dropdown(label=t("history.select"), choices=record_choices(),
                                value=record_choices()[0][1] if record_choices() else None)
        reg(record_dd, lambda lang: {"label": t("history.select", lang), "choices": record_choices()})  # record_choices() re-reads at call time
        detail = gr.HTML(detail_html(read_history()[-1] if read_history() else None))
        reg(detail, lambda lang: {"value": detail_html(read_history()[-1] if read_history() else None, lang)})

        with gr.Accordion(t("history.continue_title"), open=False) as cont_acc:
            reg(cont_acc, lambda lang: {"label": t("history.continue_title", lang)})
            with gr.Row():
                d_prompt = gr.Textbox(label=t("gen.prompt_label"), lines=3)
                il(d_prompt, "gen.prompt_label")
                d_template = gr.Dropdown(choices=template_choices("music") + template_choices("sfx"),
                                         value="custom", label=t("gen.template"))
                reg(d_template, lambda lang: {
                    "label": t("gen.template", lang),
                    "choices": template_choices("music", lang) + template_choices("sfx", lang),
                })
            with gr.Row():
                d_model = gr.Dropdown(choices=["sm-music", "sm-sfx", "medium"], value="medium",
                                      label=t("filter.model"))
                il(d_model, "filter.model")
                d_decoder = gr.Dropdown(choices=["same-s", "same-l"], value="same-l", label=t("gen.decoder"))
                il(d_decoder, "gen.decoder")
                d_seconds = gr.Slider(3, 120, value=10, step=1, label=t("gen.seconds"))
                il(d_seconds, "gen.seconds")
            with gr.Row():
                d_steps = gr.Slider(1, 16, value=8, step=1, label=t("gen.steps"))
                il(d_steps, "gen.steps")
                d_cfg = gr.Slider(0, 10, value=1.0, step=0.1, label=t("gen.cfg"))
                il(d_cfg, "gen.cfg")
                d_sigma = gr.Slider(0.01, 2.0, value=1.0, step=0.01, label=t("gen.sigma"))
                il(d_sigma, "gen.sigma")
                d_batch = gr.Slider(1, 8, value=3, step=1, label=t("gen.batch"))
                il(d_batch, "gen.batch")
            with gr.Row():
                d_seed_mode, d_seed = _seed_row()
            d_negative = gr.Textbox(label=t("gen.negative"), lines=2)
            il(d_negative, "gen.negative")
            with gr.Row():
                d_init_audio = gr.Audio(sources=["upload"], type="filepath", label=t("gen.init_audio"))
                il(d_init_audio, "gen.init_audio")
                d_inpaint = gr.Textbox(label=t("gen.inpaint"), placeholder=t("gen.inpaint_placeholder"), lines=1)
                ivl(d_inpaint, label_key="gen.inpaint", ph_key="gen.inpaint_placeholder")
            with gr.Row():
                d_generate = gr.Button(t("history.regen_button"), variant="primary", scale=3)
                iv(d_generate, "history.regen_button")
                d_cancel = gr.Button(t("gen.cancel"), variant="stop", scale=1)
                iv(d_cancel, "gen.cancel")
            d_status = gr.Markdown("")
            d_player = gr.HTML(label="")
            d_download = gr.Files(label=t("files.download"))
            il(d_download, "files.download")
            with gr.Accordion(t("gen.log"), open=False) as d_log_acc:
                reg(d_log_acc, lambda lang: {"label": t("gen.log", lang)})
                d_log = gr.Textbox(label=t("gen.log"), lines=10)
                il(d_log, "gen.log")

        h_filtered_state = gr.State(read_history())

    # ---------- Library ----------
    with gr.Tab(t("tab.library")) as tab_lib:
        reg(tab_lib, lambda lang: {"label": t("tab.library", lang)})
        ltitle = gr.Markdown(f"### {t('library.title')}\n{t('library.desc')}")
        reg(ltitle, lambda lang: {"value": f"### {t('library.title', lang)}\n{t('library.desc', lang)}"})

        lf = _filter_row()
        files_cg = gr.CheckboxGroup(label=t("library.files"), choices=library_choices(), value=[])
        reg(files_cg, lambda lang: {"label": t("library.files", lang), "choices": library_choices()})  # library_choices() re-reads at call time

        preview_md = gr.Markdown(f"**{t('library.preview')}**")
        reg(preview_md, lambda lang: {"value": f"**{t('library.preview', lang)}**"})
        preview = gr.HTML("")
        with gr.Row():
            zip_btn = gr.Button(t("library.download_zip"))
            iv(zip_btn, "library.download_zip")
            del_btn = gr.Button(t("library.delete"), variant="stop")
            iv(del_btn, "library.delete")
        lib_status = gr.Markdown("" if library_entries() else t("library.empty"))
        zip_file = gr.File(label="zip", interactive=False)
        with gr.Accordion(t("gen.log"), open=False) as lib_log_acc:
            reg(lib_log_acc, lambda lang: {"label": t("gen.log", lang)})
            lib_log = gr.Textbox(label=t("gen.log"), lines=8)
            il(lib_log, "gen.log")
        l_filtered_state = gr.State(read_history())

    # ---------- Settings ----------
    with gr.Tab(t("tab.settings")) as tab_set:
        reg(tab_set, lambda lang: {"label": t("tab.settings", lang)})
        stitle = gr.Markdown(f"### {t('settings.title')}")
        reg(stitle, lambda lang: {"value": f"### {t('settings.title', lang)}"})

        # DROPDOWNS, NOT RADIOS — this is load-bearing. Gradio 6 radio groups
        # in lazily-mounted tabs can settle to first-choice during hydration
        # races and emit spurious events carrying that wrong value, which used
        # to overwrite the user's persisted settings (the settings-corruption
        # bug). A dropdown is a single-value control: no multi-input group
        # dynamics, no reset-to-first failure mode.
        lang_names = language_names()
        lang_radio = gr.Dropdown(
            choices=[(lang_names.get(code, code), code) for code in available_languages()],
            value=get_language(), label=t("settings.language"),
        )
        # full-state render (choices + value) so registry re-renders can never
        # leave the client showing a selection that diverges from settings.json
        reg(lang_radio, lambda lang: {
            "label": t("settings.language", lang),
            "choices": [(language_names().get(code, code), code) for code in available_languages()],
            "value": get_language(),
        })

        stheme = gr.Markdown(f"### {t('settings.theme_section')}")
        reg(stheme, lambda lang: {"value": f"### {t('settings.theme_section', lang)}"})
        theme_radio = gr.Dropdown(choices=theme_choices(), value=current_theme(), label=t("settings.theme"))
        reg(theme_radio, lambda lang: {"label": t("settings.theme", lang), "choices": theme_choices(lang), "value": current_theme()})  # value restore: choices rebuild on lang switch must not clear selection
        theme_preview = gr.HTML(theme_preview_html())
        reg(theme_preview, lambda lang: {"value": theme_preview_html(lang)})
        mode_radio = gr.Dropdown(choices=mode_choices(), value=current_mode(), label=t("settings.mode"))
        reg(mode_radio, lambda lang: {"label": t("settings.mode", lang), "choices": mode_choices(lang), "value": current_mode()})


        rt = resolve_runtime()
        srepo = gr.Markdown(f"### {t('settings.repo_section')}")
        reg(srepo, lambda lang: {"value": f"### {t('settings.repo_section', lang)}"})
        repo_path = gr.Textbox(
            label=t("settings.repo_path"),
            value=(rt["repo"] if rt else (os.environ.get("SA3_REPO") or load_settings().get("sa3_repo") or "")),
        )
        il(repo_path, "settings.repo_path")
        repo_btn = gr.Button(t("settings.repo_save"))
        iv(repo_btn, "settings.repo_save")
        repo_status = gr.Markdown(
            t("settings.repo_ok", script=rt["script_name"]) if rt else t("settings.repo_unset")
        )
        hf_note = gr.Markdown(t("settings.hf_note"))
        reg(hf_note, lambda lang: {"value": t("settings.hf_note", lang)})
        outdir_md = gr.Markdown(f"**{t('settings.output_dir')}**: `{OUTPUT_DIR}`")
        reg(outdir_md, lambda lang: {"value": f"**{t('settings.output_dir', lang)}**: `{OUTPUT_DIR}`"})

    # =======================================================================
    # wiring (after every component exists — order-independent)
    # =======================================================================

    def _refresh_all():
        records = read_history()
        return history_table_html(), gr.update(choices=record_choices()), records, library_update()

    # --- generate tabs ---
    for model_key, refs in gen_tabs.items():
        refs["template"].change(
            fn=lambda tid, k=refs["tpl_kind"]: apply_template(tid, kind=k),
            inputs=[refs["template"]],
            outputs=[refs["prompt"], refs["hint"], refs["seconds"], refs["steps"], refs["cfg"], refs["negative"]],
        )

        def make_gen_fn(mk):
            def fn(prompt, tmpl, seconds, decoder, steps, seed_mode, seed, cfg, neg, sigma, init_audio, inpaint, batch,
                   h_style, h_model, h_length, h_keyword):
                # pass-through generator: re-yield every progress tick from
                # generate(), expanding the tuple with history outputs computed
                # under the active filters.
                for players, files, status, log, lib_upd, is_final in generate(
                        prompt, tmpl, seconds, mk, decoder, steps, seed_mode, seed, cfg, neg, sigma,
                        init_audio, inpaint, batch):
                    if not is_final:
                        yield (players, files, status, log,
                               gr.update(), gr.update(), gr.update(), gr.update())
                        continue
                    recs = apply_filters(read_history(), h_style, h_model, h_length, h_keyword)
                    yield (players, files, status, log, history_table_html(recs),
                           gr.update(choices=record_choices(recs)), recs, lib_upd)
            return fn

        gen_event = refs["btn"].click(
            fn=make_gen_fn(model_key),
            inputs=[refs["prompt"], refs["template"], refs["seconds"], refs["decoder"], refs["steps"],
                    refs["seed_mode"], refs["seed"], refs["cfg"], refs["negative"], refs["sigma"],
                    refs["init_audio"], refs["inpaint"], refs["batch"],
                    hf["style"], hf["model"], hf["length"], hf["keyword"]],
            outputs=[refs["player"], refs["download"], refs["status"], refs["log"],
                     history_view, record_dd, h_filtered_state, files_cg],
        )
        # cancel stops iteration at the next tick; the in-flight subprocess is
        # killed by the generator's finally, seeds already rendered stay usable
        refs["cancel"].click(fn=None, inputs=None, outputs=None, cancels=[gen_event])

    # --- history ---
    def refresh_history_filters(style, model, length, keyword):
        recs = apply_filters(read_history(), style, model, length, keyword)
        choices = record_choices(recs)
        return (history_table_html(recs), gr.update(choices=choices,
                value=choices[0][1] if choices else None), recs)

    hf["apply"].click(
        fn=refresh_history_filters,
        inputs=[hf["style"], hf["model"], hf["length"], hf["keyword"]],
        outputs=[history_view, record_dd, h_filtered_state],
    )

    def _archived_input_copy(r):
        # generate() copies the reference audio into the archive as input.<ext>;
        # restoring that copy is what makes a2a/inpaint continuable.
        adir = r.get("archive_dir")
        if not adir:
            return None
        copies = sorted(Path(adir).glob("input.*"))
        return str(copies[0]) if copies else None

    def load_detail(key, records):
        r = next((x for x in records if record_key(x) == key), None)
        if not r:
            lang = get_language()
            return (t("history.no_selection", lang), "", "custom", "medium", "same-l", 10, 8, 1.0, 1.0,
                    "random", 42, 1, "", None, "")
        return (
            detail_html(r),
            r.get("prompt", ""),
            r.get("template") if r.get("template") in TEMPLATE_BY_ID else "custom",
            r.get("model", "medium"),
            r.get("decoder", "same-l"),
            float(r.get("seconds", 10) or 10),
            int(r.get("steps", 8) or 8),
            float(r.get("cfg", 1.0) or 1.0),
            float(r.get("sigma", 1.0) or 1.0),
            "fixed" if r.get("seed_mode") == "fixed" else "random",
            int((r.get("seeds") or [42])[0]),
            max(1, min(int(r.get("batch_count") or 1), 8)),
            r.get("negative", "") or "",
            _archived_input_copy(r),
            r.get("inpaint") or "",
        )

    record_dd.change(
        fn=load_detail,
        inputs=[record_dd, h_filtered_state],
        outputs=[detail, d_prompt, d_template, d_model, d_decoder, d_seconds, d_steps, d_cfg, d_sigma,
                 d_seed_mode, d_seed, d_batch, d_negative, d_init_audio, d_inpaint],
    )

    def regen(prompt, tmpl, seconds, model, decoder, steps, seed_mode, seed, cfg, neg, sigma, batch,
              init_audio, inpaint, h_style, h_model, h_length, h_keyword):
        for players, files, status, log, lib_upd, is_final in generate(
                prompt, tmpl, seconds, model, decoder, steps, seed_mode, seed, cfg, neg, sigma,
                init_audio, inpaint, batch):
            if not is_final:
                yield (players, files, status, log,
                       gr.update(), gr.update(), gr.update(), gr.update())
                continue
            # history outputs are recomputed here under the active filters
            recs = apply_filters(read_history(), h_style, h_model, h_length, h_keyword)
            yield (players, files, status, log, history_table_html(recs),
                   gr.update(choices=record_choices(recs)), recs, lib_upd)

    regen_event = d_generate.click(
        fn=regen,
        inputs=[d_prompt, d_template, d_seconds, d_model, d_decoder, d_steps, d_seed_mode, d_seed,
                d_cfg, d_negative, d_sigma, d_batch, d_init_audio, d_inpaint,
                hf["style"], hf["model"], hf["length"], hf["keyword"]],
        outputs=[d_player, d_download, d_status, d_log, history_view, record_dd, h_filtered_state, files_cg],
    )
    d_cancel.click(fn=None, inputs=None, outputs=None, cancels=[regen_event])

    # --- library ---
    def refresh_library(style, model, length, keyword):
        recs = apply_filters(read_history(), style, model, length, keyword)
        empty = t("library.empty") if not library_entries(recs) else ""
        return library_update(recs), recs, empty

    lf["apply"].click(
        fn=refresh_library,
        inputs=[lf["style"], lf["model"], lf["length"], lf["keyword"]],
        outputs=[files_cg, l_filtered_state, lib_status],
    )

    def preview_selected(paths):
        if not paths or len(paths) != 1:
            return ""
        rp = _safe_output_path(paths[0])
        return _audio_player(str(rp)) if rp else ""

    files_cg.change(fn=preview_selected, inputs=[files_cg], outputs=[preview])

    def zip_selected(paths):
        lang = get_language()
        if not paths:
            return None, t("library.confirm_none", lang), ""
        zpath = make_zip(paths)
        if zpath:
            return zpath, t("library.zipped", lang, n=len(paths)), ""
        return None, t("library.confirm_none", lang), ""

    zip_btn.click(fn=zip_selected, inputs=[files_cg], outputs=[zip_file, lib_status, lib_log])

    def delete_files(paths, style, model, length, keyword, h_style, h_model, h_length, h_keyword):
        lang = get_language()
        if paths == ["__cancelled__"]:
            # user backed out of the confirm dialog — leave everything untouched
            return (gr.update(),) * 8
        if not paths:
            recs = apply_filters(read_history(), style, model, length, keyword)
            hrecs = apply_filters(read_history(), h_style, h_model, h_length, h_keyword)
            return (library_update(recs), recs, t("library.confirm_none", lang), "", None,
                    history_table_html(hrecs), gr.update(choices=record_choices(hrecs)), hrecs)
        removed = delete_selected(paths)
        recs = apply_filters(read_history(), style, model, length, keyword)
        # history outputs honor the history tab's own filters, not the library's
        hrecs = apply_filters(read_history(), h_style, h_model, h_length, h_keyword)
        log_text = t("library.delete_log", lang) + "\n" + "\n".join(removed) if removed else ""
        return (library_update(recs), recs, t("library.deleted", lang, n=len(removed)), log_text, None,
                history_table_html(hrecs), gr.update(choices=record_choices(hrecs)), hrecs)

    # destructive batch op: confirm first. The js pre-step runs before the
    # server call; cancelling swaps in a sentinel the server no-ops on. Text
    # is baked at build time in the active language (single-user local app).
    _del_js = (
        "(paths, ...rest) => {"
        " if (!paths || !paths.length) return [paths, ...rest];"
        f" if (window.confirm({json.dumps(t('library.confirm_delete'))})) return [paths, ...rest];"
        " return [['__cancelled__'], ...rest];"
        "}"
    )
    del_btn.click(
        fn=delete_files,
        inputs=[files_cg, lf["style"], lf["model"], lf["length"], lf["keyword"],
                hf["style"], hf["model"], hf["length"], hf["keyword"]],
        outputs=[files_cg, l_filtered_state, lib_status, lib_log, preview, history_view, record_dd, h_filtered_state],
        js=_del_js,
    )

    # --- settings ---
    def save_repo_path(path):
        lang = get_language()
        rt = check_runtime_path((path or "").strip())
        if rt:
            save_settings({"sa3_repo": rt["repo"]})
            return t("settings.repo_ok", lang, script=rt["script_name"])
        save_settings({"sa3_repo": (path or "").strip()})
        return t("settings.repo_bad", lang)

    repo_btn.click(fn=save_repo_path, inputs=[repo_path], outputs=[repo_status])

    # PERSISTENCE WIRING USES .input, NOT .change — this is load-bearing.
    # .change fires for ANY value mutation including client-side resets during
    # registry re-renders and lazy tab mounts; those spurious events used to
    # persist first-choice values over the user's real settings on mere page
    # load (theme snapped back to the first theme, language flipped). .input
    # only fires on genuine user interaction, so load-time noise can no longer
    # corrupt settings.json. (The radio→dropdown conversion is the other
    # half of the fix: it removes the reset-to-first failure mode itself, so
    # even a spurious event can only ever carry the correct value.)
    def change_theme(theme):
        if theme in THEMES:  # guard: ignore values outside the theme list
            save_settings({"theme": theme})

    theme_radio.input(
        fn=change_theme,
        inputs=[theme_radio],
        outputs=[],
        js="(theme) => { document.documentElement.dataset.theme = theme; return theme; }",
    )

    def change_mode(mode):
        if mode in MODES:  # same guard as change_theme
            save_settings({"mode": mode})

    mode_radio.input(
        fn=change_mode,
        inputs=[mode_radio],
        outputs=[],
        js=MODE_APPLY_JS,
    )




    # language is server-global by design: single-user local app, one active language at a time
    def change_language(lang):
        if lang not in available_languages():
            return [gr.update() for _ in I18N_REGISTRY] + [gr.update()]
        set_language(lang)
        save_settings({"language": lang})
        return [gr.update(**fn(lang)) for _, fn in I18N_REGISTRY] + [dir_for(lang)]

    # text direction is client-side too (documentElement.dir): same hidden-
    # textbox boot pattern as theme/mode below. The textbox is created here
    # (before wiring) so its .change applies on both switch and page load.
    dir_boot = gr.Textbox(visible=False, value="")
    dir_boot.change(
        fn=lambda v: None,
        inputs=[dir_boot],
        outputs=[],
        js="(d) => { if (d) { document.documentElement.dir = d; } return d; }",
    )

    lang_radio.input(
        fn=change_language,
        inputs=[lang_radio],
        outputs=[comp for comp, _ in I18N_REGISTRY] + [dir_boot],
    )

    # --- refresh views on every page load -------------------------------------
    # component initial values are frozen at server-boot build time: records
    # created afterwards, mid-session language switches and mid-session theme
    # switches would all be invisible to a fresh page load. Re-apply all three
    # per session from live state.
    def _language_on_load():
        lang = get_language()
        return [gr.update(**fn(lang)) for _, fn in I18N_REGISTRY] + [dir_for(lang)]

    demo.load(fn=_language_on_load, inputs=[], outputs=[comp for comp, _ in I18N_REGISTRY] + [dir_boot])

    # theme is client-side only (documentElement dataset): push the live server
    # value into a hidden textbox per load, its change event applies it via js.
    theme_boot = gr.Textbox(visible=False, value="")
    demo.load(fn=current_theme, inputs=[], outputs=[theme_boot])
    theme_boot.change(
        fn=lambda v: None,
        inputs=[theme_boot],
        outputs=[],
        js="(t) => { if (t) { document.documentElement.dataset.theme = t; } return t; }",
    )

    # brightness mode is client-side too (body.dark class): same boot pattern.
    mode_boot = gr.Textbox(visible=False, value="")
    demo.load(fn=current_mode, inputs=[], outputs=[mode_boot])
    mode_boot.change(
        fn=lambda v: None,
        inputs=[mode_boot],
        outputs=[],
        js="(m) => { if (!m) { return m; }" + MODE_BODY_JS + " return m; }",
    )


BOOT_HEAD = (
    "<script>try{document.documentElement.dataset.theme="
    + json.dumps(current_theme())
    + ";document.documentElement.dir="
    + json.dumps(dir_for())
    + ";}catch(e){}</script>"
)


if __name__ == "__main__":
    demo.launch(server_name=os.environ.get("GRADIO_SERVER_NAME", "127.0.0.1"),
                server_port=int(os.environ.get("GRADIO_SERVER_PORT", "7860")),
                share=False,
                allowed_paths=[str(OUTPUT_DIR)],
                head=BOOT_HEAD,
                # base hue family must match the default theme: anything the
                # data-theme overrides don't reach (label chips, focus rings
                # rendered before boot JS, ...) otherwise leaks the launch hue
                theme=gr.themes.Soft(primary_hue="red", secondary_hue="orange", neutral_hue="slate"))
