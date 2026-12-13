---
name: uc-production
description: Produce an original video for a learned niche through the core on GitHub Actions - topic/script options, manifest from templates, validate, plan, authorized render, finish, QC, review, operator judgement, record learning. Load when the operator asks for a video, a daily batch, a re-render after a correction, or a review of a finished video.
---

# Production (uc-production)

Precondition: the niche passed the uc-learning executability gate. If not, stop and run uc-learning.

## Flow
1. **Options:** 3-5 topic/script options from `topics_backlog.json` and `script_blueprint.json`. The operator picks.
2. **Manifest:** `uc.manifest/1.1` built from kit templates and parameters (never one-off scene code when a template fits). Shots declare `requires`, and `motion_w_per_frame` / `features` when an engine's evidence has limits. Scenes live in their own folder.
3. **Validate and plan:** `python3 -m uc --config <cfg> validate <project.json>` then `plan`. Unsupported features stop here.
4. **Authorize:** the operator's go-ahead becomes an approved execution plan (`uc approve --kind execution_plan`).
5. **Render on GitHub:** `core/tools/gh_render_run.py prepare|start|finish` (uploads only the project; the repository's `core/` is the only core; batches are cost-balanced; the remote task-id gate fails closed).
6. **Finish and QC:** `uc run` / finish. Built in the core today: concat of verified chunks, cut-aware seam check, master mux, probe of every output (frame count, fps, size, streams, duration). **Planned, not built:** black/frozen-frame detection, loudness check against the target, caption sync check; until they exist, report them as not checked, never as passed.
7. **Review:** Hark compares against `style_profile.json` and `owner_criteria.md`, with evidence; the maker never passes their own work.
8. **Operator judgement:** like/dislike. Record it in `judgements.jsonl` with reasons, then change the profile or templates.
9. **Corrections:** edit only what changed; the store re-renders only tasks whose inputs changed.

## Log per video
AI allowance used, wall time, retries, runner minutes, cost per accepted minute. Numbers only when measured.

## Never
Reuse reference frames; render outside the core; polish one video instead of fixing the template; claim premium before the operator says so.
