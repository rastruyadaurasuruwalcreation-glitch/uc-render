# GitHub compatibility test: result (2026-12-10)
- Run: https://github.com/rastruyadaurasuruwalcreation-glitch/uc-render/actions/runs/48574163232 (workflow_dispatch, conclusion: success). The earlier run 48573864884 failed at workflow load: YAML syntax error on line 32 (unquoted ": " in a one-line run). Fixed with a block scalar.
- Runner: ubuntu-24.04 standard, public repo. 4 vCPU (Intel Xeon 6975P-C), 15.7 GB RAM. ffmpeg 6.1.1 (apt), three 0.187.0, playwright-core 1.65.1, chromium_headless_shell-1255.
- Timings: ffmpeg apt install 35.5 s; npm ci 2.1 s (rc 0, lockfile OK); Chromium install 3.5 s; render of 10 frames at 640x360 3.6 s; whole job about 55 s.
- Artifact: uc-compat-8f9057fbbcb42cd1, 132,602 bytes. The chunk sha256 matched the remote record. It decodes cleanly (-xerror): FFV1, 640x360, yuv444p, 10 frames.
- Task id: remote r_5dc5c0d6… vs local r_fa8d39e5… (MISMATCH, expected). The local fingerprint includes an extra browser folder (ffmpeg-1013) and the arch differs (aarch64 vs x86_64). Not yet portable: remote ids must be computed from the remote environment, or the fingerprint must drop non-render browser folders.
- Pixels vs local render: 4/10 frames bit-identical; overall PSNR 107 dB (min 103.5). Visually identical, not bit-identical.
