# Core reconciliation (13 Dec 2026)

Three copies existed before this change: Hark's sandbox core (`/workspace/uc_os`, v0.4.0-phaseB2, with tests and docs),
and two deployment copies in this repository at `00e426f5`: `uc_prod/` and `uc_compat/`. Measured with `diff -rq`.

## Differences found and how each was resolved

| File | sandbox vs `uc_prod` | sandbox vs `uc_compat` | Resolution |
|---|---|---|---|
| `uc/**` (all code) | identical | 4 files differ | Sandbox = `uc_prod` taken as canonical |
| `uc/analyze/segments.py` | identical | compat is SEG 1.0.0 (packet-count probe) | Canonical has SEG 1.1.0 (decoded PTS index; S01/S02 fix for pinned ffmpeg 8.1.4) |
| `uc/analyze/worker.py` | identical | compat lacks the 3-decimal seek fix | Canonical keeps the fix (S01/S02) |
| `uc/plan.py` | identical | compat lacks render-only-worker audio rule | Canonical keeps it (workers without audio, run 48994140010) |
| `uc/execplan.py` | identical | compat lacks render-only id check | Canonical keeps it |
| `uc.config.github.json` | prod lists `registry_local/production_profiles.json`, lacks `render_only_worker` | identical to sandbox | Canonical = sandbox version (no project registries in the core config). Per-project render config is now written to `core/uc.config.render.json` by `gh_render_run.py` |
| `schemas/`, `registry/`, `engine_env/*.json`, `tools.lock.json`, `tools/gh_gate.py`, `tools/gh_setup_ffmpeg.sh` | identical | identical | Kept |
| `uc_prod/registry_local/` | prod only | - | Project evidence (watch-escapement, sorting-station); archived, not core |
| `uc_prod/examples/` | prod only | - | Project data; archived. `sorting-station-v1` is tied to a private reference |
| `uc_compat/examples`, `fixtures`, `knowledge/niches/synthetic-test` | - | compat only | Superseded by the core's own fixtures and tests (same orbit fixture) |
| sandbox only: `tests/`, `fixtures/`, `docs/`, `templates/`, `tools/gh_render_run.py`, `tools/github_compat_*`, `knowledge/` (synthetic), `README.md`, `LIMITATIONS.md`, `CAPABILITIES.json` | - | - | Moved into `core/` (they existed only in the sandbox) |
| sandbox only: `STATE.md`, `NEXT_TASK.md` | - | - | Moved to `core/docs/history/` (superseded by `STATUS.md`) |
| sandbox only: `SHA256SUMS` | - | - | Removed (stale; package manifest and CI replace it) |
| sandbox `uc_os_local/kit/uc_kit2d.js`, `uc_kit3d.js`, `narrate.py` | - | - | Moved to `core/kit/` (niche-neutral); hard-coded ffmpeg path replaced by `UC_FFMPEG` or PATH |
| sandbox `uc_os_local/tools/ref_deep.py` | - | - | Moved to `core/tools/` (reference measurement); same ffmpeg fix |
| sandbox `kit/audio_stage.py`, `kit/escapement.*` | - | - | Not moved: coupled to the watch-escapement project (imports its lock times). A generic audio stage is a template gap |
| sandbox `tools/asr_words.py` | - | - | Not moved: whisper.cpp with a local model; replaced later by faster-whisper (docs/THIRD_PARTY.md) |

## Changes made while reconciling (each with a regression test, see STATUS.md)
- `tools/gh_render_run.py`: never uploads core code or workflows; may only add/update `core/examples/`, `core/registry_local/`, `core/uc.config.render.json`. It uploads each scene's whole folder (all of it is fingerprinted). A differing local core or workflow cannot overwrite the repository.
- `templates/github_render_workflow.yml` (and `.github/workflows/uc_render.yml`, the authoritative copy): paths `uc_prod/` -> `core/`, config `uc.config.render.json`. Batch cap unchanged (4).
- R01-R06 fixes: capability limits, cost-based auto engine choice, scene-folder fingerprint (threejs 1.2.0), contained paths, lock file synced, native proxy + frame size check.

## Checker corrections (ChatGPT audit of 65d4a372, 13 Dec 2026)
- Install check: full executable core + workflows pinned and required; GitHub readiness authenticated and separate from package integrity.
- threejs 1.3.0: real-path containment (symlinks), external browser requests blocked and fail the task.
- Render upload can no longer write workflows; declared original project assets pass the repo check.
- Planner registry cache keyed by object id handed stale registries to new configs (found while testing; R08).
- GUIDE: reference-first rule; implemented vs planned QC separated.
