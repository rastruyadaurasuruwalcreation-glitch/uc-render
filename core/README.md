# Universal Creator OS core — v0.5.0 (the one canonical core; repository overview in ../README.md)

Stdlib-only Python core + pluggable engine adapters. No database, no server, no dashboard.
Not a creative system yet: nothing here claims premium or approved video output.

## Requirements
- Python 3.12 (core: stdlib only; analyzer: engine_env/requirements-analyzer.txt), pinned ffmpeg 8.1.4 (engine_env/ffmpeg_pin.json via tools/gh_setup_ffmpeg.sh)
- For the `threejs` adapter: Node 22, `npm install --prefix engine_env` (three 0.187.0, playwright-core 1.65.1),
  then `npx --prefix engine_env playwright-core install chromium-headless-shell`. See `tools.lock.json`.

## What changed in v0.5.0
See ../STATUS.md and ../docs/RECONCILIATION.md (one core, regression tests R01-R06, threejs adapter 1.2.0).

## What changed in v0.3.0 (see docs/PHASE_B_REPORT.md)
- Production mode (`mode: production`): every mandatory requirement of the bound reference profile must be bound to
  shots or the project (`requirement_bindings`) and be satisfiable with DEMONSTRATED capabilities; otherwise
  `validate`/`run` fail and creative acceptance is refused. `mode: fixture` (default) keeps the old behaviour.
- Promotion evidence is verified against real records (registered adapter version, recorded passing test result,
  capability record, artifact referenced by that result). User authorization only via `uc approve --user-decision`.
- Reference profiles are validated for real (ids, times within the probed duration, frames, pointers, artifacts with
  sha256, honest evidence levels) and carry their artifacts immutably.
- `uc analyze`: a plugin-style reference analyzer (ffmpeg + stdlib; numpy/OpenCV when the configured
  `analyzer.python` has them) writing an immutable, versioned profile with contact sheets and measurement JSON.

## What changed in v0.2.0 (see docs/PHASE_A1_REPORT.md)
Manifests are `uc.manifest/1.1`: they must declare `niche_id` and `reference_profile: <id>@v<N>` (loaded from
`knowledge_root`), the final tier must equal `output` (scale 1, every frame), and `audio` is
`{path, policy: require_exact|pad_silence|trim_audio|pad_or_trim, tolerance_s, required}`. Every stage output is probed
before publish; `complete=true` only when chunks, visual and master are verified and none is flagged.
Capabilities count only with evidence (`registry/capability_registry.json`). One mutating command per project (lock).

## Machine config (`uc.config.json`, never committed; copy `uc.config.example.json`)
All machine paths live here, not in code or manifests. Manifests use project-relative paths or `root:<name>/...`.

## Commands (run from this folder, or set PYTHONPATH to it)
```
python -m uc --config uc.config.json validate  PROJECT/project.json [--tier final|proxy]
python -m uc --config uc.config.json plan      PROJECT/project.json
python -m uc --config uc.config.json calibrate PROJECT/project.json        # needed for chunking.mode=auto
python -m uc --config uc.config.json run       PROJECT/project.json --workers 2 [--tier proxy] [--archive]
python -m uc --config uc.config.json status    PROJECT/project.json [--deep] [--repair] [-v]
python -m uc --config uc.config.json archive   PROJECT/project.json
python -m uc --config uc.config.json gc        PROJECT/project.json
python -m uc --config uc.config.json github-prepare PROJECT/project.json --workers 4   # writes files only
python -m uc --config uc.config.json collect   PROJECT/project.json --from downloaded_artifacts/
python -m uc --config uc.config.json run-tasks PROJECT/project.json --task-ids r_...,r_... [--export DIR]
python -m uc --config uc.config.json resolve   PROJECT/project.json --task-id ID --decision keep_verified|quarantine
python -m uc --config uc.config.json context   PROJECT/project.json        # the niche/profile this project may read
python -m uc --config uc.config.json promote   record.json --evidence-root DIR --test-results results.json
python -m uc --config uc.config.json approve   --kind promotion|creative_acceptance|requirement_waiver --subject ID \
        --statement "the user's words" --user-decision [--project PROJECT/project.json]
python -m uc --config uc.config.json niche-init NICHE --title "..."
python -m uc --config uc.config.json analyze   clip.mp4 --niche NICHE --profile ID --label "..." [--start S --duration 30 --width 320] \
        [--annotations ann.json] [--no-cv]                         # writes knowledge_root/niches/NICHE/references/ID/v<N>/
python -m uc --config uc.config.json validate  PROJECT/project.json --requirements   # production requirement report
python tests/run_tests.py uc.config.json --out test_results.json [--evidence-dir DIR]   # T01-T37, B01-B03, A01-A06
python tools/github_compat_plan.py plan --config CFG --out DIR [--local-reference]      # bounded remote test plan, never runs remotely
python tests/audit_regression.py                                      # ported ChatGPT candidate tests
python tests/candidate_defects.py [candidate_dir]                     # candidate defect repro
python tests/impl_versions.py [--update]                              # impl-version guard
```
`run` is idempotent: rerun after any crash; verified outputs are kept, corrupt ones quarantined and re-rendered.

## Layout
- `uc/manifest.py` contract 1 · `uc/adapters/` contract 2 · `uc/backends/` contract 3 · `uc/store.py` contract 4
- `uc/plan.py` eligibility filter, chunking, per-stage dependency keys · `uc/finish.py` assembly, seam check, finishing, master
- `uc/media.py` output validation · `uc/capabilities.py` evidence registry · `uc/lock.py` project lock · `uc/knowledge.py` knowledge scopes
- `uc/production.py` production-mode requirement gate · `uc/evidence.py` promotion verifier · `uc/approvals.py` user-decision records
- `uc/analyze/` reference analyzer (`worker.py` measurement stages, `cuts.py`, `build.py` profile builder, `run.py`)
- `registry/` capability evidence, impl versions, analyzer capability/failure records · `knowledge/` scopes + one synthetic example profile · `docs/` reports
- `schemas/` versioned contracts · `fixtures/` original (non-reference) test scene, two orbit projects, a synthetic card project and synthetic knowledge · `tests/` automated tests

Machine config keys added in v0.3.0: `knowledge_root`, `analyzer.python` (an interpreter with numpy+OpenCV; optional), `test_results` (list).

Exit codes: 0 ok/complete · 1 error (message on stderr) · 2 incomplete or refused (`complete=false`) · 3 status not all verified · 4 project locked.

## Phase B2 commands (v0.4.0)
- `uc approve --kind execution_plan --project M --tier final --statement "<user's words>" --user-decision` — production renders need this plan.
- `uc inspect M --out DIR` then `uc approve --kind creative_acceptance --project M --inspection DIR/inspection.json ...`.
- `uc analyze-segments SRC --cache DIR --segment-s 60` — long references, cached and resumable.
- `uc semantic select --profile-dir P --src SRC --out DIR` / `uc semantic validate --file DIR/semantic_observations.json`.
- `python tools/github_compat_run.py prepare|run` — GitHub compatibility test (only after authorization).
