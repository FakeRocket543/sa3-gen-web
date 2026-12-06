#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$REPO_ROOT/.sa3-ui.env" ]; then
  # shellcheck disable=SC1091
  # tr strips CR so a CRLF-re-saved env file cannot poison the paths.
  source <(tr -d '\r' < "$REPO_ROOT/.sa3-ui.env")
fi

# Platform-aware default runtime, mirroring install.sh: Apple Silicon uses
# the MLX runtime, everything else falls back to TFLite. Only applies when
# neither .sa3-ui.env nor the environment already provide SA3_REPO.
if [ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
  DEFAULT_RUNTIME="mlx"
else
  DEFAULT_RUNTIME="tflite"
fi

SA3_REPO="${SA3_REPO:-$HOME/stable-audio-3/optimized/$DEFAULT_RUNTIME}"
SA3_PYTHON="${SA3_PYTHON:-$SA3_REPO/.venv/bin/python}"

export SA3_REPO SA3_PYTHON
"$SA3_PYTHON" "$REPO_ROOT/ui/sa3_template_ui.py"