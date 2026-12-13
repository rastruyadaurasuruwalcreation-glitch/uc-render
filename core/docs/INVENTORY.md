# Existing-component inventory (Phase A 2026-12-10; updated Phase A.1 + B minimal, v0.2.0)

| Component | Location (Hark workspace) | Phase A use | Status |
|---|---|---|---|
| REC01 Three.js renderer (`scene_rec.html`, `render_rec.mjs`) | P-VOY `work/rec01/` | Scene wrapped unmodified by the `threejs` adapter; `render_rec.mjs` replaced by the session renderer `uc/adapters/threejs_render.mjs` (same Playwright/SwiftShader approach, browser reused across chunks) | Original files untouched; checksum in checkpoint |
| REC01 `timeline.json`, `shot_params.json` | same | Inputs of the private REC01 benchmark manifests (sliced per chunk) | PRIVATE: reference-derived camera tracking. Not in package |
| REC01 `timeline.py`, `camfit*.py`, `track_ref.py`, `ref/`, reference audio | same | Not used | PRIVATE, reference-derived |
| REC01 `assemble.sh`, `run_full.sh`, `run_fix.sh`, `cmp.sh` | same | Superseded by `uc run` / `finish.py` | Kept unchanged |
| REC01 node_modules (three 0.187.0, playwright-core 1.65.1) + headless shell build 1255 | P-VOY `work/rec01/node_modules`, `work/learn01/expB/` | Engine environment referenced by machine config | Reused, not reinstalled |
| v0.6.2 kit `tools/probe.py` | `work/uc_v062/...` | Environment probe idea; versions now captured per render key | Not modified |
| v0.6.2 `evidence_gate_v060.py` (`/workspace/work/uc_v062/universal_creator_v0.6.2/tools`) | same | A.1/B: its `artifact()` check (relative path in root, non-empty, exact sha256) is ported as `uc/knowledge.evidence_artifact` for promotion evidence. Its decision-level rules (authorization, cost ceiling, witness distinctness) are deferred to the creative acceptance gate | Preserved; logic partly reused |
| v0.6.2 `first_pass_gate.py`, `render_gate.py` | same (+ older copies in P-VOY uc_v032, P-BIO uc_v040/v050) | first_pass_gate is superseded by its own message; render_gate is a creative-preview gate, deferred | Preserved |
| v0.6.2 `CAPABILITY_EVIDENCE_REGISTRY.json`, `capability_registry.seed.json` | same | Not imported: prose evidence without adapter+version+test+recipe keys. A.1 uses `registry/capability_registry.json` (evidence-keyed) | Preserved as history |
| v0.6.2 `tools/legacy/` (cut_indep, track_generic, motion_gate, punchin_orb) | same | Reference-analysis code (numpy/opencv, hard-coded paths). Not reused in the stdlib core; candidate for a future analyzer plugin that writes reference profiles | Preserved |
| ChatGPT A.1 candidate (`/workspace/uc_os_candidate/uc_os`) | Hark workspace | Reviewed module by module; media.py, timeouts, collector checks, disk reserve key, archive path from config, fail-closed workflow step, ubuntu-24.04 merged; audit_regression.py ported; defects D1/D2 documented (docs/PHASE_A1_REPORT.md) | Not edited |
| K2 kernel files | `work/t1_pilot/K2_T1.md`, `work/k2_revision/K2_rev1b_DRAFT.md` | Not used (not activated by user) | Preserved |
| Projection-mapping 2.5D package | P-BIO `work/technique_packages` | Not used | Preserved |
| rec02, create01, export01 | P-VOY | Not used | Preserved |
| Rejected-method record (Wan2.1 CPU, asteroid reel, Blender bone t1–t12, lm_a–g, replica_v1, leopard seal v1–v9) | memory + project notes | Not repeated | Preserved |
| Stage 10 (commit 65e9aab) | not in this account | Not searched further, per instruction | Missing |

Checkpoint before changes: `checkpoints/pre_phaseA_2026-12-10.tar.gz` (395 entries, sources only; frames/videos/reference media excluded) + `.sha256`.

Checkpoint before A.1 changes: `checkpoints/pre_phaseA1_2026-12-10.tar.gz` + `.sha256` (the v0.1.0 tree `/workspace/uc_os`).

