# SA3 版本、大小與量化備忘

## 大小
- macOS MLX runtime：約 8.4 GB（sm-music 1.3 GB + sm-sfx 1.3 GB + medium 5.9 GB + T5Gemma 541 MB）
- Windows/Linux TFLite runtime：
  - 只裝 sm-music：約 2 GB
  - 全模型：約 9–10 GB
- Audio Studio MCP CUDA：medium 約 10.4 GB，整體約 14 GB

## 量化 / 精度
- macOS MLX：DiT 預設 FP16，decoder 永遠 FP32，T5Gemma FP16；可切 fp32
- Windows TFLite：預設 w8a8（int8），可切 fp32 / w16a32 / w8a32
- CUDA 路徑：依 Audio Studio MCP / PyTorch 設定

## 依賴
- macOS MLX：mlx>=0.30, numpy>=1.24, sentencepiece>=0.2, huggingface_hub>=0.20, soundfile>=0.12, pillow>=10.0, gradio>=4.0
- Windows/Linux TFLite：ai_edge_litert>=2.2.0, numpy>=1.24, sentencepiece>=0.2, soundfile>=0.12, huggingface_hub>=0.20, gradio>=4.0, pillow>=10.0
- CUDA：Python 3.11, PyTorch CUDA, ffmpeg, Hugging Face 授權

## 一鍵安裝
- macOS/Linux：`./install.sh`
- Windows：`.\install.ps1`
- 安裝完成會自動啟動 UI

## 備註
- WSL2 不是必要，Windows 可原生執行
- medium 模型需要 Hugging Face 帳號並接受 `stabilityai/stable-audio-3-medium` 授權