# SA3 MCP server (`sa3-mcp`)

`ui/sa3_mcp.py` exposes SA3 generation to agents over MCP (stdio), the
same idea as the macOS app's `sa3-mcp` (`../swift-mlx-sa3-medium`,
`docs/MCP.md` there). It speaks newline-delimited JSON-RPC 2.0 on
stdin/stdout, carries protocol frames only on stdout (all logs go to
stderr), and needs no Gradio: it runs on the system `python3` and drives
the same external SA3 runtime the web UI uses.

It shares paths, settings, runtime resolution, the template catalog, the
history store and the generation runner with the UI through
`ui/sa3_core.py`, so the two surfaces cannot drift.

## Mount in an agent harness (stdio)

The harness spawns the process per session; there is no port and no
token. This server is **stdio-only**: it listens on no network interface,
so nothing on the LAN can reach it and no API key is needed (the trust
boundary is the local process that spawns it). Do not front it with an
HTTP bridge without adding authentication first.

Example `mcp.json` entry (omp style):

```json
{
  "mcpServers": {
    "sa3": {
      "type": "stdio",
      "command": "python3",
      "args": ["/absolute/path/to/sa3-medium/ui/sa3_mcp.py"],
      "enabled": true,
      "timeout": 60000
    }
  }
}
```

