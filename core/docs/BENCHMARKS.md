# Phase A benchmarks (measured 2026-12-10, Hark sandbox: aarch64, 2 vCPU, no GPU)

> v0.2.0 note: these figures are from v0.1.0 (threejs adapter 1.0.0). They were NOT re-run for v0.2.0 (instruction). Small-fixture overhead of the A.1 output probes is +0.5–1 s per run (docs/test_results.json).

Progressive order: correctness (fixture) → 1 worker → 2 workers. 4 workers not run: no gain on 2 vCPU, shown below.

## Correctness fixture (original scene, 640x360@30, 135 frames, 7 chunks)
- Full run (render + assemble + master with soft captions): 12.9 s wall, 1 worker.

## REC01 shot S2 (PRIVATE reference-derived benchmark; 1280x720@30 final tier; 279 frames)
| | 1 worker | 2 workers |
|---|---|---|
| Render phase | 467.5 s | 436.0 s (-7%) |
| Median s/frame per worker | 1.38 | 2.63 |
| Max frame (5-sample motion blur) | 6.4 s | 10.6 s |
| Engine start per worker | 0.49 s | 0.72 s |
| Per-chunk scene setup (browser reused) | 0.27–0.29 s | 0.44–0.54 s |
| Encode, all chunks (FFV1) | 10.7 s | 17.2 s |
| Assemble + seam check | 20.0 s | 21.0 s |
| Master (x264 crf 18, threads=1 for determinism) | ~60 s | ~59 s |
| Total wall | 547 s | 516 s |
| Peak RSS (sampled 5 s) | 982 MB | 1,926 MB |
| Mean CPU | 167% | 182% |
- Chunking auto: calibration sampled 3 frames (1.41–6.88 s); target 120 s/chunk → 14 chunks of ≤20 frames.
- Storage: FFV1 yuv444p chunks 193.7 MB = 0.69 MB/frame (vs ~1.7 MB/frame PNG in REC01).
- Seams: 13 intra-shot chunk boundaries checked, 0 flagged.
- Determinism: all 16 outputs (14 chunks, visual, master) had identical content hashes between the 1-worker and 2-worker runs.
- Fidelity to original REC01 renders: PSNR 53.9 / 53.9 / 54.5 dB at frames 134, 250, 412 vs the original PNGs. The residual is attributed to the yuv444p intermediate (inferred, not isolated).

## Conclusions
- On 2 vCPU the renderer already uses ~1.7 cores, so a second local worker adds only 7%. Parallel speed must come from more machines (backends), not more local workers.
- The previous 26 s cold browser setup per run is now paid once per worker; per-chunk setup is ~0.3 s.
- Master encode with threads=1 is the largest fixed cost (60 s / 279 frames). Faster multi-threaded delivery encoding is possible if bit-exact masters across machines are not required (untested).
- Extrapolation (inferred, NOT measured): 10 min @30 fps = 18,000 frames × ~1.6 s ≈ 8 h on one 2-vCPU worker at 720p for a REC01-like scene; ≈ 8 h / N on N equal machines plus collection overhead.
