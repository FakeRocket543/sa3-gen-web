# SA3 Template UI — 一鍵安裝與執行

## 環境需求

### macOS（Apple Silicon）
- macOS 13+，Apple Silicon（M1/M2/M3/M4）
- Python 3.11（由 uv 自動安裝）
- uv
- ffmpeg（選用，MP3 / exotic WAV 後製需要）
- 磁碟：約 8 GB（模型 + runtime）
- 記憶體：8 GB 以上

### Windows（x64）
- Windows 10/11 x64
- NVIDIA GPU（CUDA 路徑）或 CPU（TFLite 路徑）
- Python 3.11
- uv
- ffmpeg（選用）
- 磁碟：CPU 約 8 GB；CUDA/PyTorch 約 14 GB
- GPU：NVIDIA 8 GB VRAM 以上（CUDA 路徑）

### Linux
- x86_64 或 ARM64
- Python 3.11
- uv
- ffmpeg（選用）
- CPU 路徑使用 TFLite

## 一鍵安裝

### macOS / Linux（一鍵安裝並啟動）

```bash
chmod +x install.sh
./install.sh
```

### Windows PowerShell（一鍵安裝並啟動）

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
.\install.ps1
```

安裝完成後會自動啟動 UI。若要手動重啟：

- macOS / Linux：`./run.sh`
- Windows：`.\run.bat`

## Hugging Face 授權（Windows GPU 路徑必要）

1. 開啟 https://huggingface.co/stabilityai/stable-audio-3-medium
2. 點選 `Agree and access repository`
3. 執行：
   ```powershell
   uvx --from huggingface_hub hf auth login
   ```
4. 或在 `install.ps1` 執行時直接貼上 token

安裝腳本會檢查登入狀態；若未登入，會提示你完成授權後重新執行。

## 說明

- macOS Apple Silicon 預設使用 `optimized/mlx`（Metal GPU）。
- Windows/Linux 預設使用 `optimized/tflite`（CPU）。
- Windows + NVIDIA GPU 可使用 PyTorch/CUDA 路徑：
  - `install.ps1` 會自動偵測 GPU
  - 或手動使用 Audio Studio MCP：
    - `uvx --python 3.11 --torch-backend cu126 audio-studio-mcp setup`
    - `uvx --python 3.11 --torch-backend cu126 audio-studio-mcp --web 8765`
- medium 模型需要 Hugging Face 帳號並接受 `stabilityai/stable-audio-3-medium` 授權。

## 已驗證

- macOS Apple Silicon：MLX CPU/GPU 推論、Gradio UI、模板生成、批次生成、歷史/檔案庫
- Linux x86_64（WSL2 Ubuntu）：TFLite CPU 推論、5s 音訊生成成功（1.81× realtime）
- Windows x64（2026-12-07 實測，RTX 4080 Laptop）：pytorch+CUDA 端到端生成、Gradio UI、TFLite CPU 路線 Playwright 全數通過