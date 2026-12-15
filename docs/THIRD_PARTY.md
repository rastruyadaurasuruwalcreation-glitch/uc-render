# Third-party repositories and dependencies

Licences re-checked on 13 Dec 2026 through the GitHub licence API (`/repos/{owner}/{repo}/license`) and npm/PyPI metadata.
"Pinned" = the exact commit or version this repository was checked against. "Used" means used in this repository today.
Nothing below is vendored (copied) into the repository except where stated.

## Used now (installed or followed)

| Name | Pinned | Licence (re-checked) | What we learned | What we use | What we do not use, and why |
|---|---|---|---|---|---|
| agentsmd/agents.md | d001185d792eb6402a58e4cbef1c228b309ec25d | MIT | AGENTS.md is a plain-markdown README for coding agents at the repo root: dev environment, testing instructions, PR rules; "fix any test or type errors until the whole suite is green"; "add or update tests for the code you change" | The format: our `AGENTS.md` | Their website code |
| DietrichGebert/ponytail | 2f9ecb8af28c4a9382bf2004710a1b1078dc1ffb (reviewed 10 Dec; HEAD 13 Dec is 5cc61361, not re-reviewed) | MIT | Smallest complete change: skip unneeded features, reuse codebase/stdlib/installed deps, no speculative abstraction, never cut validation/security/data-loss handling, report what was skipped | Rules summarised with attribution in `AGENTS.md` and the `uc-coding` skill | No code (it is instructions only) |
| obra/superpowers | 522986dabe61efd8bee711a6ffe30df679cf6195 | MIT | Method: design -> written plan with exact files and verification steps -> RED-GREEN-REFACTOR TDD -> code review that blocks on critical issues -> verification before completion ("evidence over claims") | Principles written independently into `AGENTS.md` and `uc-coding` | The plugin, hooks, subagent harness and telemetry: overlapping pack, not needed for two AIs with fixed roles |
| anthropics/skills (`skills/skill-creator`) | c82f95bc9d46711013adb11f692bcd915f559ce0 | Apache-2.0 (per-skill LICENSE.txt; repo root has no licence file) | A skill is a folder with `SKILL.md` whose YAML frontmatter has `name` + `description` (the description decides when it triggers); keep the body focused; test skills with real prompts and iterate | Skill format for the 4 package skills (`name`/`description` frontmatter, checked by `verify_install.py`) | Its eval scripts and viewer: not needed yet |
| mrdoob/three.js (npm `three`) | 0.187.0 (package-lock, sha512) | MIT | - | 3D rendering in scene pages | - |
| microsoft/playwright (npm `playwright-core`) | 1.65.1 (package-lock); browser chromium-headless-shell build 1255 | Apache-2.0 | - | Headless browser driver for the threejs adapter | Full `playwright` test runner |
| FFmpeg (BtbN/FFmpeg-Builds static GPL build) | n8.1.4-6-gb017be31ff, release autobuild-2026-12-09-12-43, sha256 in `core/engine_env/ffmpeg_pin.json` | GPL (build); FFmpeg LGPL/GPL | - | Downloaded at run time, sha256-verified (`core/tools/gh_setup_ffmpeg.sh`); never vendored or modified | - |
| Blender (official release, Blender Foundation) | 4.5.18 LTS linux-x64 tarball, sha256 `1109ac2261edee8d1074283ddefc6f150a7590e1d6c73ac00144ce64cc81ffad` in `core/engine_env/blender_pin.json` (checked 15 Dec 2026 against download.blender.org/release/Blender4.5/blender-4.5.18.sha256) | GPL-2.0-or-later (the program); our scripts that drive it are MIT, and rendered output belongs to its author | Headless Cycles CPU render with OpenImageDenoise works on the free x64 runner; official Linux builds are x64 only | Downloaded at run time, sha256-verified (`core/tools/gh_setup_blender.sh`), tarball cached with actions/cache; never vendored or modified; used only by `core/stages/asset_blender` and `.github/workflows/uc_asset_build.yml` | Add-ons, Eevee/GPU (no GPU on free runners), Geometry Nodes assets |
| numpy / opencv-python-headless | 2.5.5 / 5.1.0.95 (`core/engine_env/requirements-analyzer.txt`) | BSD-3 / Apache-2.0 (PyPI metadata) | - | Reference analyzer | - |
| rany2/edge-tts | cb000db4fc6ca508faf482ca4aa889f225835622 (HEAD checked) | NOASSERTION (licence API cannot classify it): UNVERIFIED | - | `core/kit/narrate.py` imports it when narration is generated (not installed by CI) | Voice output rights for monetised use: UNVERIFIED |

## Selected, not installed yet (Step 2+; recorded so the choice is pinned)

| Name | Checked | Licence | What we learned | Plan | Test that proves improvement |
|---|---|---|---|---|---|
| SYSTRAN/faster-whisper | 6cb639e70786aea42b9233006ae60eaf07190bdb; PyPI 1.2.1 | MIT (model weights: separate licence, UNVERIFIED) | CTranslate2 reimplementation of Whisper, int8 on CPU, word timestamps, VAD; up to ~4x faster than openai/whisper at the same accuracy (their benchmark, not ours) | Captions + word timing + reference transcripts, private material local first; pinned in a lockfile when the caption job is added | Word timing within +/-1 frame of edge-tts word boundaries on a fixture; CPU seconds per audio minute measured |
| juliangarnier/anime (npm `animejs`) | bfe397900d3a6309f39c82213e82b86d54a9b0bb; npm 5.0.1 | MIT | Timelines with explicit time control are what frame-exact rendering needs: render frame i by seeking to i/fps, never by wall-clock playback | Candidate single timeline library for kit templates | Deterministic seek test: frame N identical whatever order frames are seeked; only one library is installed |
| greensock/GSAP (npm `gsap`) | 5e6c35ff8eedea12d4f229129def635277d8b0f2; npm 3.15.1 | "Standard 'no charge' license" (custom, not OSI; licence API: none) | Same timeline/seek model | Alternative to anime.js only after the licence and deterministic-seek checks | Same test |

## Not used (and why)
ECC, mattpocock/skills, gstack, BMAD, GSD, spec-kit, OpenSpec: overlapping process packs; our manifest/plan is the spec.
andrej-karpathy-skills: no licence (nothing copied). UI design packs: not video. openai/whisper: faster-whisper covers it.
Babylon.js (second 3D engine), MoviePy (FFmpeg covers it), Remotion (overlap + company licence), GUI studios, GPU models (no GPU on free runners).
OpenMontage, Concat (AGPL): study only, no code copied. Bake-off candidates (HyperFrames, Revideo, Manim, Godot) are not Step 1.

## Assets
Fonts: none in `main` (the URW Nimbus files remain only on the archive branch; licence UNVERIFIED).
Music: none in the repository.
