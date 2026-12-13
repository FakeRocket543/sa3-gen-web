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
- Working test harness left on the test machine (local only, not in this repo):
  a `sa3-onnx-test\` directory whose Program.cs uses FromFiles, with Models/
  junctions pointing at a sibling `sa3-onnx\{small-sfx,medium}` weights tree.

## Retry round — official ONNX weights (same day, later)

Retried with **official** `stabilityai/stable-audio-3-optimized/onnx/` files
(ungated) instead of the SeasonEngine-converted bundle:

| Combination | Result |
|---|---|
| official small-sfx (`dit_fp16.onnx` + `same-s/dec_bf16_limiter.onnx` + `t5gemma/encoder.onnx`) | model **loads** in ORT (init ~28 s), then **same decoder latent-length bug** — proves Blocker 1 is in SeasonAudio code, not the weights |
| official medium `dit_fp16.onnx` (4 MB graph + 2.9 GB `.data`) | ✅ **loads in ORT 1.32** — official export has external initializers but zero external Constant tensors, unlike the SeasonEngine export that ORT rejects |
| official `same-l/dec_fp16_limiter.onnx` | ❌ custom op `samel:diff_attn_swa` not registered — official SAME-L decoder cannot run on vanilla ORT |
| official medium DiT + SeasonEngine `same-l/dec_dynamic_triton_swa.onnx` | test staged, not yet run (terminal session died mid-retry) |

Note the official onnx/ tree also has precision variants per model
(`dit.onnx`/`dit_bf16.onnx`/`dit_fp16.onnx`/`dit_fp8*.onnx`, `dec/enc_*_limiter.onnx`,
`legacy/` subdirs) — the earlier "23.5 GB feedstock" description undersells it;
these look like a real multi-precision ONNX release, just without a runtime.

### Bonus discovery: official `cpu-amx/` engines

The same repo ships **`cpu-amx/`** — Stability's own torch-free C++/Intel-AMX
inference engines (`.so` + weight blobs, bf16/int8 DiT/decoder/encoder/T5).
**Linux x86-64 only, requires AMX (Xeon Sapphire Rapids/EMR, `amx_tile`+`amx_int8`+`amx_bf16`)**;
non-AMX CPUs fall back to fp32-class speed and the README says rebuild from
`optimized/cpu-amx/build/` for other ISAs. i9-13900H has no AMX → not applicable
to gu604vz, but it IS the official answer for Xeon CPU servers.

## AVX2 / AVX-512 answer

- i9-13900H has AVX2 and AVX-512; ONNX Runtime CPU EP picks kernels via CPUID automatically
  (MLAS) — instruction-set support is a non-issue. The blockers above are graph/library bugs,
  not ISA.

## What would unblock it

1. SeasonAudio fix for the decoder latent-length computation (small-*), or
2. a re-exported medium DiT with inlined constants + the same decoder fix.
Until then: Windows CPU-only users should use the **tflite route** (verified 9/9 E2E),
Windows NVIDIA uses **pytorch/CUDA** (verified end-to-end through the UI).


## Final combo test — CLOSED 2026-12-08

The last untested combination — official medium `dit_fp16.onnx` (loads cleanly in ORT) +
SeasonEngine `same-l/dec_dynamic_triton_swa.onnx` — was run on gu604vz:

```
[init] 26194 ms
GEN FAIL: ArgumentException: Length of memory (16384) must match product of dimensions (11264).
```

The same latent-length bug hits `DecodeAudio` for the same-l decoder too — it is in
SeasonAudio's shared decode path, independent of decoder variant or weight source.
**SeasonAudio 0.2.0 is conclusively unusable for SA3 generation on every tested path.**
No further combos are worth trying; the fix has to come from upstream (SeasonEngine/SeasonAudio).