Transport framing: newline-delimited JSON-RPC 2.0. Protocol versions:
`2025-11-25`, `2025-06-18`, `2025-03-26`, `2024-11-05` (the server echoes
the client's version when supported, else answers `2025-06-18`).

## Configuration

| Flag / env | Default | Meaning |
|---|---|---|
| `--out-dir DIR` / `SA3_MCP_OUT_DIR` | `<data>/output/mcp` | Generated WAVs and the default queue dir. |
| `--queue-dir DIR` / `SA3_QUEUE_DIR` | out dir | Directory holding `generation-queue.json`. |
| `--library-dir DIR` / `SA3_LIBRARY_DIR` | `<data>/output/library` | Audio library directory. |
| `SA3_TEMPLATES_JSON` | repo `templates.json` | Explicit template catalog path. |
| `SA3_REPO` / `SA3_PYTHON` | `settings.json` `sa3_repo`, else platform default | SA3 runtime (same resolution as the UI). |
| `--fake-generate` / `SA3_MCP_FAKE_GENERATE=1` | off | **Test seam only**: writes silent WAVs without the runtime. Never enable for real generation. |
| `SA3_DATA_DIR` | repo root | Relocates output/history/settings (tests, portable installs). |

`<data>` is `SA3_DATA_DIR` when set, else the repository root.

The queue dir is exclusively locked per process (`generation-queue.lock`):
a second server pointed at the same dir exits with a clear stderr message
instead of double-running jobs or losing queue updates. Give parallel
sessions their own `--queue-dir`.

## Tools

Tool results carry the payload as a JSON text block; object payloads are
also returned as `structuredContent`. Validation and lookup failures are
tool results with `isError: true`; JSON-RPC errors are reserved for
protocol problems (unknown method `-32601`, malformed JSON `-32700`,
unknown tool `-32602`).

### `sa3_templates_list`

Array of `{id, label_en, label_zh, prompt, seconds, steps, cfg, kind?,
category?, mood?, genre?, loop?}` from the bundled catalog: 71 returned
entries from 72 catalog rows (39 music + 33 sfx; the `custom` starter
exists in both sections and is returned once). `kind` is `"music"` or
`"sfx"`; the `custom` starter has none. `structuredContent` wraps it as
`{"templates": [...]}`.

### `sa3_generate_submit`

Starts a background generation and returns `{job_id}` immediately.

| Argument | Notes |
|---|---|
| `prompt` | Required unless `template_id` resolves to a template with a prompt. |
| `template_id` | Fills prompt/seconds/steps/cfg; explicit arguments win. |
| `seconds` | 3...120 (the runtime's range). |
| `steps` | 1...16. |
| `cfg` | Classifier-free guidance scale, 0...10. |
| `seed` | Default 42. |
| `model` | `medium` (default), `small-music`, `small-sfx`. Codec pairing is fixed per model. |
| `out_path` | WAV path; default timestamped name in the out dir. |
| `init_audio_path` | Audio-to-audio starting latent. |
| `init_noise_level` | σmax, minimum 0.01 (default 1.0). |
| `inpaint_range` | `START,END` seconds; requires `init_audio_path`. |
| `negative_prompt` | Things to avoid (web-runtime extra, not in the macOS server). |

Defaults resolve as: explicit argument > template value > constants
(seconds 20, steps 8, cfg 1.0).

### `sa3_batch_submit`

Submits `count` (1...16) variants. Variant 0 keeps the base seed;
variant `i` uses `(seed + i*7919) mod 2^31-1`. Outputs are
`<out_stem>-v1.wav` … (count 1: `<out_stem>.wav`, no batch fields).
Returns `{jobs: [{job_id, out_path, seed, variant_index}], batch_id?}`.

### `sa3_job_status`

`{job_id}` → `{job_id, kind, state, stage?, progress?, step?,
total_steps?, out_path?, error?}`. States: `queued`, `running`,
`completed`, `failed`. Poll at most every 2 s. Stages come from the
runtime log (`T5Gemma encode`, `conditioning`, `sampling`, `decode +
WAV`, `done`); the MLX runtime prints no per-step lines, so `step` stays
unknown there.

### `sa3_queue_status`

Counts by state, `total`, `queue_file`, and one entry per job
(outstanding first, then newest finished). Optional `batch_id` narrows
the entries only. Jobs are mirrored to `generation-queue.json` on every
transition; queued jobs are resubmitted after a restart with their
original ids and interrupted running jobs reconcile to `failed`
(`interrupted by restart`).

### `sa3_job_cancel`

Queued → removed from the queue and the file (`cancelled: "removed"`).
Running → marked failed with `cancel requested` and its subprocess is
killed (`cancelled: "requested"`). Finished → `cancelled: "none"`.

### `sa3_job_retry`

A failed job returns to `queued` with its frozen parameters (same
`job_id`, same `out_path`). A failed job that only exists in the
persisted file is reset for the next launch
(`retry: "requeued_for_next_launch"`).

### `sa3_library_list`

`{entries, dir, count}` (text block: just the entries array). Entries are
files tracked by the UI history plus files in the library dir:
`{id, name, source, prompt?, model?, added_at?, duration_seconds?}`,
newest first. Optional `query` (filename/prompt substring), `model`
(`medium`/`small-music`/`small-sfx`), `source` (`generated`/`imported`).

### `sa3_library_import` / `sa3_library_save`

Copy an audio file (`wav`, `aiff`/`aif`, `mp3`, `m4a`) into the library.
Import writes no sidecar (lists as `imported`); save writes a provenance
sidecar and accepts optional `params` (`prompt`, `seconds`, `steps`,
`cfg`, `seed`, `template_id`, `created_at`, `model`). Name collisions
uniquify (`name-2.wav`). Both register a history record so the file also
shows up in the web UI's library tab.

### `sa3_export`

Copy/convert an audio file, optionally cutting `range` `START,END`
seconds first. WAV→WAV is pure Python; every other format (or a non-WAV
source) needs a system `ffmpeg`. Returns `{path, format, source, bytes,
duration_seconds?, range?}`; `overwrite: false` refuses an existing
destination.

## Not ported (no matching capability in this repo)

| Swift tool | Why |
|---|---|
| `sa3_weights_status` | Weight bundles belong to the external SA3 runtime; this app does not manage them. |
| `sa3_download_weights` | Same: the runtime's installer owns downloads. |
| `sa3_cloud_status` | This app has no hosted cloud backend (local runtimes only). |

## Workflow example

```text
client → {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"my-agent","version":"0"}}}
server ← {"id":1,"jsonrpc":"2.0","result":{"capabilities":{"tools":{"listChanged":false}},"protocolVersion":"2025-06-18","serverInfo":{"name":"sa3-mcp","version":"0.1.0"}}}
client → {"jsonrpc":"2.0","method":"notifications/initialized"}
client → {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"sa3_generate_submit","arguments":{"template_id":"lofi","seconds":8}}}
server ← {…"structuredContent":{"job_id":"A121EDC0-…"}}
client → {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"sa3_job_status","arguments":{"job_id":"A121EDC0-…"}}}
server ← {…"state":"running","stage":"sampling","progress":0.6 …}
… poll ≥ 2 s …
server ← {…"state":"completed","stage":"done","progress":1.0,"out_path":"/…/sa3-20261219-213644-afd26069.wav"}
```

## Limits

- One job at a time (FIFO); extras report `queued`.
- Jobs persist across restarts (generation only): queued jobs are
  resubmitted on launch, interrupted running jobs become failed.
- On stdin EOF the server stops taking queued work and cancels the
  running job so its subprocess dies with the server (queued jobs stay
  queued for the next launch).
- MCP outputs land in the out dir and are separate from the UI history;
  `sa3_library_save` imports one into the library (and thus the UI).
- Generation needs a configured SA3 runtime with downloaded weights;
  a missing runtime fails the job with an actionable error, never the
  server.

## Tests

```bash
npm run test:mcp     # python3 -m unittest discover -s tests/mcp -v
```

The suite covers the protocol handshake, the tool surface, the persisted
queue, cancel/retry, restart reconciliation, the library and export, all
through the fake generation seam; the Playwright suite covers the real
runtime end to end.
