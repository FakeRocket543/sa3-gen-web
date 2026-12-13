# Security policy — read before exposing this UI

## ⚠️ This UI has **no authentication**. Keep it on localhost.

`ui/sa3_template_ui.py` launches Gradio bound to `127.0.0.1` by default
(`GRADIO_SERVER_NAME`, line ~1506, `share=False`). There is **no login,
no token, and no per-user isolation** — anyone who can reach the port can:

- spawn generation subprocesses (`subprocess.Popen` into the SA3 runtime,
  `:772`) and burn your GPU/CPU for hours,
- read, batch-download (zip), and **delete** files under `output/`
  (`delete_selected`, `:849` — `unlink` + `shutil.rmtree` of archive dirs,
  path-checked to stay inside `OUTPUT_DIR` but not authenticated),
- overwrite `settings.json` (including the SA3 runtime path) via Settings.

Path checks (`_safe_output_path`) limit damage to `OUTPUT_DIR`; they do
**not** make network exposure safe.

### Do not do this

```bash
export GRADIO_SERVER_NAME=0.0.0.0   # ❌ unauthenticated remote control of your machine
./run.sh                             # ❌ likewise: no port forwarding, no --share, no public URL
```

### If you must reach it remotely

Put it behind something that authenticates — e.g. an SSH tunnel
(`ssh -L 7860:127.0.0.1:7860 your-host`), a reverse proxy with auth
(basic-auth / OAuth), or a VPN. Never expose port 7860 directly to the
internet or an untrusted LAN, and never set `share=True`.

## Reporting a vulnerability

Open a private security advisory on the repository (GitHub →
Security → Report a vulnerability), or contact the maintainer privately.
Please do not file public issues for exploitable flaws. Include: affected
file/function, reproduction steps, and impact. Maintainer will confirm,
then coordinate a fix before disclosure.

## Scope notes

- Secrets: `HF_TOKEN` / Hugging Face login is used only by the installers
  on your machine; nothing is sent anywhere by this UI itself — it shells
  out to a local SA3 runtime. `.sa3-ui.env` and `settings.json` are
  gitignored; never commit them.
- Output files (`output/archive/...`, `history.jsonl`) may contain your
  prompts and generated audio — treat the data dir as private.
