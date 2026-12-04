"""SA3 簡易模板 Web UI（分頁版：音樂 / 音效 / 高品質音樂）

給一般使用者：
- 分頁選擇「音樂 / 音效 / 高品質音樂」
- 每頁只需：選模板 → 寫需求 → 按生成
- 進階參數預設收合
- 模板自帶建議參數，可批次生成多個變化

啟動：
  SA3_REPO=/path/to/sa3_repo/optimized/mlx \
  SA3_PYTHON=/path/to/sa3_repo/optimized/mlx/.venv/bin/python \
  python ui/sa3_template_ui.py
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import time
from pathlib import Path

import gradio as gr

REPO = Path(os.environ.get("SA3_REPO", "/Users/fl/projets/ace-step/bench/sa3_repo/optimized/mlx")).resolve()
PYTHON = os.environ.get("SA3_PYTHON", str(REPO / ".venv" / "bin" / "python"))
SA3_SCRIPT = REPO / "scripts" / "sa3_mlx.py"
OUTPUT_DIR = REPO / "output" / "gradio"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

TEMPLATES_FILE = Path(__file__).resolve().parents[1] / "templates.json"


def _coerce(v):
    if isinstance(v, dict):
        return {
            "prompt": v.get("prompt", ""),
            "hint": v.get("hint", ""),
            "seconds": float(v.get("seconds", 10)),
            "steps": int(v.get("steps", 8)),
            "cfg": float(v.get("cfg", 1.0)),
            "negative": v.get("negative", ""),
        }
    return {"prompt": v, "hint": "", "seconds": 10, "steps": 8, "cfg": 1.0, "negative": ""}


def _load_templates():
    if TEMPLATES_FILE.exists():
        raw = json.loads(TEMPLATES_FILE.read_text(encoding="utf-8"))
        music = {k: _coerce(v) for k, v in raw.get("music", {}).items()}
        sfx = {k: _coerce(v) for k, v in raw.get("sfx", {}).items()}
    else:
        music = {"自訂需求": _coerce("")}
        sfx = {"自訂需求": _coerce("")}
    return music, sfx


MUSIC_TEMPLATES, SFX_TEMPLATES = _load_templates()

ALL_TEMPLATES = {}
ALL_TEMPLATES.update(MUSIC_TEMPLATES)
ALL_TEMPLATES.update(SFX_TEMPLATES)


def apply_template(name):
    meta = ALL_TEMPLATES.get(name, ALL_TEMPLATES["自訂需求"])
    return (
        meta["prompt"],
        meta["hint"],
        meta["seconds"],
        meta["steps"],
        meta["cfg"],
        meta["negative"],
    )


def build_command(prompt, model, decoder, seconds, steps, seed, cfg, negative, sigma, out_path):
    cmd = [PYTHON, str(SA3_SCRIPT),
           "--prompt", prompt,
           "--dit", model,
           "--decoder", decoder,
           "--seconds", str(seconds),
           "--steps", str(steps),
           "--seed", str(seed),
           "--out", str(out_path)]
    if cfg != 1.0:
        cmd += ["--cfg", str(cfg)]
    if negative and negative.strip():
        cmd += ["--negative-prompt", negative.strip()]
    if sigma != 1.0:
        cmd += ["--init-noise-level", str(sigma)]
    return cmd


def _slugify(text, limit=40):
    return "".join(c if c.isalnum() else "_" for c in text.lower())[:limit].strip("_") or "out"


HISTORY_FILE = OUTPUT_DIR / "history.jsonl"


def _append_history(record):
    with HISTORY_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _render_history(limit=10):
    if not HISTORY_FILE.exists():
        return "尚無歷史紀錄。"
    rows = []
    with HISTORY_FILE.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    rows = rows[-limit:][::-1]
    parts = []
    for r in rows:
        ts = r.get("ts", "")
        prompt = r.get("prompt", "")
        model = r.get("model", "")
        files = r.get("files", [])
        file_list = "".join(
            f'<div style="font-size:12px;opacity:.7">{Path(f).name}</div>' for f in files
        )
        parts.append(
            f'<div style="padding:8px;border-bottom:1px solid #eee">'
            f'<div style="font-weight:600">{ts} · {model}</div>'
            f'<div style="font-size:13px;opacity:.9">{prompt}</div>'
            f'{file_list}'
            f'<div style="font-size:11px;opacity:.6">archive: {r.get("archive_dir", "")}</div>'
            f'</div>'
        )
    return "".join(parts) if parts else "尚無歷史紀錄。"


def _run_one(prompt, model, decoder, seconds, steps, seed, cfg, negative, sigma, out_path):
    cmd = build_command(prompt, model, decoder, seconds, steps, seed, cfg, negative, sigma, out_path)
    proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, timeout=600)
    log = "執行指令：\n" + " ".join(cmd) + "\n\n" + proc.stdout
    if proc.stderr:
        log += "\n[stderr]\n" + proc.stderr
    return proc.returncode, log


def generate(prompt, template_name, seconds, model, decoder, steps, seed_mode, seed, cfg, negative, sigma, batch_count=1):
    meta = ALL_TEMPLATES.get(template_name)
    if meta and meta["prompt"] and not (prompt or "").strip():
        prompt = meta["prompt"]
    if not (prompt or "").strip():
        return "", [], "⚠️ 請輸入需求或選擇模板。", "", _render_history()
    batch_count = max(1, min(int(batch_count or 1), 8))
    ts = int(time.time())
    slug = _slugify(prompt)
    archive_dir = OUTPUT_DIR / "archive" / f"{ts}_{slug}"
    archive_dir.mkdir(parents=True, exist_ok=True)
    (archive_dir / "prompt.txt").write_text(prompt.strip(), encoding="utf-8")
    meta_info = {
        "template": template_name,
        "model": model,
        "decoder": decoder,
        "seconds": seconds,
        "steps": steps,
        "cfg": cfg,
        "negative": negative,
        "sigma": sigma,
        "batch_count": batch_count,
        "seed_mode": seed_mode,
        "base_seed": seed,
    }
    (archive_dir / "meta.json").write_text(json.dumps(meta_info, ensure_ascii=False, indent=2), encoding="utf-8")
    files = []
    logs = []
    base_seed = int(seed) if (seed_mode == "fixed" and seed) else random.randint(0, 2**31 - 1)
    for i in range(batch_count):
        seed_i = base_seed + i if seed_mode == "fixed" else random.randint(0, 2**31 - 1)
        suffix = f"{slug}_{seed_i}_{ts}_{i+1}" if batch_count > 1 else f"{slug}_{seed_i}_{ts}"
        out_path = archive_dir / f"{suffix}.wav"
        code, log = _run_one(prompt, model, decoder, seconds, steps, seed_i, cfg, negative, sigma, out_path)
        logs.append(log)
        if code != 0:
            continue
        if not out_path.exists():
            continue
        files.append(out_path)
    if not files:
        return "", [], "❌ 未產生任何檔案，請查看執行紀錄。", "\n".join(logs), _render_history()
    if len(files) == 1:
        download_files = [str(files[0])]
    else:
        download_files = [str(f) for f in files]
    players = []
    for f in files:
        url = f"/gradio_api/file={f}"
        players.append(
            f'<div style="margin-bottom:10px"><div style="font-size:12px;opacity:.7;margin-bottom:4px">{f.name}</div>'
            f'<audio controls preload="metadata" src="{url}" style="width:100%"></audio></div>'
        )
    _append_history({
        "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)),
        "prompt": prompt,
        "template": template_name,
        "model": model,
        "decoder": decoder,
        "seconds": seconds,
        "steps": steps,
        "cfg": cfg,
        "negative": negative,
        "sigma": sigma,
        "archive_dir": str(archive_dir),
        "files": [str(f) for f in files],
    })
    return "\n".join(players), download_files, f"✅ 完成 {len(files)} 個檔案", "\n".join(logs), _render_history()


def _make_tab(model_key, label, desc, templates, default_seconds, history_md):
    with gr.Tab(label):
        gr.Markdown(f"### {desc}\n\n**1 選模板　2 描述需求　3 按生成**　（模板會自動帶入建議參數）")
        with gr.Row():
            template = gr.Dropdown(choices=list(templates.keys()), value="自訂需求", label="模板")
            hint = gr.Markdown(templates["自訂需求"]["hint"])
        prompt = gr.Textbox(label="描述需求（可修改模板）", lines=3)
        with gr.Row():
            seconds = gr.Slider(3, 120, value=default_seconds, step=1, label="長度（秒）")
            batch = gr.Slider(1, 6, value=1, step=1, label="批次數量")
        with gr.Accordion("進階設定", open=False):
            with gr.Row():
                decoder = gr.Dropdown(choices=["same-s", "same-l"], value="same-s" if model_key != "medium" else "same-l", label="解碼器")
                steps = gr.Slider(1, 16, value=8, step=1, label="steps")
                cfg = gr.Slider(0, 10, value=1.0, step=0.1, label="CFG")
                sigma = gr.Slider(0.01, 2.0, value=1.0, step=0.01, label="σmax")
            with gr.Row():
                seed_mode = gr.Radio(["random", "fixed"], value="random", label="Seed")
                seed = gr.Number(value=42, label="Seed", precision=0)
            negative = gr.Textbox(label="負面描述", lines=2)
        btn = gr.Button("生成", variant="primary")
        status = gr.Markdown("")
        player = gr.HTML(value="<div style='padding:12px;border:1px dashed #d0d0d0;border-radius:12px;text-align:center;color:#666'>尚未生成，按上方「生成」開始。</div>", label="播放")
        download = gr.Files(label="下載檔案")
        with gr.Accordion("執行紀錄", open=False):
            log = gr.Textbox(label="Log", lines=10)
        template.change(
            fn=apply_template,
            inputs=template,
            outputs=[prompt, hint, seconds, steps, cfg, negative],
        )
        btn.click(
            fn=lambda prompt, tmpl, seconds, decoder, steps, seed_mode, seed, cfg, neg, sigma, batch: generate(
                prompt, tmpl, seconds, model_key, decoder, steps, seed_mode, seed, cfg, neg, sigma, batch),
            inputs=[prompt, template, seconds, decoder, steps, seed_mode, seed, cfg, negative, sigma, batch],
            outputs=[player, download, status, log, history_md],
        )


with gr.Blocks(title="SA3 簡易生成器") as demo:
    gr.Markdown("# 🎵 SA3 簡易生成器\n選分頁 → 選模板 → 按生成。模板會自動帶入建議參數。")
    history_md = gr.Markdown(_render_history())
    _make_tab("sm-music", "音樂（快速）", "音樂（sm-music，速度快）", MUSIC_TEMPLATES, 10, history_md)
    _make_tab("sm-sfx", "音效", "音效（sm-sfx，速度快）", SFX_TEMPLATES, 5, history_md)
    _make_tab("medium", "高品質音樂", "高品質音樂（medium，較慢但品質更好）", MUSIC_TEMPLATES, 10, history_md)

if __name__ == "__main__":
    demo.launch(server_name="127.0.0.1", server_port=7860, share=False,
                allowed_paths=[str(OUTPUT_DIR), str(REPO)])