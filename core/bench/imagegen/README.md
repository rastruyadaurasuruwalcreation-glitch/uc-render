# CPU image-generation benchmark (workstream C)

Runs in GitHub Actions (`.github/workflows/uc_imagegen_bench.yml`), one job per configuration plus a repro job each
and a report job. Nothing here is production code; it measures.

| Config | Runtime | Model | Settings |
|---|---|---|---|
| A | stable-diffusion.cpp release `master-1262-a288875` (linux x64 zip, sha256 pinned) | `Green-Sky/SD-Turbo-GGUF` `sd_turbo-f16-q8_0.gguf` (+ `madebyollin/taesd`) | steps 1/2/4, cfg 1, euler_a, `--rng cpu`, with and without TAESD |
| B | `openvino-genai==2026.5.1.0` | `OpenVINO/LCM_Dreamshaper_v7-int8-ov` | steps 4/6/8, guidance 8.0 (model card) |
| B2 | `openvino-genai==2026.5.1.0` | `rupeshs/sdxl-turbo-openvino-int8` (pre-converted IR; tokenizers converted on runner) | steps 1/2/4, guidance 0.0 |
| C | stable-diffusion.cpp (same release) | `leejet/Z-Image-Turbo-GGUF` Q4_K + `unsloth/Qwen3-4B-Instruct-2507-GGUF` Q4_K_M + FLUX `ae.safetensors` (Comfy-Org mirror, ungated) | 8 steps, cfg 1, 512² and 1024×576, few images |

Files: `models.json` (pinned revisions + sha256), `prompts.json` (original prompt set, seeds), `fetch.py` (download + verify),
`bench.py` (one job), `report.py` (tables, determinism, GrabCut cutout heuristic, contact sheets).
Model files are downloaded in CI and cached with actions/cache; they are never committed.