## v0.2.0 package components (new in A.1/B)
`uc/media.py` (output probe), `uc/capabilities.py` + `registry/capability_registry.json` (evidence registry), `uc/lock.py`, `uc/encoders.py`, `uc/jsonschema_lite.py`, `uc/knowledge.py` + `knowledge/` (empty scopes) + 6 Phase B schemas, `registry/impl_versions.json` + `tests/impl_versions.py`, `engine_env/package-lock.json`, `uc.config.github.json`, `fixtures/projects/fixture_card.project.json`, `fixtures/knowledge/synthetic.py`, `tests/audit_regression.py` (port), `tests/candidate_defects.py`.

## Phase B (v0.3.0) reuse decisions — reference analyzer
| Component | Location | Decision |
|---|---|---|
| v0.6.2 `tools/cut_events.py` `detect_candidates` (stdlib) | `/workspace/work/uc_v062/universal_creator_v0.6.2/tools` | **Ported** to `uc/analyze/cuts.py` (same adaptive YDIF + scdet rules); confirmation step added |
| v0.6.2 `tools/legacy/track_generic.py` (ORB + RANSAC similarity per pair) | same | **Ported** (idea and OpenCV calls) into `uc/analyze/worker.py` stage_frames/stage_camera; generalised (no paths, per shot, robust stats) |
| v0.6.2 `tools/legacy/motion_gate.py` (residual after warping with the fitted camera) | same | **Ported** idea: residual / changed-area after camera compensation = object/residual motion |
| v0.6.2 `tools/legacy/cut_indep.py` (registration-break cut detector) | same | **Ported** idea: a cut is confirmed when the camera fit across the pair breaks (catches same-scene cuts) |
| Earlier private recreation scripts (blob tracking, camera fit to one colour quad, a hand shot map) | private project | **Not reused**: specific to one reference's content; the generic analyzer must not encode a reference |
| Earlier private contact sheets | private project | Not reused; the analyzer makes its own sheets with ffmpeg xstack |
| kelano86/reverse-video (MIT, (c) 2026 FreshStack), commit 0b4e1b3, `scripts/measure.py` | github.com/kelano86/reverse-video (shallow clone in work dir, not packaged) | **Ported, attributed**: cut-kind classification (ECC across a cut with scale inits -> new/jump/punch; span >= 3 -> transition) and the content-frame-rate (repeated frames) idea (threshold made stricter). **Not taken**: Whisper, RapidOCR, Demucs, AST/CLAP, YuNet face model (large model downloads, forbidden here), yt-dlp fetching, its teardown template/skill text. Its "measured/heard/seen/inferred" tagging matches our evidence levels; no code needed |
| Private reference clip (30 s segment) | private project | Analysed read-only into the machine-local knowledge root (v1, v2). Never packaged |

## v0.3.0 package components (new in Phase B)
`uc/production.py`, `uc/evidence.py`, `uc/approvals.py`, `uc/analyze/{worker,cuts,build,run}.py`, `registry/analyzer_capabilities.json`,
`fixtures/analyze/make_clip.py` (synthetic clip generated at test time), `knowledge/niches/synthetic-example/` (packaged synthetic
example profile), `tools/github_compat_plan.py`, `docs/PHASE_B_REPORT.md`, `docs/evidence/` (artifacts referenced by recorded test results),
`docs/chatgpt_phaseB_checks.txt`. Checkpoint before Phase B: `checkpoints/pre_phaseB_2026-12-10.tar.gz` (+ `.sha256`).

## Phase B2 (v0.4.0) additions
`uc/execplan.py` (authorized execution plans), `uc/analyze/segments.py` (`uc analyze-segments`),
`uc/analyze/semantic.py` (`uc semantic select|validate`), `uc inspect` (cli), `fixtures/analyze/make_long_clip.py`,
`tests/phase_b2_tests.py` (P01-P05, S01-S03, G01), `templates/github_compat_workflow.yml`,
`tools/github_compat_run.py`, docs/PHASE_B2_REPORT.md, docs/chatgpt_v030_checks_before/after.txt.
Reused: tools/github_compat_plan.py (plan + local reference) by the compat runner; the analyzer worker unchanged.
Machine-local only (never packaged): private profile v3, its semantic selection/observations, the
requirements->mechanism map and the hardest-scene plan. Checkpoint: checkpoints/pre_phaseB2_2026-12-10.tar.gz (+.sha256).
