param(
  [string]$Sa3Repo = "$env:USERPROFILE\stable-audio-3",
  [ValidateSet("auto", "gpu", "cpu")]
  [string]$Backend = "auto"
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  winget install astral-sh.uv
}
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  winget install Git.Git
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  winget install Gyan.FFmpeg
}

function Test-HuggingFaceLogin {
  try {
    $result = & uvx --from huggingface_hub hf auth whoami 2>&1
    if ($LASTEXITCODE -eq 0 -and $result) {
      return $true
    }
  } catch {
    return $false
  }
  return $false
}

function Ensure-HuggingFaceLogin {
  if (Test-HuggingFaceLogin) {
    Write-Host "Hugging Face: 已登入"
    return
  }

  Write-Host ""
  Write-Host "Hugging Face 尚未登入，或尚未接受模型授權。"
  Write-Host "請先完成以下步驟："
  Write-Host "1. 開啟 https://huggingface.co/stabilityai/stable-audio-3-medium"
  Write-Host "2. 點選 'Agree and access repository'"
  Write-Host "3. 執行：uvx --from huggingface_hub hf auth login"
  Write-Host ""

  $answer = Read-Host "是否現在貼上 Hugging Face token？(y/n)"
  if ($answer -eq "y" -or $answer -eq "Y") {
    $secureToken = Read-Host "請貼上 HF token" -AsSecureString
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
    $token = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    if ($token) {
      & uvx --from huggingface_hub hf auth login --token $token
      if (Test-HuggingFaceLogin) {
        Write-Host "Hugging Face：登入成功"
        return
      }
    }
  }

  Write-Host "請完成 Hugging Face 授權後，重新執行 .\install.ps1"
  exit 1
}

if (-not (Test-Path $Sa3Repo)) {
  git clone https://github.com/Stability-AI/stable-audio-3.git $Sa3Repo
}

$hasGpu = $false
if ($Backend -eq "gpu" -or $Backend -eq "auto") {
  if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    try { nvidia-smi | Out-Null; $hasGpu = $true } catch { $hasGpu = $false }
  }
}

if ($hasGpu -or $Backend -eq "gpu") {
  Ensure-HuggingFaceLogin
  Write-Host "→ Using Windows GPU (PyTorch/CUDA) route"
  Push-Location $Sa3Repo
  # `uv sync` has no --torch-backend flag (it exists only on `uv pip install`)
  # — passing it hard-errors. And upstream's cu126 index is linux-x86_64-only
  # (pyproject marker), so on Windows torch resolves from PyPI: the 216 MB
  # CPU-only wheel. Sync first, then replace torch with the CUDA build from
  # the PyTorch index, per upstream README's "CUDA Version" guidance.
  # Keep the versions in sync with upstream pyproject.toml (torch==2.7.1).
  # NOTE: a later plain `uv sync` reverts torch to the PyPI build — re-run
  # the uv pip line afterwards if you ever re-sync.
  uv sync --extra ui
  uv pip install torch==2.7.1 torchaudio==2.7.1 `
    --index-url https://download.pytorch.org/whl/cu126 `
    --reinstall-package torch --reinstall-package torchaudio
  Pop-Location
  $runtimeDir = $Sa3Repo
  $venvPython = Join-Path $runtimeDir ".venv\Scripts\python.exe"
} else {
  Write-Host "→ Using CPU (TFLite) route"
  $runtimeDir = Join-Path $Sa3Repo "optimized\tflite"
  Push-Location $runtimeDir
  .\install.bat
  Pop-Location
  $venvPython = Join-Path $runtimeDir ".venv\Scripts\python.exe"
  & $venvPython -m pip install "gradio>=6" pillow soundfile
}

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
# Write LF-only: run.bat's FOR /F keeps a trailing CR from CRLF files as part
# of the value, so SA3_PYTHON ends in \r and python is never found.
$envContent = "SA3_REPO=$runtimeDir`nSA3_PYTHON=$venvPython`n"
[IO.File]::WriteAllText((Join-Path $repoRoot ".sa3-ui.env"), $envContent)

Write-Host "Install complete. Launching UI..."
$env:SA3_REPO = $runtimeDir
$env:SA3_PYTHON = $venvPython
& $venvPython (Join-Path $repoRoot "ui\sa3_template_ui.py")