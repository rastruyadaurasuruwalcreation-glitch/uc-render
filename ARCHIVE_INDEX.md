# Archive: uc-render as of main@00e426f5 (13 Dec 2026)

This branch is the frozen pre-consolidation state of `main`. Nothing here is active:
all workflow files were moved from `.github/workflows/` to `archived_workflows/`, so none can run.
The single canonical core now lives in `core/` on `main` (see `STATUS.md` there).

## What was archived and why

| Path | What it was | Why archived |
|---|---|---|
| `uc_prod/` | Production deployment copy of the core + examples (sorting-station-v1, watch-escapement, watch-escapement-stageA) + `registry_local/` | Code identical to the canonical core; replaced by `core/`. Examples are project data, not core |
| `uc_compat/` | Older core copy + synthetic orbit fixture for the GitHub compatibility test | Older than canonical (differs in `analyze/segments.py`, `analyze/worker.py`, `execplan.py`, `plan.py`); replaced by CI on `core/` |
| `uc_preview/` | Eighth Server side channel (scene HTML v1/v2/v3, fonts, velocity experiment, copied adapter) | Bypassed the core (no manifest/plan/store); side channels are stopped |
| `archived_workflows/uc_preview.yml`, `uc_style.yml` | Side-channel render workflows | Side channels stopped |
| `archived_workflows/uc_compat.yml` | Compat test workflow | Superseded by `ci.yml` |
| `archived_workflows/uc_render.yml` | Production render workflow (paths under `uc_prod/`, batch cap 4) | Regenerated on main from `core/templates/github_render_workflow.yml` with `core/` paths |
| 6 probe workflows (below) | Renderer experiments | Decisions taken; probes stopped |

## Evidence index (Actions runs on this repository)

| Workflow | Runs (id: conclusion) | Decision recorded |
|---|---|---|
| uc_compat | 48573864884 failure (YAML), 48574163232 success, 48577692385 success | Core runs on GitHub runners |
| uc_render | 48582981379 failure (early), 48583264567 success (Sorting Station, 4 jobs), 48991912171 failure (project id regex), 48994140010 success (watch-escapement, 1,044.6 s dispatch to complete) | Core production path works end to end |
| uc_performance_probe | 48602855298 failure, 48603128555 failure, 48607292677 success | Sample cap 6: 2.023x, SSIM 0.996; not approved for sequences |
| uc_preview | 48765753901, 48766511994, 48767146531 (failures: assemble PATH) | Side channel; stopped |
| uc_style | 48774444941, 48774449716, 48796294553 to 48796390096 (14 runs), 48828813589 to 48828886851 (9 runs), all success | Eighth Server V2/V3 shots; V2 look approved, frozen |
| uc_v2_cap_probe | 48794053458 success | deploy 1.89x, powerpeg 2.25x, SSIM >= 0.997 |
| uc_renderer_throughput_probe | 48821173988 success | Multi-worker per runner rejected |
| uc_shadow_readback_probe | 48828433418 success | Shadow cache and readback optimisation rejected |
| uc_light_probe | 48835576798 success | Light removal only 1.24-1.30x; lights kept |
| uc_vel_probe | 48839399396, 48842892049, 48979274687 success | Velocity blur opt-in only for linear rigid motion; fails on fast rotation |

Run artifacts expire on GitHub's retention schedule; the decisions above are the durable record.

## Open items carried from the archive
- `uc_prod/examples/sorting-station-v1` is tied to a private reference profile; it is removed from `main` but remains in this archive branch and in git history, which are public. Removing it from public history would need a history rewrite (not done; owner decision).
- Bundled URW Nimbus fonts (`uc_preview/*/fonts`, `uc_prod/examples/*/scenes/fonts`): licence UNVERIFIED; not carried to main.
