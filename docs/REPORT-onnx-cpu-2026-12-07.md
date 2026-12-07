# ONNX / Intel CPU route — field test on gu604vz (2026-12-07)

Machine: gu604vz-1014-1, Win11, i9-13900H (AVX2 + AVX-512), RTX 4080 Laptop, .NET SDK 10.0.404.

## Verdict: NOT usable today — two independent blockers in SeasonAudio 0.2.0

The only viable ONNX inference path is the community **SeasonAudio** .NET library
(`SeasonRealms/SeasonAudio`, NuGet `SeasonAudio 0.2.0`, MIT code / Stability Community weights).
Official Stability AI ships ONNX *weights* (`stabilityai/stable-audio-3-optimized/onnx/`,
23.5 GB) but **no ONNX-Runtime inference implementation** — they are tensorRT build feedstock.

### Blocker 1 — small-* variants: decoder latent-length bug (all params fail)

`Season.Audio.StableAudio.Generate` dies inside `DecodeAudio`:

```
ArgumentException: Length of memory (32768) must match product of dimensions (16896)
```

- Reproduced via both the alias route (`Models/stable-audio-3-small-sfx-onnx` junction)
  and `StableAudio.FromFiles(...)` with explicit paths — so it is not a layout problem.
- The allocated latent buffer is a fixed power-of-two (16384 / 32768) while the decoder
  input dims vary with `seconds`/`durationPaddingSeconds` (8704 / 13824 / 16896) —
  looks like the library passes a fixed/padded buffer where the dynamic SAME decoder
  expects the true latent length. Library bug, not a weights problem.
- Affects small-sfx (same-s `dec_dynamic_bf16.onnx`); small-music uses the same decoder
  family, expected to fail identically (not separately retested).

### Blocker 2 — medium: DiT external-data constants rejected by ONNX Runtime

`medium/sa3-m/dit.onnx` (5.8 GB, external-data format) fails at session creation:

```
OnnxRuntimeException: Node (/Unsqueeze) Op (Unsqueeze) [ShapeInferenceError]
Cannot parse data from external tensors ... tensor: /Constant_output_0
```

- Reproduced on ONNX Runtime **1.26.0 and 1.32.0** — not a version issue.
- ORT shape inference cannot read external-data *initializer constants*; the export puts
  constants in `dit.onnx_data`. Would need a re-export with inlined constants (onnx
  `extract_model`/`save_model` rewrite of a 5.8 GB graph) or a SeasonAudio fix.

## Setup notes (for whoever retries)

- `SeasonAudio 0.2.0` nuspec only depends on `Microsoft.ML.OnnxRuntime.Managed` —
  **the native `onnxruntime.dll` is NOT pulled transitively**; without adding
  `Microsoft.ML.OnnxRuntime` the process dies with `0xC0000005` in `NativeMethods..cctor`.
- Fresh Windows has **no NuGet sources configured** — `dotnet nuget add source
  https://api.nuget.org/v3/index.json -n nuget.org` is required before restore.
- Package targets **net10.0 only** — needs .NET SDK 10 (`winget Microsoft.DotNet.SDK.10`).
- Alias routing is quirky: `sa3-sm-sfx` wants `Models/stable-audio-3-small-sfx-onnx/`
  (junction to the `small-sfx/` bundle works); `medium`/`sa3-m` hardcode
  `Models/stable-audio-3-optimized` (the official repo layout, not the SeasonEngine layout).
  `StableAudio.FromFiles(dit, decoder, textEncoder, tokenizer.model,
  tokenizer_config.json, special_tokens_map.json, provider)` bypasses all of it.
- Weights: `SeasonEngine/stable-audio-3-onnx` on HF, ungated, ~3.2 GB per small variant,
  ~9 GB medium. NOTE: these are converted Stability weights redistributed by a third
  party — license-wise gray (the repo's own README advises against redistribution);
  fine for local experimentation, think twice before building a product on it.
- Working test harness left on the machine: `C:\Users\felix\sa3-onnx-test\`
  (Program.cs uses FromFiles; Models/ has junctions to `C:\Users\felix\sa3-onnx\{small-sfx,medium}`).

## AVX2 / AVX-512 answer

- i9-13900H has AVX2 and AVX-512; ONNX Runtime CPU EP picks kernels via CPUID automatically
  (MLAS) — instruction-set support is a non-issue. The blockers above are graph/library bugs,
  not ISA.

## What would unblock it

1. SeasonAudio fix for the decoder latent-length computation (small-*), or
2. a re-exported medium DiT with inlined constants + the same decoder fix.
Until then: Windows CPU-only users should use the **tflite route** (verified 9/9 E2E),
Windows NVIDIA uses **pytorch/CUDA** (verified end-to-end through the UI).
