"""Shared non-Gradio core for the SA3 template UI and the MCP server.

Importable without Gradio: paths, settings, runtime resolution, the template
catalog, the history store, generation command building and the seed
subprocess runner. `sa3_template_ui.py` and `sa3_mcp.py` both build on this
module so their behavior cannot drift.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from i18n import get_language, set_language

PROJECT_ROOT = Path(__file__).resolve().parents[1]
# SA3_DATA_DIR relocates output/history/settings (tests and portable installs);
# templates.json always ships with the code.
PROJECT_ROOT = Path(os.environ.get("SA3_DATA_DIR", PROJECT_ROOT)).resolve()
OUTPUT_DIR = (PROJECT_ROOT / "output").resolve()
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
TEMPLATES_FILE = Path(os.environ.get("SA3_TEMPLATES_JSON")
                      or Path(__file__).resolve().parents[1] / "templates.json").expanduser()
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


def slugify(text, limit=40):
    return "".join(c if c.isalnum() else "_" for c in text.lower())[:limit].strip("_") or "out"


def tail_line(path, limit=110):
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


def prepare_archive(prompt: str, ts: int | None = None) -> Path:
    """Create the per-generation archive dir (prompt.txt included) and return it."""
    ts = int(ts or time.time())
    slug = slugify(prompt)
    archive_dir = ARCHIVE_ROOT / f"{ts}_{slug}"
    n = 2
    while archive_dir.exists():
        archive_dir = ARCHIVE_ROOT / f"{ts}_{slug}_{n}"
        n += 1
    archive_dir.mkdir(parents=True)
    (archive_dir / "prompt.txt").write_text(prompt.strip(), encoding="utf-8")
    return archive_dir


class SeedRun:
    """One SA3 inference subprocess writing to a log file.

    Output goes to a file, never a pipe: a pipe nobody drains deadlocks the
    child at the 64k buffer, and the file doubles as the live-progress source
    (see tail_line). Callers drive it:

        run = SeedRun(cmd, cwd, log_path, timeout).start()
        try:
            while run.check():   # kills on timeout, False once finished
                ...progress...
                time.sleep(2)
            code = run.finish()
        finally:
            run.cancel()
    """

    def __init__(self, cmd, cwd, log_path, timeout):
        self.cmd = list(cmd)
        self.cwd = str(cwd)
        self.log_path = Path(log_path)
        self.timeout = float(timeout)
        self.proc: subprocess.Popen | None = None
        self.timed_out = False
        self._fh = None
        self._t0 = 0.0

    def start(self) -> "SeedRun":
        # the command line is intentionally NOT written up front — before the
        # subprocess produces output the tail would show the ugly cmd echo
        # instead of real progress. It is appended with the exit code instead.
        self._fh = self.log_path.open("w", encoding="utf-8")
        self.proc = subprocess.Popen(self.cmd, cwd=self.cwd,
                                    stdout=self._fh, stderr=subprocess.STDOUT)
        self._t0 = time.time()
        return self

    @property
    def elapsed(self) -> int:
        return int(time.time() - self._t0)

    def check(self) -> bool:
        """True while the child runs; kills it (once) when the timeout elapses."""
        if self.proc is None or self.proc.poll() is not None:
            return False
        if time.time() - self._t0 > self.timeout:
            self.proc.kill()
            self.timed_out = True
            if self._fh is not None:
                self._fh.write(f"\n[timeout after {self.timeout:.0f}s]\n")
            return False
        return True

    def finish(self) -> int:
        if self.proc is None:
            return 1
        if self.proc.poll() is None:
            self.proc.kill()
        code = self.proc.wait()
        if self._fh is not None and not self._fh.closed:
            self._fh.write(f"\n# exit code: {code}\n# cmd: {' '.join(self.cmd)}\n")
            self._fh.close()
        return code

    def cancel(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        if self._fh is not None and not self._fh.closed:
            self._fh.close()


# ---------------------------------------------------------------------------
# library
# ---------------------------------------------------------------------------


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
