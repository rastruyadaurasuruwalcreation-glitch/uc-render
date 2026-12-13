# Guide: how the system works

## The flow
1. **Reference (private)** -> `uc analyze` / `analyze-segments` + `core/tools/ref_deep.py` measure every frame; Hark watches every shot (skill `uc-learning`).
2. **Learning files** in the private niche folder: `LEARNING.md`, `style_profile.json`, `missing_templates.json`, `script_blueprint.json`, `audio_rules.json`, `qc_criteria.json`, `owner_criteria.md`.
3. **Executability gate:** a new topic + the profile must give a manifest with zero unsupported features (`uc validate`, `uc plan`).
4. **Manifest** (`uc.manifest/1.1`, `core/schemas/manifest.v1.schema.json`): shots built from kit templates with parameters; each shot names `requires` and, where evidence has limits, `motion_w_per_frame` / `features`.
5. **Plan:** the planner picks, per shot, an engine whose capabilities are **demonstrated** by evidence within its recorded limits; with `engine: auto` it takes the lowest measured s/frame. Task ids hash every input (scene folder, data, tier, versions), so only changed work re-renders.
6. **Authorize** (`uc approve --kind execution_plan`), then **render on GitHub**: `core/tools/gh_render_run.py prepare|start|finish` (uploads only the project; the remote task-id gate fails closed; batches cost-balanced, max 4 jobs).
7. **Finish + QC:** concat, seam check, master, frame count, constant fps, black/frozen, loudness, caption sync.
8. **Review and judgement:** Hark reviews against the profile; the operator likes or dislikes; the reason goes into `judgements.jsonl` and changes the profile or templates.

## Adding a new niche
New private niche folder from `package/niche_template/`, learning per `uc-learning`, missing templates built in `core/kit/` with a test each. Core code changes only for real core defects (with a regression test).

## Evidence and capabilities
`core/registry/capability_registry.json` holds evidence records: capability + adapter + version + recipe (+ scene sha, + scene folder sha), evidence level, optional `limits` (`max_width`, `max_height`, `max_fps`, `max_motion_w_per_frame`, `excludes_features`) and `s_per_frame`. A shot outside a record's limits does not count as demonstrated; undeclared shot facts fail closed.

## Commands
```
cd core
python3 -m uc --config uc.config.ci.json validate <project.json>
python3 -m uc --config uc.config.ci.json plan <project.json> --tier proxy
python3 tests/run_tests.py uc.config.ci.json
python3 tools/check_repo.py
```

## Limits (measured)
Free public-repo runners: no GPU, ~4 vCPU. 3D with accumulation motion blur measured 34.8 and 45.4 s/frame at 1080p on runners (run 48994140010). Long videos therefore lean on 2D/2.5D templates and reuse.
