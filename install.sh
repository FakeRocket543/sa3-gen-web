#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
SA3_REPO="${SA3_REPO:-$HOME/stable-audio-3}"
UI_PYTHON="${SA3_PYTHON:-}"

# 1. Install uv if missing
if ! command -v uv >/dev/null 2>&1; then
  echo "→ Installing uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

# 2. Clone stable-audio-3 if missing
if [ ! -d "$SA3_REPO" ]; then
  echo "→ Cloning stable-audio-3..."
  git clone https://github.com/Stability-AI/stable-audio-3.git "$SA3_REPO"
fi

# 3. Choose runtime by platform / GPU
if [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
  RUNTIME="mlx"
elif command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  RUNTIME="pytorch-gpu"
else
  RUNTIME="tflite"
fi

echo "→ Using runtime: $RUNTIME"

# 4. Install runtime
if [ "$RUNTIME" = "pytorch-gpu" ]; then
  cd "$SA3_REPO"
  # upstream-documented command: the pyproject already pins torch to the
  # cu126 index on linux x86_64, so plain `uv sync` IS the CUDA install.
  # (`uv sync` has no --torch-backend flag — that flag only exists on
  # `uv pip install`; passing it here hard-errors.)
  uv sync --extra ui
  # HF auth: all stable-audio-3-* pytorch weights are gated:auto. `hf auth
  # whoami` succeeding does not prove repo access — the account must also
  # click "Agree" on each repo page. Warn loudly instead of letting the
  # first generation fail with an opaque log line.
  if [ -z "$HF_TOKEN" ] && ! uvx --from huggingface_hub hf auth whoami >/dev/null 2>&1; then
    echo ""
    echo "⚠️  Hugging Face login not detected. The pytorch route downloads GATED weights."
    echo "   1. Click 'Agree' on https://huggingface.co/stabilityai/stable-audio-3-medium"
    echo "      (and stable-audio-3-small-music / small-sfx if you use them)"
    echo "   2. Then run:  uvx --from huggingface_hub hf auth login"
    echo "      (or export HF_TOKEN=... before launching the UI)"
    echo ""
  else
    echo "⚠️  Reminder: HF login alone is not enough — click 'Agree' on each"
    echo "   stabilityai/stable-audio-3-* repo page or downloads 403."
  fi
  RUNTIME_DIR="$SA3_REPO"
elif [ "$RUNTIME" = "mlx" ]; then
  RUNTIME_DIR="$SA3_REPO/optimized/mlx"
  cd "$RUNTIME_DIR"
  ./install.sh --python 3.11 -y
else
  RUNTIME_DIR="$SA3_REPO/optimized/tflite"
  cd "$RUNTIME_DIR"
  ./install.sh --python 3.11 -y
fi

# 5. Install UI extras into the optimized-runtime venv (mlx/tflite — both use
# `uv venv --seed`, so pip exists; the pytorch-gpu venv already has gradio
# via the `ui` extra)
if [ "$RUNTIME" != "pytorch-gpu" ]; then
  "$RUNTIME_DIR/.venv/bin/python" -m pip install -q "gradio>=6" pillow soundfile
fi

# 6. Write a local launcher config
cat > "$REPO_ROOT/.sa3-ui.env" <<EOF
SA3_REPO="$RUNTIME_DIR"
SA3_PYTHON="$RUNTIME_DIR/.venv/bin/python"
EOF

echo ""
echo "✓ Install complete. Launching UI..."
exec "$REPO_ROOT/run.sh"