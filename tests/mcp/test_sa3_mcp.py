"""MCP server tests: protocol, job queue, tools.

Run from the repo root:

    python3 -m unittest discover -s tests/mcp -v

The module points SA3_DATA_DIR at a throwaway directory before importing
`sa3_mcp`, so history/library/settings writes never touch the real checkout.
Generation runs through the fake runner (`SA3_MCP_FAKE_GENERATE=1`): a real
runtime is not required, and the Playwright suite covers the real one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="sa3_mcp_test_"))
os.environ["SA3_DATA_DIR"] = str(TMP)
os.environ["SA3_MCP_FAKE_GENERATE"] = "1"
sys.path.insert(0, str(REPO / "ui"))

import sa3_mcp  # noqa: E402


def tearDownModule() -> None:
    shutil.rmtree(TMP, ignore_errors=True)


def silent_wav(path: Path, seconds: float = 0.2) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(44100 * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\x00\x00\x00\x00" * frames)
    return path


def wait_for(predicate, timeout: float = 10.0, interval: float = 0.02):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("condition not met within timeout")


class ServerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="case_", dir=TMP))
        self.server = sa3_mcp.Server(
            out_dir=self.dir / "out", queue_dir=self.dir / "queue",
            library_dir=self.dir / "library", fake_generate=True)
        self.server.jobs.configure_persistence(self.dir / "queue")
        self._next_id = 0

    def rpc(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        request = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            request["params"] = params
        response = self.server.handle(json.dumps(request))
        self.assertIsNotNone(response)
        return json.loads(response)

    def call(self, name: str, arguments: dict) -> dict:
        response = self.rpc("tools/call", {"name": name, "arguments": arguments})
        result = response["result"]
        return result


class ProtocolTests(ServerTestCase):
    def test_initialize_negotiates_version_and_reports_tools_capability(self):
        response = self.rpc("initialize", {"protocolVersion": "2025-03-26"})
        result = response["result"]
        self.assertEqual(result["protocolVersion"], "2025-03-26")
        self.assertEqual(result["serverInfo"]["name"], "sa3-mcp")
        self.assertIn("tools", result["capabilities"])

    def test_unknown_protocol_version_falls_back(self):
        response = self.rpc("initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(response["result"]["protocolVersion"], "2025-06-18")

    def test_notifications_get_no_response(self):
        self.assertIsNone(self.server.handle(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})))

    def test_parse_error_and_unknown_method(self):
        self.assertEqual(json.loads(self.server.handle("{nope"))["error"]["code"], -32700)
        response = self.rpc("tools/nope")
        self.assertEqual(response["error"]["code"], -32601)

    def test_tools_list_exposes_the_aligned_surface(self):
        names = {tool["name"] for tool in self.rpc("tools/list")["result"]["tools"]}
        self.assertEqual(names, {
            "sa3_templates_list", "sa3_generate_submit", "sa3_batch_submit",
            "sa3_job_status", "sa3_queue_status", "sa3_job_cancel",
            "sa3_job_retry", "sa3_library_list", "sa3_library_import",
            "sa3_library_save", "sa3_export",
        })

    def test_unknown_tool_is_a_jsonrpc_error(self):
        response = self.rpc("tools/call", {"name": "sa3_nope", "arguments": {}})
        self.assertEqual(response["error"]["code"], -32602)


class TemplateTests(ServerTestCase):
    def test_templates_list_matches_catalog(self):
        result = self.call("sa3_templates_list", {})
        entries = json.loads(result["content"][0]["text"])
        self.assertEqual(len(entries), 71)  # 72 entries minus the duplicate custom
        self.assertEqual(len({e["id"] for e in entries}), len(entries))
        self.assertEqual(len(result["structuredContent"]["templates"]), len(entries))
        custom = next(e for e in entries if e["id"] == "custom")
        self.assertNotIn("kind", custom)
        music = next(e for e in entries if e["id"] == "lofi")
        self.assertEqual(music["kind"], "music")
        self.assertIn("zh-Hant", sa3_mcp.TEMPLATES["music"][0]["label"])
        sfx = next(e for e in entries if e["id"] == "sfx-thunder")
        self.assertEqual(sfx["kind"], "sfx")
        self.assertIn("category", sfx)


class GenerationTests(ServerTestCase):
    def _wait_state(self, job_id: str, state: str = "completed") -> dict:
        def probe():
            result = self.call("sa3_job_status", {"job_id": job_id})
            payload = json.loads(result["content"][0]["text"])
            return payload if payload.get("state") == state else None
        return wait_for(probe)

    def test_generate_submit_runs_a_fake_job_end_to_end(self):
        result = self.call("sa3_generate_submit", {"prompt": "rainy lofi", "seconds": 3})
        job_id = json.loads(result["content"][0]["text"])["job_id"]
        done = self._wait_state(job_id)
        self.assertEqual(done["state"], "completed")
        out = Path(done["out_path"])
        self.assertTrue(out.is_file())
        self.assertTrue(out.with_suffix(".json").is_file())  # provenance sidecar

    def test_template_supplies_prompt_and_parameters(self):
        result = self.call("sa3_generate_submit", {"template_id": "lofi", "model": "small-music"})
        job_id = json.loads(result["content"][0]["text"])["job_id"]
        done = self._wait_state(job_id)
        self.assertEqual(done["state"], "completed")
        entry = next(e for e in self.server.jobs.persisted_snapshot() if e["id"] == job_id)
        self.assertTrue(entry["prompt"])
        self.assertEqual(entry["model"], "small-music")

    def test_unknown_template_and_bad_model_are_tool_errors(self):
        result = self.call("sa3_generate_submit", {"template_id": "nope"})
        self.assertTrue(result["isError"])
        result = self.call("sa3_generate_submit", {"prompt": "x", "model": "huge"})
        self.assertTrue(result["isError"])

    def test_seconds_outside_runtime_range_is_rejected(self):
        result = self.call("sa3_generate_submit", {"prompt": "x", "seconds": 600})
        self.assertTrue(result["isError"])
        self.assertIn("120", result["content"][0]["text"])

    def test_batch_submit_names_variants_and_derives_seeds(self):
        result = self.call("sa3_batch_submit", {"prompt": "batch", "count": 3,
                                                "seed": 42, "seconds": 3,
                                                "out_stem": str(self.dir / "take")})
        payload = json.loads(result["content"][0]["text"])
        self.assertIn("batch_id", payload)
        self.assertEqual([j["seed"] for j in payload["jobs"]],
                         [42, 42 + 7919, (42 + 2 * 7919) % sa3_mcp.MAX_SEED])
        self.assertEqual([Path(j["out_path"]).name for j in payload["jobs"]],
                         ["take-v1.wav", "take-v2.wav", "take-v3.wav"])
        for job in payload["jobs"]:
            self.assertEqual(self._wait_state(job["job_id"])["state"], "completed")

    def test_batch_count_one_has_no_batch_fields(self):
        result = self.call("sa3_batch_submit", {"prompt": "one", "count": 1, "seconds": 3})
        payload = json.loads(result["content"][0]["text"])
        self.assertNotIn("batch_id", payload)
        self.assertNotIn("variant_index", payload["jobs"][0])

    def test_non_integer_count_is_an_error(self):
        result = self.call("sa3_batch_submit", {"prompt": "x", "count": 2.5})
        self.assertTrue(result["isError"])

    def test_batch_out_stem_with_dot_keeps_variants_distinct(self):
        payload = json.loads(self.call("sa3_batch_submit", {
            "prompt": "dotted", "count": 3, "seconds": 3,
            "out_stem": str(self.dir / "take.v2")})["content"][0]["text"])
        names = [Path(j["out_path"]).name for j in payload["jobs"]]
        self.assertEqual(names, ["take.v2-v1.wav", "take.v2-v2.wav", "take.v2-v3.wav"])

    def test_restored_job_keeps_created_at_and_invalid_entries_fail(self):
        queue_dir = self.dir / "queue2"
        queue_dir.mkdir(parents=True)
        created = "2026-01-02T03:04:05Z"
        (queue_dir / "generation-queue.json").write_text(json.dumps({"jobs": [
            {"id": "KEEP-1", "prompt": "keep", "out_path": str(self.dir / "keep.wav"),
             "seconds": 3, "steps": 8, "cfg": 1.0, "seed": 42, "model": "small-music",
             "state": "queued", "created_at": created},
            {"id": "BAD-1", "state": "queued", "created_at": created},
        ]}), encoding="utf-8")
        fresh = sa3_mcp.Server(out_dir=self.dir / "out", queue_dir=queue_dir,
                               library_dir=self.dir / "library", fake_generate=True)
        fresh.jobs.configure_persistence(queue_dir)
        queued = fresh.jobs.restore()
        self.assertEqual([e["id"] for e in queued], ["KEEP-1"])
        persisted = {e["id"]: e for e in fresh.jobs.persisted_snapshot()}
        self.assertEqual(persisted["BAD-1"]["state"], "failed")
        job_id = fresh.submit_generation({}, Path(queued[0]["out_path"]),
                                         job_id="KEEP-1", persisted=queued[0])
        wait_for(lambda: fresh.jobs.snapshot(job_id)["state"] == "completed")
        self.assertEqual(fresh.jobs.snapshot(job_id)["created_at"], created)

    def test_shutdown_cancels_running_and_keeps_queued(self):
        store = self.server.jobs
        started = threading.Event()

        def work(job_id):
            started.set()
            event = store.cancel_event(job_id)
            while not event.is_set():
                time.sleep(0.01)
            raise RuntimeError("cancel requested")

        running = store.submit("generate", work)
        queued = store.submit("generate", lambda _jid: None)
        self.assertTrue(started.wait(5))
        store.shutdown(timeout=5)
        self.assertEqual(store.snapshot(running)["state"], "failed")
        self.assertEqual(store.snapshot(queued)["state"], "queued")

    def test_queue_lock_is_exclusive(self):
        lock_dir = self.dir / "locked"
        first = sa3_mcp._acquire_queue_lock(lock_dir)
        self.assertIsNotNone(first)
        self.assertIsNone(sa3_mcp._acquire_queue_lock(lock_dir))
        first.close()
        again = sa3_mcp._acquire_queue_lock(lock_dir)
        self.assertIsNotNone(again)
        again.close()

    def test_queue_status_counts_and_persists(self):
        result = self.call("sa3_generate_submit", {"prompt": "queued", "seconds": 3})
        job_id = json.loads(result["content"][0]["text"])["job_id"]
        self._wait_state(job_id)
        status = json.loads(self.call("sa3_queue_status", {})["content"][0]["text"])
        self.assertGreaterEqual(status["total"], 1)
        self.assertEqual(status["queued"] + status["running"]
                         + status["completed"] + status["failed"], status["total"])
        self.assertTrue(Path(status["queue_file"]).is_file())
        self.assertTrue(any(e["job_id"] == job_id for e in status["entries"]))

    def test_job_cancel_and_retry(self):
        store = self.server.jobs
        release = threading.Event()
        started = threading.Event()

        def blocked(_job_id):
            started.set()
            release.wait(5)

        first = store.submit("generate", blocked)
        second = store.submit("generate", lambda _job_id: None)
        self.assertTrue(started.wait(5))
        self.assertEqual(store.cancel(second)["cancelled"], "removed")
        self.assertEqual(store.cancel(first)["cancelled"], "requested")
        release.set()
        wait_for(lambda: store.snapshot(first)["state"] == "failed")
        self.assertEqual(store.snapshot(first)["error"], "cancel requested")
        outcome = store.retry(first)
        self.assertEqual(outcome["retry"], "requeued")
        wait_for(lambda: store.snapshot(first)["state"] in ("completed", "failed"))
        self.assertIsNone(store.cancel("missing"))

    def test_restart_reconciles_and_resubmits(self):
        queue_dir = self.dir / "queue"
        entry = {
            "id": "RESTART-1", "prompt": "after restart", "out_path": str(self.dir / "restart.wav"),
            "seconds": 3, "steps": 8, "cfg": 1.0, "seed": 42, "model": "small-music",
            "state": "queued", "created_at": sa3_mcp.now_iso(),
        }
        interrupted = dict(entry, id="RESTART-2", state="running")
        queue_dir.mkdir(parents=True, exist_ok=True)
        (queue_dir / "generation-queue.json").write_text(
            json.dumps({"jobs": [entry, interrupted]}), encoding="utf-8")

        fresh = sa3_mcp.Server(out_dir=self.dir / "out", queue_dir=queue_dir,
                               library_dir=self.dir / "library", fake_generate=True)
        fresh.jobs.configure_persistence(queue_dir)
        queued = fresh.jobs.restore()
        self.assertEqual([e["id"] for e in queued], ["RESTART-1"])
        persisted = {e["id"]: e for e in fresh.jobs.persisted_snapshot()}
        self.assertEqual(persisted["RESTART-2"]["state"], "failed")
        self.assertEqual(persisted["RESTART-2"]["error"], "interrupted by restart")

        job_id = fresh.submit_generation({}, Path(entry["out_path"]),
                                         job_id=entry["id"], persisted=persisted["RESTART-1"])
        self.assertEqual(job_id, "RESTART-1")
        wait_for(lambda: fresh.jobs.snapshot(job_id)["state"] == "completed")


class LibraryTests(ServerTestCase):
    def test_import_list_and_export(self):
        src = silent_wav(self.dir / "incoming" / "snip.wav", 1.0)
        imported = json.loads(self.call("sa3_library_import", {"path": str(src)})["content"][0]["text"])
        self.assertEqual(imported["source"], "imported")
        listing = self.call("sa3_library_list", {})
        structured = listing["structuredContent"]
        self.assertEqual(structured["count"], 1)
        self.assertEqual(structured["entries"][0]["name"], "snip.wav")
        self.assertAlmostEqual(structured["entries"][0]["duration_seconds"], 1.0, places=2)

        exported = json.loads(self.call(
            "sa3_export", {"path": str(src), "range": "0.2,0.7",
                           "out_path": str(self.dir / "trim.wav")})["content"][0]["text"])
        self.assertEqual(exported["range"], "0.2,0.7")
        with wave.open(exported["path"]) as w:
            self.assertAlmostEqual(w.getnframes() / w.getframerate(), 0.5, places=2)

        with self.assertRaises(sa3_mcp.ToolError):
            self.server.tool_export({"path": str(src), "out_path": str(self.dir / "trim.wav"),
                                    "overwrite": False})

    def test_save_with_params_writes_sidecar_and_history(self):
        src = silent_wav(self.dir / "incoming" / "keep.wav")
        saved = json.loads(self.call("sa3_library_save", {
            "path": str(src),
            "params": {"prompt": "saved prompt", "model": "small-sfx", "seconds": 3},
        })["content"][0]["text"])
        self.assertEqual(saved["source"], "generated")
        self.assertEqual(saved["prompt"], "saved prompt")
        self.assertEqual(saved["model"], "small-sfx")
        sidecar = json.loads((self.dir / "library" / "keep.json").read_text())
        self.assertEqual(sidecar["source"], "generated")

    def test_import_uniquifies_against_existing_sidecar(self):
        lib = self.server.library_dir
        lib.mkdir(parents=True, exist_ok=True)
        (lib / "snip.json").write_text(json.dumps({"prompt": "OLD PROVENANCE",
                                                  "model": "small-sfx"}))
        src = silent_wav(self.dir / "incoming" / "snip.wav")
        entry = json.loads(self.call("sa3_library_import", {"path": str(src)})["content"][0]["text"])
        self.assertEqual(entry["name"], "snip-2.wav")
        self.assertNotEqual(entry.get("prompt"), "OLD PROVENANCE")
        self.assertEqual(json.loads((lib / "snip.json").read_text())["prompt"], "OLD PROVENANCE")

    def test_export_to_source_is_guarded_and_range_clamps(self):
        src = silent_wav(self.dir / "same.wav", 1.0)
        payload = json.loads(self.call("sa3_export", {"path": str(src)})["content"][0]["text"])
        self.assertEqual(payload["path"], str(src))
        guarded = self.call("sa3_export", {"path": str(src), "range": "0.2,0.5",
                                          "out_path": str(src)})
        self.assertTrue(guarded["isError"])
        with wave.open(str(src)) as w:
            self.assertAlmostEqual(w.getnframes() / w.getframerate(), 1.0, places=2)
        clamped = json.loads(self.call("sa3_export", {
            "path": str(src), "range": "0.1,10"})["content"][0]["text"])
        with wave.open(clamped["path"]) as w:
            self.assertAlmostEqual(w.getnframes() / w.getframerate(), 0.9, places=2)

    def test_import_rejects_unsupported_extension(self):
        bad = self.dir / "note.txt"
        bad.write_text("x")
        result = self.call("sa3_library_import", {"path": str(bad)})
        self.assertTrue(result["isError"])


class StdioPurityTests(unittest.TestCase):
    def test_stdout_carries_only_protocol_frames(self):
        env = dict(os.environ, SA3_DATA_DIR=str(TMP), SA3_MCP_FAKE_GENERATE="1")
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "ui" / "sa3_mcp.py"), "--fake-generate"],
            cwd=str(REPO), env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert proc.stdin and proc.stdout and proc.stderr
        try:
            init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18"}}
            proc.stdin.write(json.dumps(init) + "\n")
            proc.stdin.flush()
            first = json.loads(proc.stdout.readline())
            self.assertEqual(first["id"], 1)
            self.assertEqual(first["result"]["serverInfo"]["name"], "sa3-mcp")
            proc.stdin.close()
            proc.wait(timeout=10)
            self.assertIn("sa3-mcp:", proc.stderr.read())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if stream:
                        stream.close()
                except OSError:
                    pass


if __name__ == "__main__":
    unittest.main()
