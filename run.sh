#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$REPO_ROOT/.sa3-ui.env" ]; then
  # shellcheck disable=SC1091
  # tr strips CR so a CRLF-re-saved env file cannot poison the paths.
  source <(tr -d '\r' < "$REPO_ROOT/.sa3-ui.env")
fi

SA3_REPO="${SA3_REPO:-$HOME/stable-audio-3/optimized/tflite}"
SA3_PYTHON="${SA3_PYTHON:-$SA3_REPO/.venv/bin/python}"

export SA3_REPO SA3_PYTHON
"$SA3_PYTHON" "$REPO_ROOT/ui/sa3_template_ui.py"