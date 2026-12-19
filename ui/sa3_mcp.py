"""sa3-mcp: stdio MCP server exposing SA3 generation to agents.

Aligned with the macOS app's `sa3-mcp` (../swift-mlx-sa3-medium) wherever
this repo can back the same behavior: the template list, background
generation jobs with a serial FIFO queue persisted to
`generation-queue.json`, job status/cancel/retry, the audio library and
export. Weight-bundle management and the hosted cloud backend are not
ported: weights belong to the external SA3 runtime this UI drives, and
there is no cloud API here.

Protocol: newline-delimited JSON-RPC 2.0 on stdin/stdout (stdout carries
protocol frames only, every log goes to stderr), handshake-era MCP
protocol versions, tools only.

Launch (a harness spawns it per session):

    python3 ui/sa3_mcp.py [--out-dir DIR] [--queue-dir DIR] [--fake-generate]

Configuration (flags win over env, env over defaults):

| Flag / env | Default | Meaning |
|---|---|---|
| `--out-dir` / `SA3_MCP_OUT_DIR` | `<data>/output/mcp` | Generated WAVs and the queue file. |
| `--queue-dir` / `SA3_QUEUE_DIR` | out dir | Persisted `generation-queue.json`. |
| `SA3_LIBRARY_DIR` | `<data>/output/library` | Audio library directory. |
| `SA3_TEMPLATES_JSON` | repo `templates.json` | Template catalog. |
| `SA3_REPO` / `SA3_PYTHON` | settings.json / platform default | SA3 runtime (see sa3_core). |
| `--fake-generate` / `SA3_MCP_FAKE_GENERATE=1` | off | Test seam: silent WAVs, no runtime. Never for real use. |
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import wave
from datetime import datetime, timezone
from typing import Callable
from pathlib import Path

from sa3_core import (
    OUTPUT_DIR,
    TEMPLATES,
    TEMPLATE_BY_ID,
    TEMPLATE_BY_KIND_ID,
    SeedRun,
    append_history,
    build_command,
    read_history,
    resolve_runtime,
)

VERSION = "0.1.0"
SUPPORTED_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]

# The runtime speaks sm-music / sm-sfx / medium; the MCP surface keeps the
# macOS app's names so agents can move between the two servers unchanged.
MODEL_INFO = {
    "medium": {"dit": "medium", "decoder": "same-l"},
    "small-music": {"dit": "sm-music", "decoder": "same-s"},
    "small-sfx": {"dit": "sm-sfx", "decoder": "same-s"},
}
WEB_TO_APP_MODEL = {"medium": "medium", "sm-music": "small-music", "sm-sfx": "small-sfx"}
APP_TO_WEB_MODEL = {v: k for k, v in WEB_TO_APP_MODEL.items()}

# The runtime clamps to these bounds (ui/sa3_template_ui.py sliders).
SECONDS_MIN, SECONDS_MAX = 3, 120
STEPS_MIN, STEPS_MAX = 1, 16
CFG_MIN, CFG_MAX = 0.0, 10.0

DEFAULT_SECONDS = 20
DEFAULT_STEPS = 8
DEFAULT_CFG = 1.0
DEFAULT_SEED = 42
MAX_SEED = 2**31 - 1

ALLOWED_AUDIO_EXTS = {".wav", ".aiff", ".aif", ".mp3", ".m4a"}
EXPORT_FORMATS = {"wav", "aiff", "m4a", "mp4", "mp3", "flac", "ogg", "webm"}


def log(message: str) -> None:
    print(f"sa3-mcp: {message}", file=sys.stderr, flush=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_from_epoch(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ToolError(Exception):
    """A tool-level failure: returned as an isError tool result, not a
    JSON-RPC error (the server keeps serving)."""


# ---------------------------------------------------------------------------
# small file / audio helpers
# ---------------------------------------------------------------------------


def unique_path(path: Path) -> Path:
    """`name-2.ext`, `name-3.ext`, ... on collision (Swift library rule:
    a same-stem sidecar counts as taken too, so provenance is never
    inherited or overwritten)."""
    def taken(p: Path) -> bool:
        return p.exists() or p.with_suffix(".json").exists()

    if not taken(path):
        return path
    n = 2
    while True:
        cand = path.with_name(f"{path.stem}-{n}{path.suffix}")
        if not taken(cand):
            return cand
        n += 1


def write_silent_wav(path: Path, seconds: float = 0.5, sample_rate: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(sample_rate * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"\x00\x00\x00\x00" * frames)


def wav_duration(path: Path) -> float | None:
    try:
        with wave.open(str(path)) as w:
            return round(w.getnframes() / w.getframerate(), 3)
    except Exception:
        return None


def sidecar_for(path: Path) -> dict:
    try:
        data = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_sidecar(path: Path, entry: dict) -> None:
    payload = {k: v for k, v in entry.items()
               if v is not None and k not in {"state", "stage", "progress", "error",
                                            "started_at", "finished_at"}}
    try:
        path.with_suffix(".json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    except OSError as exc:
        log(f"sidecar write failed for {path}: {exc}")


_STAGE_RE = re.compile(r"\[(\d)/5\]\s*([^\n]+)")
_DONE_RE = re.compile(r"\bdone\b.*wall")
_STEPS_RE = re.compile(r"\((\d+) steps")


def parse_progress(log_path: Path) -> tuple[str, float | None, int | None]:
    """Best-effort stage/progress from the runtime's human-readable log.

    The MLX runtime prints `[n/5] <stage>` markers and a final `done ...
    wall` line; it has no per-step progress lines, so `step` stays unknown.
    """
    try:
        with open(log_path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 8192))
            text = f.read().decode("utf-8", "ignore")
    except OSError:
        return "load models", None, None
    stage, progress, total = "load models", None, None
    markers = _STAGE_RE.findall(text)
    if markers:
        n = int(markers[-1][0])
        stage = ({1: "T5Gemma encode", 2: "conditioning", 3: "sampling",
                  4: "decode + WAV", 5: "done"}.get(n)
                 or markers[-1][1].strip())
        progress = n / 5
    if _DONE_RE.search(text):
        stage, progress = "done", 1.0
    m = _STEPS_RE.search(text)
    if m:
        total = int(m.group(1))
    return stage, progress, total


# ---------------------------------------------------------------------------
# job store: serial FIFO worker + persisted generation queue
# ---------------------------------------------------------------------------


class JobStore:
    """In-process job table with one serial worker, plus the persisted
    generation queue (`generation-queue.json`) mirrored on every transition.

    Generation jobs survive restarts: queued jobs are resubmitted with their
    original ids and interrupted running jobs reconcile to failed
    ("interrupted by restart"). The persisted entry schema mirrors the macOS
    app's SA3QueuedJob.
    """

    QUEUE_FILE = "generation-queue.json"

    def __init__(self):
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self._work: dict[str, Callable[[str], None]] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._pending: list[str] = []
        self._draining = False
        self._persisted: list[dict] = []
        self._queue_dir: Path | None = None

    # -- persistence -------------------------------------------------------

    def configure_persistence(self, directory: Path) -> None:
        with self._lock:
            self._queue_dir = Path(directory)

    def queue_file(self) -> Path | None:
        with self._lock:
            return (self._queue_dir / self.QUEUE_FILE) if self._queue_dir else None

    def _load_locked(self) -> list[dict]:
        if not self._queue_dir:
            return []
        path = self._queue_dir / self.QUEUE_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        jobs = data.get("jobs") if isinstance(data, dict) else data
        return [j for j in jobs if isinstance(j, dict) and isinstance(j.get("id"), str)] \
            if isinstance(jobs, list) else []

    def _save_locked(self) -> None:
        if not self._queue_dir:
            return
        path = self._queue_dir / self.QUEUE_FILE
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"jobs": self._persisted}, ensure_ascii=False,
                                      indent=2, sort_keys=True), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            log(f"queue persistence failed: {exc}")

    # The persisted entry mirrors the macOS app's SA3QueuedJob schema: no
    # step/total_steps, and nil optionals are omitted rather than written null.
    PERSISTED_FIELDS = ("state", "stage", "progress", "error", "started_at", "finished_at")

    def _update_persisted_locked(self, job_id: str, *, clear=(), **fields) -> None:
        for entry in self._persisted:
            if entry.get("id") == job_id:
                entry.update({k: v for k, v in fields.items()
                              if v is not None and k in self.PERSISTED_FIELDS})
                for key in clear:
                    entry.pop(key, None)
                self._save_locked()
                return

    def restore(self) -> list[dict]:
        """Reconcile the queue file on launch; returns still-queued jobs."""
        with self._lock:
            loaded = self._load_locked()
            queued = []
            for entry in loaded:
                if entry.get("state") == "running":
                    entry.update(state="failed", error="interrupted by restart",
                                 finished_at=now_iso())
                elif entry.get("state") == "queued":
                    if isinstance(entry.get("out_path"), str) and entry["out_path"]:
                        queued.append(dict(entry))
                    else:
                        # never resubmit an entry we cannot run: it would
                        # crash every launch in a loop
                        entry.update(state="failed",
                                     error="invalid queue entry: missing out_path",
                                     finished_at=now_iso())
            self._persisted = loaded
            self._save_locked()
            return queued

    def persisted_snapshot(self) -> list[dict]:
        with self._lock:
            return [dict(e) for e in self._persisted]

    # -- submit / drain ----------------------------------------------------

    def submit(self, kind: str, work, *, out_path: str | None = None,
               job_id: str | None = None, persisted: dict | None = None) -> str:
        job_id = job_id or str(uuid.uuid4()).upper()
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id, "kind": kind, "state": "queued", "stage": "queued",
                "progress": None, "step": None, "total_steps": None,
                "out_path": out_path, "error": None,
                "created_at": (persisted or {}).get("created_at") or now_iso(),
                "started_at": None, "finished_at": None,
                "batch_id": (persisted or {}).get("batch_id"),
                "variant_index": (persisted or {}).get("variant_index"),
                "variant_count": (persisted or {}).get("variant_count"),
                "prompt": (persisted or {}).get("prompt"),
            }
            self._work[job_id] = work
            self._cancel[job_id] = threading.Event()
            self._pending.append(job_id)
            if persisted is not None and not any(e.get("id") == job_id for e in self._persisted):
                self._persisted.append(persisted)
                self._save_locked()
            start = not self._draining
            if start:
                self._draining = True
        if start:
            threading.Thread(target=self._drain, name="sa3-mcp-worker", daemon=True).start()
        return job_id

    def _drain(self) -> None:
        while True:
            with self._lock:
                if not self._pending:
                    self._draining = False
                    return
                job_id = self._pending.pop(0)
                snap = self._jobs.get(job_id)
                if snap is None or snap.get("state") != "queued":
                    continue
                snap.update(state="running", stage="started", started_at=now_iso())
                self._update_persisted_locked(job_id, state="running", stage="started",
                                              started_at=snap["started_at"])
                work = self._work.get(job_id)
            try:
                if work is not None:
                    work(job_id)
            except Exception as exc:  # noqa: BLE001 - a job failure must not kill the worker
                self._finish(job_id, "failed", error=str(exc))
            else:
                self._finish(job_id, "completed")

    def _finish(self, job_id: str, state: str, error: str | None = None) -> None:
        with self._lock:
            snap = self._jobs.get(job_id)
            if snap is None or snap.get("state") != "running":
                return  # cancelled meanwhile: a late outcome never flips it back
            snap.update(state=state, error=error, finished_at=now_iso())
            if state == "completed":
                snap.update(stage="done", progress=1.0)
            self._update_persisted_locked(job_id, state=state, error=error,
                                          finished_at=snap["finished_at"],
                                          progress=snap.get("progress"),
                                          stage=snap.get("stage"))

    def update(self, job_id: str, **fields) -> None:
        with self._lock:
            snap = self._jobs.get(job_id)
            if snap is None or snap.get("state") != "running":
                return
            snap.update({k: v for k, v in fields.items() if v is not None})
            self._update_persisted_locked(job_id, **fields)

    # -- queries / control -------------------------------------------------

    def snapshot(self, job_id: str) -> dict | None:
        with self._lock:
            snap = self._jobs.get(job_id)
            return dict(snap) if snap else None

    def cancel_event(self, job_id: str) -> threading.Event:
        with self._lock:
            return self._cancel[job_id]

    def cancel(self, job_id: str) -> dict | None:
        with self._lock:
            snap = self._jobs.get(job_id)
            if snap is None:
                return None
            state = snap.get("state")
            if state == "queued":
                self._pending = [j for j in self._pending if j != job_id]
                self._jobs.pop(job_id, None)
                self._work.pop(job_id, None)
                self._cancel.pop(job_id, None)
                if any(e.get("id") == job_id for e in self._persisted):
                    self._persisted = [e for e in self._persisted if e.get("id") != job_id]
                    self._save_locked()
                return {"job_id": job_id, "cancelled": "removed", "state": "cancelled"}
            if state == "running":
                snap.update(state="failed", error="cancel requested", finished_at=now_iso())
                self._cancel[job_id].set()
                self._update_persisted_locked(job_id, state="failed", error="cancel requested",
                                              finished_at=snap["finished_at"])
                return {"job_id": job_id, "cancelled": "requested", "state": "failed"}
            return {"job_id": job_id, "cancelled": "none", "state": state}

    def retry(self, job_id: str) -> dict:
        start = False
        with self._lock:
            snap = self._jobs.get(job_id)
            if snap is not None:
                if snap.get("state") != "failed":
                    raise ToolError(f"job {job_id} is {snap.get('state')}; only failed jobs can be retried")
                snap.update(state="queued", stage="queued", error=None, progress=None,
                            started_at=None, finished_at=None)
                self._cancel[job_id] = threading.Event()
                self._pending.append(job_id)
                self._update_persisted_locked(
                    job_id, state="queued", stage="queued",
                    clear=("error", "progress", "started_at", "finished_at"))
                start = not self._draining
                if start:
                    self._draining = True
        if start:
            threading.Thread(target=self._drain, name="sa3-mcp-worker", daemon=True).start()
        if snap is not None:
            return {"job_id": job_id, "state": "queued", "retry": "requeued"}
        with self._lock:
            entry = next((e for e in self._persisted if e.get("id") == job_id), None)
            if entry is not None and entry.get("state") == "failed":
                entry.update(state="queued", stage="queued", error=None,
                             started_at=None, finished_at=None)
                self._save_locked()
                return {"job_id": job_id, "state": "queued", "retry": "requeued_for_next_launch"}
        raise ToolError(f"unknown job id: {job_id}")

    def shutdown(self, timeout: float = 30.0) -> None:
        """Stdin closed: stop taking queued work and cancel the running job
        so its subprocess dies with the server instead of orphaning."""
        with self._lock:
            self._pending.clear()
            for job_id, snap in self._jobs.items():
                if snap.get("state") == "running":
                    event = self._cancel.get(job_id)
                    if event is not None:
                        event.set()
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if not any(s.get("state") == "running" for s in self._jobs.values()):
                    return
            time.sleep(0.05)

    def queue_status(self, batch_id: str | None = None) -> dict:
        with self._lock:
            merged: dict[str, dict] = {}
            for entry in self._persisted:
                merged[entry["id"]] = {
                    "job_id": entry["id"],
                    "batch_id": entry.get("batch_id"),
                    "variant_index": entry.get("variant_index"),
                    "variant_count": entry.get("variant_count"),
                    "kind": entry.get("kind", "generate"),
                    "state": entry.get("state", "queued"),
                    "stage": entry.get("stage"),
                    "progress": entry.get("progress"),
                    "out_path": entry.get("out_path"),
                    "error": entry.get("error"),
                    "prompt": entry.get("prompt"),
                    "created_at": entry.get("created_at"),
                    "started_at": entry.get("started_at"),
                    "finished_at": entry.get("finished_at"),
                }
            for job_id, snap in self._jobs.items():
                merged[job_id] = {
                    "job_id": job_id,
                    "batch_id": snap.get("batch_id"),
                    "variant_index": snap.get("variant_index"),
                    "variant_count": snap.get("variant_count"),
                    "kind": snap.get("kind", "generate"),
                    "state": snap.get("state"),
                    "stage": snap.get("stage"),
                    "progress": snap.get("progress"),
                    "out_path": snap.get("out_path"),
                    "error": snap.get("error"),
                    "prompt": snap.get("prompt"),
                    "created_at": snap.get("created_at"),
                    "started_at": snap.get("started_at"),
                    "finished_at": snap.get("finished_at"),
                }
            queue_file = str(self._queue_dir / self.QUEUE_FILE) if self._queue_dir else None
        entries = [{k: v for k, v in e.items() if v is not None} for e in merged.values()]
        counts: dict = {s: sum(1 for e in entries if e.get("state") == s)
                        for s in ("queued", "running", "completed", "failed")}
        counts.update(total=len(entries), queue_file=queue_file)
        if batch_id:
            entries = [e for e in entries if e.get("batch_id") == batch_id]
        outstanding = sorted((e for e in entries if e.get("state") in ("queued", "running")),
                             key=lambda e: e.get("created_at") or "")
        finished = sorted((e for e in entries if e.get("state") not in ("queued", "running")),
                          key=lambda e: e.get("finished_at") or e.get("created_at") or "",
                          reverse=True)
        counts["entries"] = outstanding + finished
        return counts


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------


def _text_result(text: str, structured: dict | None = None, is_error: bool = False) -> dict:
    result = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if structured is not None:
        result["structuredContent"] = structured
    return result


def _json_result(payload: dict | list, structured: dict | None = None) -> dict:
    text = json.dumps(payload, ensure_ascii=False)
    if structured is None:
        structured = payload if isinstance(payload, dict) else None
    return _text_result(text, structured)


def _tool_error(message: str) -> dict:
    return _text_result(message, is_error=True)


def _require(args: dict, name: str):
    value = args.get(name)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ToolError(f"{name} is required")
    return value


def _number(args: dict, name: str, default=None):
    value = args.get(name, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError(f"{name} must be a number")
    return float(value)


def _integer(args: dict, name: str, default=None):
    value = args.get(name, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        raise ToolError(f"{name} must be an integer")
    return value


class Server:
    def __init__(self, *, out_dir: Path, queue_dir: Path, library_dir: Path,
                 fake_generate: bool = False):
        self.out_dir = Path(out_dir)
        self.queue_dir = Path(queue_dir)
        self.library_dir = Path(library_dir)
        self.fake_generate = fake_generate
        self.jobs = JobStore()

    # -- protocol ----------------------------------------------------------

    def run(self) -> None:
        for line in sys.stdin:
            response = self.handle(line)
            if response is not None:
                sys.stdout.write(response + "\n")
                sys.stdout.flush()
        log("stdin closed, exiting")

    def handle(self, line: str) -> str | None:
        line = line.strip()
        if not line:
            return None
        try:
            request = json.loads(line)
        except ValueError:
            return self._error(None, -32700, "parse error")
        if not isinstance(request, dict):
            return self._error(None, -32600, "invalid request")
        raw_id = request.get("id")
        has_id = raw_id is not None
        method = request.get("method")
        if not isinstance(method, str):
            return self._error(raw_id, -32600, "invalid request") if has_id else None
        if method == "initialize":
            if not has_id:
                return None
            params = request.get("params") or {}
            client_version = params.get("protocolVersion") if isinstance(params, dict) else None
            negotiated = client_version if client_version in SUPPORTED_VERSIONS else "2025-06-18"
            return self._result(raw_id, {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "sa3-mcp", "version": VERSION},
            })
        if method == "ping":
            return self._result(raw_id, {}) if has_id else None
        if method == "tools/list":
            return self._result(raw_id, {"tools": TOOLS}) if has_id else None
        if method == "tools/call":
            if not has_id:
                return None
            params = request.get("params") or {}
            name = params.get("name") if isinstance(params, dict) else None
            if not isinstance(name, str):
                return self._error(raw_id, -32602, "tools/call requires params.name")
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                return self._error(raw_id, -32602, "tools/call arguments must be an object")
            if name not in TOOL_NAMES:
                return self._error(raw_id, -32602, f"unknown tool: {name}")
            try:
                return self._result(raw_id, self.call_tool(name, args))
            except ToolError as exc:
                return self._result(raw_id, _tool_error(str(exc)))
            except Exception as exc:  # noqa: BLE001 - a tool bug must not kill the server
                log(f"tool {name} crashed: {exc!r}")
                return self._result(raw_id, _tool_error(f"internal error: {exc}"))
        if method == "resources/list":
            return self._result(raw_id, {"resources": []}) if has_id else None
        if method == "prompts/list":
            return self._result(raw_id, {"prompts": []}) if has_id else None
        if method.startswith("notifications/"):
            return None
        return self._error(raw_id, -32601, f"method not found: {method}") if has_id else None

    @staticmethod
    def _result(request_id, result: dict) -> str:
        return json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result},
                          ensure_ascii=False)

    @staticmethod
    def _error(request_id, code: int, message: str) -> str:
        return json.dumps({"jsonrpc": "2.0", "id": request_id,
                           "error": {"code": code, "message": message}}, ensure_ascii=False)

    # -- tools -------------------------------------------------------------

    def call_tool(self, name: str, args: dict) -> dict:
        handler = {
            "sa3_templates_list": self.tool_templates_list,
            "sa3_generate_submit": self.tool_generate_submit,
            "sa3_batch_submit": self.tool_batch_submit,
            "sa3_job_status": self.tool_job_status,
            "sa3_queue_status": self.tool_queue_status,
            "sa3_job_cancel": self.tool_job_cancel,
            "sa3_job_retry": self.tool_job_retry,
            "sa3_library_list": self.tool_library_list,
            "sa3_library_import": self.tool_library_import,
            "sa3_library_save": self.tool_library_save,
            "sa3_export": self.tool_export,
        }[name]
        return handler(args)

    def tool_templates_list(self, _args: dict) -> dict:
        entries, seen = [], set()
        for kind in ("music", "sfx"):
            for tpl in TEMPLATES[kind]:
                if tpl["id"] in seen:  # the custom starter exists in both sections
                    continue
                seen.add(tpl["id"])
                entry = {
                    "id": tpl["id"],
                    "label_en": (tpl.get("label") or {}).get("en", tpl["id"]),
                    "label_zh": (tpl.get("label") or {}).get("zh-Hant", ""),
                    "prompt": tpl.get("prompt", ""),
                    "seconds": tpl.get("seconds"),
                    "steps": tpl.get("steps"),
                    "cfg": tpl.get("cfg"),
                }
                if tpl["id"] != "custom":
                    entry["kind"] = kind
                for key in ("category", "mood", "genre", "loop"):
                    if key in tpl:
                        entry[key] = tpl[key]
                entries.append(entry)
        return _text_result(json.dumps(entries, ensure_ascii=False), {"templates": entries})

    # -- generation --------------------------------------------------------

    def _resolve_generation(self, args: dict, *, require_prompt: bool = True) -> dict:
        model = args.get("model") or "medium"
        if model not in MODEL_INFO:
            raise ToolError(f"model must be one of {sorted(MODEL_INFO)}")
        template_id = args.get("template_id")
        if template_id is not None and not isinstance(template_id, str):
            raise ToolError("template_id must be a string")
        tpl = None
        if template_id:
            tpl = (TEMPLATE_BY_KIND_ID.get(("sfx" if model == "small-sfx" else "music", template_id))
                   or TEMPLATE_BY_ID.get(template_id))
            if tpl is None:
                raise ToolError(f"unknown template_id: {template_id}")
        prompt = str(args.get("prompt") or (tpl or {}).get("prompt") or "").strip()
        if require_prompt and not prompt:
            raise ToolError("prompt is required (or pass a template_id that carries one)")

        seconds = _number(args, "seconds", (tpl or {}).get("seconds", DEFAULT_SECONDS))
        if seconds is None:
            seconds = DEFAULT_SECONDS
        if not (SECONDS_MIN <= seconds <= SECONDS_MAX):
            raise ToolError(f"seconds must be {SECONDS_MIN}...{SECONDS_MAX} "
                            f"(the SA3 runtime range), got {seconds:g}")
        # the runtime takes whole seconds; truncate before the inpaint check
        # so the validated range is the one that actually runs
        seconds = int(seconds)
        steps = _integer(args, "steps", (tpl or {}).get("steps", DEFAULT_STEPS))
        if steps is None:
            steps = DEFAULT_STEPS
        if not (STEPS_MIN <= steps <= STEPS_MAX):
            raise ToolError(f"steps must be {STEPS_MIN}...{STEPS_MAX}, got {steps}")
        cfg = _number(args, "cfg", (tpl or {}).get("cfg", DEFAULT_CFG))
        if cfg is None:
            cfg = DEFAULT_CFG
        if not (CFG_MIN <= cfg <= CFG_MAX):
            raise ToolError(f"cfg must be {CFG_MIN}...{CFG_MAX}, got {cfg:g}")
        seed = _integer(args, "seed", DEFAULT_SEED)
        if seed is None:
            seed = DEFAULT_SEED
        if not (0 <= seed <= MAX_SEED):
            raise ToolError(f"seed must be 0...{MAX_SEED}")

        sigma = _number(args, "init_noise_level", 1.0)
        if sigma is None:
            sigma = 1.0
        if sigma < 0.01:
            raise ToolError("init_noise_level must be >= 0.01")

        init_audio = args.get("init_audio_path")
        if init_audio:
            init_audio = str(Path(str(init_audio)).expanduser())
            if not Path(init_audio).is_file():
                raise ToolError(f"init_audio_path not found: {init_audio}")
        else:
            init_audio = None

        inpaint_start = inpaint_end = None
        inpaint_range = args.get("inpaint_range")
        if inpaint_range is not None:
            if not init_audio:
                raise ToolError("inpaint_range requires init_audio_path")
            m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*$", str(inpaint_range))
            if not m:
                raise ToolError("inpaint_range must be START,END (seconds)")
            inpaint_start, inpaint_end = float(m.group(1)), float(m.group(2))
            if not (0 <= inpaint_start < inpaint_end <= seconds):
                raise ToolError(f"inpaint_range must satisfy 0 <= start < end <= seconds ({seconds:g})")

        negative = str(args.get("negative_prompt") or (tpl or {}).get("negative") or "")
        return {
            "prompt": prompt, "template_id": template_id, "model": model,
            "seconds": int(seconds), "steps": steps, "cfg": cfg, "seed": seed,
            "sigma": sigma, "init_audio": init_audio,
            "inpaint_start_sec": inpaint_start, "inpaint_end_sec": inpaint_end,
            "negative": negative,
        }

    def _out_path(self, args: dict) -> Path:
        raw = args.get("out_path")
        if raw:
            path = Path(str(raw)).expanduser()
        else:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = self.out_dir / f"sa3-{stamp}-{uuid.uuid4().hex[:8]}.wav"
        if path.suffix.lower() != ".wav":
            path = path.with_suffix(".wav")
        return path

    def _queue_entry(self, resolved: dict, out_path: Path, *, batch_id=None,
                     variant_index=None, variant_count=None) -> dict:
        entry = {
            "id": None,  # filled by the caller
            "batch_id": batch_id,
            "prompt": resolved["prompt"],
            "out_path": str(out_path),
            "seconds": resolved["seconds"],
            "steps": resolved["steps"],
            "cfg": resolved["cfg"],
            "seed": resolved["seed"],
            "model": resolved["model"],
            "backend": "local",
            "init_audio_path": resolved["init_audio"],
            "init_noise_level": resolved["sigma"],
            "inpaint_start_sec": resolved["inpaint_start_sec"],
            "inpaint_end_sec": resolved["inpaint_end_sec"],
            "negative": resolved["negative"] or None,
            "state": "queued",
            "stage": None,
            "progress": None,
            "error": None,
            "variant_index": variant_index,
            "variant_count": variant_count,
            "template_id": resolved["template_id"],
            "created_at": now_iso(),
            "started_at": None,
            "finished_at": None,
        }
        return {k: v for k, v in entry.items() if v is not None}

    def submit_generation(self, resolved: dict, out_path: Path, *, batch_id=None,
                          variant_index=None, variant_count=None,
                          job_id: str | None = None,
                          persisted: dict | None = None) -> str:
        entry = persisted or self._queue_entry(
            resolved, out_path, batch_id=batch_id,
            variant_index=variant_index, variant_count=variant_count)
        job_id = job_id or entry.get("id") or str(uuid.uuid4()).upper()
        entry["id"] = job_id

        def work(jid: str) -> None:
            self._run_generation(jid, entry, self.jobs.cancel_event(jid))

        return self.jobs.submit("generate", work, out_path=str(out_path),
                                job_id=job_id, persisted=entry)

    def _run_generation(self, job_id: str, entry: dict, cancel_event: threading.Event) -> None:
        if self.fake_generate:
            self._fake_generation(job_id, entry, cancel_event)
            return
        runtime = resolve_runtime()
        if not runtime or not runtime.get("python"):
            raise RuntimeError("SA3 runtime not configured: set SA3_REPO/SA3_PYTHON "
                               "or settings.json sa3_repo")
        out_path = Path(entry["out_path"])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        log_path = out_path.with_suffix(out_path.suffix + ".log")
        info = MODEL_INFO[entry["model"]]
        inpaint_range = None
        if entry.get("inpaint_start_sec") is not None:
            inpaint_range = f"{entry['inpaint_start_sec']},{entry['inpaint_end_sec']}"
        cmd = build_command(
            runtime, entry["prompt"], info["dit"], info["decoder"],
            entry["seconds"], entry["steps"], entry["seed"], entry["cfg"],
            entry.get("negative", ""), entry.get("init_noise_level", 1.0),
            out_path, entry.get("init_audio_path"), inpaint_range)
        timeout = max(600.0, float(entry["seconds"]) * 30)
        run = SeedRun(cmd, runtime["repo"], log_path, timeout).start()
        code = 1
        try:
            while run.check():
                stage, progress, total = parse_progress(log_path)
                self.jobs.update(job_id, stage=stage, progress=progress, total_steps=total)
                if cancel_event.is_set():
                    break
                time.sleep(1)
            if cancel_event.is_set():
                raise RuntimeError("cancel requested")
            code = run.finish()
        finally:
            run.cancel()
        if code != 0 or not out_path.exists():
            raise RuntimeError(f"generation failed (exit {code}); see {log_path}")
        write_sidecar(out_path, entry)

    def _fake_generation(self, job_id: str, entry: dict,
                         cancel_event: threading.Event) -> None:
        out_path = Path(entry["out_path"])
        self.jobs.update(job_id, stage="sampling", progress=0.5,
                         total_steps=entry["steps"])
        for _ in range(5):
            if cancel_event.is_set():
                raise RuntimeError("cancel requested")
            time.sleep(0.1)
        write_silent_wav(out_path)
        write_sidecar(out_path, entry)
        self.jobs.update(job_id, stage="done", progress=1.0)

    def tool_generate_submit(self, args: dict) -> dict:
        resolved = self._resolve_generation(args)
        out_path = self._out_path(args)
        job_id = self.submit_generation(resolved, out_path)
        return _json_result({"job_id": job_id})

    def tool_batch_submit(self, args: dict) -> dict:
        count = _integer(args, "count")
        if count is None:
            raise ToolError("count is required")
        if not (1 <= count <= 16):
            raise ToolError("count must be 1...16")
        out_stem = args.get("out_stem")
        if count > 1 and args.get("out_path"):
            raise ToolError("out_path is only valid with count 1; use out_stem for batches")
        if out_stem and args.get("out_path"):
            raise ToolError("out_stem and out_path are mutually exclusive")
        resolved = self._resolve_generation(args)
        base_seed = resolved["seed"]
        batch_id = str(uuid.uuid4()).upper() if count > 1 else None
        if out_stem:
            stem = Path(str(out_stem)).expanduser()
            if stem.suffix.lower() == ".wav":
                stem = stem.with_suffix("")
        else:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            stem = self.out_dir / f"sa3-{stamp}-{uuid.uuid4().hex[:8]}"
        if count == 1 and args.get("out_path"):
            paths = [self._out_path(args)]
        else:
            paths = [stem if count == 1 else
                     stem.with_name(f"{stem.name}-v{i + 1}") for i in range(count)]
            # append, never with_suffix(): a dotted stem ("take.v2") would
            # otherwise collapse every variant onto "take.wav"
            paths = [p if p.suffix.lower() == ".wav" else p.parent / (p.name + ".wav")
                     for p in paths]
        jobs = []
        for i, path in enumerate(paths):
            seed = base_seed if i == 0 else (base_seed + i * 7919) % MAX_SEED
            variant = dict(resolved, seed=seed)
            job_id = self.submit_generation(
                variant, path, batch_id=batch_id,
                variant_index=i if count > 1 else None,
                variant_count=count if count > 1 else None)
            jobs.append({"job_id": job_id, "out_path": str(path), "seed": seed,
                         **({"variant_index": i} if count > 1 else {})})
        payload: dict = {"jobs": jobs}
        if batch_id:
            payload["batch_id"] = batch_id
        return _json_result(payload)

    def tool_job_status(self, args: dict) -> dict:
        job_id = _require(args, "job_id")
        snap = self.jobs.snapshot(str(job_id))
        if snap is None:
            raise ToolError(f"unknown job id: {job_id}")
        out = {k: snap.get(k) for k in ("job_id", "kind", "state", "stage", "progress",
                                       "step", "total_steps", "out_path", "error")}
        return _json_result({k: v for k, v in out.items() if v is not None})

    def tool_queue_status(self, args: dict) -> dict:
        batch_id = args.get("batch_id")
        return _json_result(self.jobs.queue_status(str(batch_id) if batch_id else None))

    def tool_job_cancel(self, args: dict) -> dict:
        job_id = str(_require(args, "job_id"))
        outcome = self.jobs.cancel(job_id)
        if outcome is None:
            raise ToolError(f"unknown job id: {job_id}")
        return _json_result(outcome)

    def tool_job_retry(self, args: dict) -> dict:
        return _json_result(self.jobs.retry(str(_require(args, "job_id"))))

    # -- library / export --------------------------------------------------

    def _library_entries(self) -> list[dict]:
        entries: dict[str, dict] = {}
        for record in read_history():
            source = "imported" if record.get("source") == "imported" else "generated"
            for raw in record.get("files", []):
                path = Path(raw)
                if path.is_file() and path.suffix.lower() in ALLOWED_AUDIO_EXTS:
                    entries[str(path)] = self._entry_for(path, record, source)
        if self.library_dir.is_dir():
            for path in self.library_dir.iterdir():
                if path.is_file() and path.suffix.lower() in ALLOWED_AUDIO_EXTS \
                        and str(path) not in entries:
                    entries[str(path)] = self._entry_for(path, None, None)
        return sorted(entries.values(), key=lambda e: e.get("added_at") or "", reverse=True)

    @staticmethod
    def _entry_for(path: Path, record: dict | None, source: str | None) -> dict:
        sidecar = sidecar_for(path)
        try:
            added_at = iso_from_epoch(path.stat().st_mtime)
        except OSError:
            added_at = None
        prompt = (record or {}).get("prompt") or sidecar.get("prompt") or ""
        model = (record or {}).get("model") or sidecar.get("model")
        if model:
            model = WEB_TO_APP_MODEL.get(model, model)
        if source is None:
            source = "generated" if (sidecar or prompt) else "imported"
        entry: dict = {"id": path.name, "name": path.name, "source": source}
        if prompt:
            entry["prompt"] = prompt
        if model:
            entry["model"] = model
        if added_at:
            entry["added_at"] = added_at
        duration = wav_duration(path)
        if duration is not None:
            entry["duration_seconds"] = duration
        return entry

    def tool_library_list(self, args: dict) -> dict:
        query = args.get("query")
        model = args.get("model")
        source = args.get("source")
        if model is not None and model not in MODEL_INFO:
            raise ToolError(f"model must be one of {sorted(MODEL_INFO)}")
        if source is not None and source not in ("generated", "imported"):
            raise ToolError("source must be generated or imported")
        entries = self._library_entries()
        if query:
            needle = str(query).lower()
            entries = [e for e in entries
                       if needle in e["name"].lower() or needle in (e.get("prompt") or "").lower()]
        if model:
            entries = [e for e in entries if (e.get("model") or "medium") == model]
        if source:
            entries = [e for e in entries if e.get("source") == source]
        return _text_result(json.dumps(entries, ensure_ascii=False),
                            {"entries": entries, "dir": str(self.library_dir),
                             "count": len(entries)})

    def _validate_import_source(self, args: dict) -> Path:
        src = Path(str(_require(args, "path"))).expanduser()
        if not src.exists() or not src.is_file():
            raise ToolError(f"not a file: {src}")
        if src.suffix.lower() not in ALLOWED_AUDIO_EXTS:
            raise ToolError(f"unsupported audio extension: {src.suffix} "
                            f"(allowed: {sorted(ALLOWED_AUDIO_EXTS)})")
        try:
            if src.resolve().is_relative_to(self.library_dir.resolve()):
                raise ToolError("path is already inside the library directory")
        except OSError:
            pass
        return src

    def _import_copy(self, src: Path) -> Path:
        self.library_dir.mkdir(parents=True, exist_ok=True)
        dest = unique_path(self.library_dir / src.name)
        shutil.copy2(src, dest)
        return dest

    def tool_library_import(self, args: dict) -> dict:
        src = self._validate_import_source(args)
        dest = self._import_copy(src)
        append_history({
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "prompt": "",
            "template": "custom", "model": "", "decoder": "", "seconds": 0,
            "steps": 0, "cfg": 0.0, "negative": "", "sigma": 1.0,
            "seed_mode": "random", "seeds": [], "batch_count": 1,
            "files": [str(dest)], "source": "imported",
        })
        return _json_result(self._entry_for(dest, None, "imported"))

    SAVE_PARAM_KEYS = {"prompt", "seconds", "steps", "cfg", "seed", "template_id",
                       "created_at", "model"}

    def tool_library_save(self, args: dict) -> dict:
        src = self._validate_import_source(args)
        params = args.get("params")
        if params is not None:
            if not isinstance(params, dict):
                raise ToolError("params must be an object")
            unknown = set(params) - self.SAVE_PARAM_KEYS
            if unknown:
                raise ToolError(f"unknown params keys: {sorted(unknown)}")
            for key in ("seconds", "steps", "seed"):
                if key in params and (isinstance(params[key], bool)
                                      or not isinstance(params[key], (int, float))):
                    raise ToolError(f"params.{key} must be a number")
            for key in ("prompt", "template_id", "created_at", "model"):
                if key in params and not isinstance(params[key], str):
                    raise ToolError(f"params.{key} must be a string")
            sidecar = dict(params)
        else:
            sidecar = sidecar_for(src)
            sidecar = {k: v for k, v in sidecar.items() if k in self.SAVE_PARAM_KEYS}
        sidecar.setdefault("created_at", now_iso())
        dest = self._import_copy(src)
        write_sidecar(dest, dict(sidecar, source="generated"))
        record = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "prompt": sidecar.get("prompt") or "",
            "template": sidecar.get("template_id") or "custom",
            "model": APP_TO_WEB_MODEL.get(str(sidecar.get("model") or ""), sidecar.get("model") or ""),
            "decoder": "", "seconds": sidecar.get("seconds") or 0,
            "steps": sidecar.get("steps") or 0, "cfg": sidecar.get("cfg") or 0.0,
            "negative": "", "sigma": 1.0, "seed_mode": "fixed",
            "seeds": [sidecar["seed"]] if sidecar.get("seed") is not None else [],
            "batch_count": 1, "files": [str(dest)],
        }
        append_history(record)
        return _json_result(self._entry_for(dest, record, "generated"))

    def tool_export(self, args: dict) -> dict:
        src = Path(str(_require(args, "path"))).expanduser()
        if not src.is_file():
            raise ToolError(f"not a file: {src}")
        fmt = str(args.get("format") or "wav").lower()
        if fmt not in EXPORT_FORMATS:
            raise ToolError(f"format must be one of {sorted(EXPORT_FORMATS)}")
        rng = args.get("range")
        start = end = None
        if rng is not None:
            m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*$", str(rng))
            if not m:
                raise ToolError("range must be START,END (seconds)")
            start, end = float(m.group(1)), float(m.group(2))
            if not start < end:
                raise ToolError("range requires start < end")
        out = args.get("out_path")
        if out:
            dest = Path(str(out)).expanduser()
        else:
            dest = src.with_name(src.stem + ("-trim" if start is not None else "") + f".{fmt}")
        overwrite = args.get("overwrite", True)
        if not isinstance(overwrite, bool):
            raise ToolError("overwrite must be a boolean")
        if dest.exists() and not overwrite:
            raise ToolError(f"destination exists: {dest}")
        if dest.exists() and dest.samefile(src):
            # never export onto the source: a range cut would truncate it
            if start is not None or fmt != "wav" or src.suffix.lower() != ".wav":
                raise ToolError(f"export destination is the source file: {dest}")
            payload = {"path": str(dest), "format": fmt, "source": str(src),
                       "bytes": dest.stat().st_size}
            duration = wav_duration(dest)
            if duration is not None:
                payload["duration_seconds"] = duration
            return _json_result(payload)
        dest.parent.mkdir(parents=True, exist_ok=True)

        native_wav = fmt == "wav" and src.suffix.lower() == ".wav"
        if native_wav and start is not None and end is not None:
            self._cut_wav(src, dest, start, end)
        elif native_wav:
            shutil.copy2(src, dest)
        else:
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise ToolError("ffmpeg not found; install it (e.g. brew install ffmpeg) "
                                "to export non-WAV formats or cut non-WAV sources")
            cmd = [ffmpeg, "-y" if overwrite else "-n", "-i", str(src)]
            if start is not None:
                cmd += ["-ss", str(start), "-t", str(end - start)]
            cmd += [str(dest)]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0:
                raise ToolError(f"ffmpeg failed: {proc.stderr.strip()[-400:]}")
        payload = {
            "path": str(dest), "format": fmt, "source": str(src),
            "bytes": dest.stat().st_size if dest.exists() else 0,
        }
        duration = wav_duration(dest) if dest.suffix.lower() == ".wav" else None
        if duration is not None:
            payload["duration_seconds"] = duration
        if start is not None:
            payload["range"] = f"{start},{end}"
        return _json_result(payload)

    @staticmethod
    def _cut_wav(src: Path, dest: Path, start: float, end: float) -> None:
        try:
            with wave.open(str(src)) as reader:
                rate = reader.getframerate()
                total = reader.getnframes()
                first = min(int(start * rate), total)
                last = min(int(end * rate), total)
                reader.setpos(first)
                frames = reader.readframes(max(0, last - first))
                channels, width = reader.getnchannels(), reader.getsampwidth()
        except wave.Error as exc:
            raise ToolError(f"cannot cut WAV: {exc}") from exc
        with wave.open(str(dest), "wb") as writer:
            writer.setnchannels(channels)
            writer.setsampwidth(width)
            writer.setframerate(rate)
            writer.writeframes(frames)


# ---------------------------------------------------------------------------
# tool definitions
# ---------------------------------------------------------------------------

_GEN_PROPERTIES = {
    "prompt": {"type": "string", "description": "Text prompt for the audio."},
    "template_id": {"type": "string", "description": "Template id from sa3_templates_list."},
    "seconds": {"type": "number", "description": f"Clip length in seconds, {SECONDS_MIN}...{SECONDS_MAX}."},
    "steps": {"type": "integer", "description": f"Diffusion steps, {STEPS_MIN}...{STEPS_MAX}."},
    "cfg": {"type": "number", "description": "Classifier-free guidance scale."},
    "seed": {"type": "integer", "description": "Random seed."},
    "model": {"type": "string",
              "description": "DiT model: \"medium\" (default), \"small-music\" (fast) "
                             "or \"small-sfx\" (sound effects). Other values are an error."},
    "out_path": {"type": "string",
                 "description": "Output WAV path. Default: server out dir with a timestamped name."},
    "init_audio_path": {"type": "string",
                        "description": "Local WAV path to encode as starting latent (audio-to-audio). "
                                       "Combined with inpaint_range for inpainting."},
    "init_noise_level": {"type": "number",
                         "description": "σmax, minimum 0.01 (default 1.0). With init_audio_path also "
                                        "the init/noise mix; 0.4-0.8 typical for variation."},
    "inpaint_range": {"type": "string",
                      "description": "Inpaint range START,END in seconds (e.g. 5,10). Requires init_audio_path."},
    "negative_prompt": {"type": "string",
                        "description": "Things to avoid (web runtime extra; not in the macOS server)."},
}


def _object_schema(properties: dict, required: list[str] | None = None) -> dict:
    schema = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


TOOLS = [
    {
        "name": "sa3_templates_list",
        "description": "List the bundled generation templates (same templates.json the GUI uses): "
                       "id, label_en, label_zh, prompt, seconds, steps, cfg, and kind "
                       "(\"music\" templates suit medium/small-music, \"sfx\" suit small-sfx; "
                       "custom has no kind), plus facet metadata when present "
                       "(category, mood, genre, loop).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "sa3_generate_submit",
        "description": "Start generating audio with SA3 (background job). Returns a job_id "
                       "immediately; poll sa3_job_status until completed/failed. One job runs at a "
                       "time, extras queue. Prompt comes from `prompt` or `template_id` (see "
                       "sa3_templates_list). Parameter resolution: explicit argument > template value "
                       "> built-in constants (seconds 20, steps 8, cfg 1.0); seed default 42.",
        "inputSchema": _object_schema(_GEN_PROPERTIES),
    },
    {
        "name": "sa3_batch_submit",
        "description": "Submit N variants of one generation as a background batch (N = count, "
                       "1...16). Variants share one batch_id; variant 0 keeps the base seed, variant "
                       "i uses (seed + i*7919) mod 2^31-1. Outputs are <out_stem>-v1.wav ... "
                       "<out_stem>-vN.wav (count 1: <out_stem>.wav). Returns "
                       "{jobs: [{job_id, out_path, seed, variant_index}]} plus batch_id when count > 1.",
        "inputSchema": _object_schema({**_GEN_PROPERTIES, "count": {
            "type": "integer", "description": "Number of variants, 1...16 (required)."},
            "out_stem": {"type": "string",
                         "description": "Output stem (path prefix, .wav suffix optional). "
                                        "Mutually exclusive with out_path."}},
            required=["count"]),
    },
    {
        "name": "sa3_job_status",
        "description": "Poll a job submitted via sa3_generate_submit or sa3_batch_submit. Poll at "
                       "most every 2 seconds. States: queued, running, completed, failed.",
        "inputSchema": _object_schema({"job_id": {"type": "string",
                                                 "description": "Job id returned by a submit tool."}},
                                      required=["job_id"]),
    },
    {
        "name": "sa3_queue_status",
        "description": "List the persisted generation queue (generation-queue.json): counts by state "
                       "(queued/running/completed/failed), total, the queue file path, and one entry per "
                       "job. Outstanding jobs first, then newest finished. Optional batch_id filters "
                       "the entries (counts always describe the full queue). Queued jobs are "
                       "resubmitted after a server restart; interrupted running jobs report failed "
                       "with \"interrupted by restart\".",
        "inputSchema": _object_schema({"batch_id": {"type": "string",
                                                   "description": "Optional batch id filter."}}),
    },
    {
        "name": "sa3_job_cancel",
        "description": "Cancel one job by job_id. A queued job is removed from the queue (and "
                       "generation-queue.json) and never runs; a running job is marked failed with "
                       "error \"cancel requested\" and its subprocess is killed. Returns "
                       "{job_id, cancelled, state}: cancelled \"removed\", \"requested\" or \"none\".",
        "inputSchema": _object_schema({"job_id": {"type": "string",
                                                 "description": "Job id returned by a submit tool."}},
                                      required=["job_id"]),
    },
    {
        "name": "sa3_job_retry",
        "description": "Retry a failed job: resets it to queued with its frozen parameters and "
                       "re-runs it on the serial worker (same job_id, same out_path). Failed jobs "
                       "from before a restart are reset for the next launch.",
        "inputSchema": _object_schema({"job_id": {"type": "string",
                                                 "description": "Job to retry (must be failed)."}},
                                      required=["job_id"]),
    },
    {
        "name": "sa3_library_list",
        "description": "List the audio library (generated files tracked by the UI history plus "
                       "files in the library directory). Each entry: id/name (filename), source "
                       "(\"generated\" or \"imported\"), prompt/model when known, added_at "
                       "(ISO8601 file modification time), duration_seconds when probed. Newest "
                       "first. Optional `query` filters filename/prompt by substring, `model` "
                       "(medium/small-music/small-sfx) filters the generating model, `source` "
                       "filters generated/imported.",
        "inputSchema": _object_schema({
            "query": {"type": "string", "description": "Case-insensitive substring filter."},
            "model": {"type": "string", "description": "medium, small-music or small-sfx."},
            "source": {"type": "string", "description": "generated or imported."},
        }),
    },
    {
        "name": "sa3_library_import",
        "description": "Copy an audio file into the library (allowed: wav, aiff/aif, mp3, m4a). The "
                       "copy gets a uniquified name on collision and NO sidecar, so it lists as "
                       "source \"imported\". Returns the new entry.",
        "inputSchema": _object_schema({"path": {"type": "string",
                                               "description": "Path of the audio file to copy (~ expanded)."}},
                                      required=["path"]),
    },
    {
        "name": "sa3_library_save",
        "description": "Copy an audio file into the library WITH a provenance sidecar and return "
                       "the new entry (lists as \"generated\"). Optional `params` (prompt, seconds, "
                       "steps, cfg, seed, template_id, created_at, model) replaces the metadata "
                       "wholesale; omit it to inherit the source file's sidecar params.",
        "inputSchema": _object_schema({
            "path": {"type": "string", "description": "Path of the audio file to copy."},
            "params": {"type": "object", "description": "Optional provenance metadata.",
                       "properties": {
                           "prompt": {"type": "string"},
                           "seconds": {"type": "number"},
                           "steps": {"type": "number"},
                           "cfg": {"type": "number"},
                           "seed": {"type": "number"},
                           "template_id": {"type": "string"},
                           "created_at": {"type": "string", "description": "ISO8601 timestamp."},
                           "model": {"type": "string",
                                     "description": "medium, small-music or small-sfx."},
                       },
                       "additionalProperties": False},
        }, required=["path"]),
    },
    {
        "name": "sa3_export",
        "description": "Export an audio file to another format and/or a time range. Native WAV "
                       "handling (pure Python); other formats need a system ffmpeg. With `range` "
                       "START,END seconds the file is first cut to that range. out_path defaults "
                       "to the source stem + format extension next to the source (-trim inserted "
                       "with a range). Existing destinations are replaced unless overwrite is false.",
        "inputSchema": _object_schema({
            "path": {"type": "string", "description": "Source audio file (~ expanded)."},
            "format": {"type": "string", "description": f"One of {sorted(EXPORT_FORMATS)} (default wav)."},
            "out_path": {"type": "string", "description": "Destination path."},
            "range": {"type": "string", "description": "START,END seconds to cut first."},
            "overwrite": {"type": "boolean", "description": "Replace an existing destination (default true)."},
        }, required=["path"]),
    },
]

TOOL_NAMES = {tool["name"] for tool in TOOLS}


# ---------------------------------------------------------------------------
# entrypoint
# ---------------------------------------------------------------------------


def _acquire_queue_lock(queue_dir: Path):
    """Exclusive inter-process lock on the queue dir, held for the process
    lifetime (the queue file is a last-writer-wins snapshot, so two servers
    sharing a dir would lose updates and double-run jobs). None when another
    sa3-mcp instance owns it."""
    queue_dir.mkdir(parents=True, exist_ok=True)
    fh = open(queue_dir / "generation-queue.lock", "w")
    try:
        if os.name == "nt":
            import msvcrt
            fh.write(" ")
            fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sa3-mcp",
        description="MCP (stdio) server exposing SA3 generation to agents.")
    parser.add_argument("--out-dir", help="generated WAVs + default queue dir")
    parser.add_argument("--queue-dir", help="persisted generation queue dir")
    parser.add_argument("--library-dir", help="audio library directory")
    parser.add_argument("--fake-generate", action="store_true",
                        help="test seam: silent WAVs without the SA3 runtime")
    parser.add_argument("--version", action="version", version=f"sa3-mcp {VERSION}")
    args = parser.parse_args(argv)

    fake = args.fake_generate or os.environ.get("SA3_MCP_FAKE_GENERATE") in ("1", "true")
    out_dir = Path(args.out_dir or os.environ.get("SA3_MCP_OUT_DIR") or (OUTPUT_DIR / "mcp")).expanduser()
    queue_dir = Path(args.queue_dir or os.environ.get("SA3_QUEUE_DIR") or out_dir).expanduser()
    library_dir = Path(args.library_dir or os.environ.get("SA3_LIBRARY_DIR")
                       or (OUTPUT_DIR / "library")).expanduser()

    lock = _acquire_queue_lock(queue_dir)
    if lock is None:
        log(f"queue dir {queue_dir} is already owned by another sa3-mcp instance "
            "(use --queue-dir for parallel sessions)")
        return 1
    server = Server(out_dir=out_dir, queue_dir=queue_dir, library_dir=library_dir,
                    fake_generate=fake)
    server.jobs.configure_persistence(queue_dir)
    log(f"out dir: {out_dir}")
    log(f"queue file: {queue_dir / JobStore.QUEUE_FILE}"
        f" ({len(TEMPLATES['music']) + len(TEMPLATES['sfx'])} templates"
        f"{', FAKE generate on' if fake else ''})")
    for entry in server.jobs.restore():
        server.submit_generation({}, Path(entry["out_path"]), job_id=entry["id"], persisted=entry)
    server.run()
    server.jobs.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
