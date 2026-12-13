# Phase B report: reference intelligence (v0.3.0-phaseB, 2026-12-10)

Basis: ChatGPT's review of v0.2.0, relayed by krisi (`uc_v020_phaseB_review_checks.py`). The architecture and the
four contracts are frozen; nothing in the core was rebuilt. Checkpoint before any edit:
`/workspace/checkpoints/pre_phaseB_2026-12-10.tar.gz` (+ `.sha256`,
`30be715f208e7e8be3ec38b53b77c635d064be23e2736e160822708a82ccb8b5`).
The review script first reproduced all three gaps on v0.2.0: B1 exit 0, B2 promoted, B3 returned `[]`.

## Tests (Hark sandbox, Debian aarch64, 2 vCPU, no GPU) — 46/46 pass
- Original T01–T37: **37/37**. Changed tests: only T35. Promotion now needs recorded results and an approval, so the
  test builds both. The `synthetic.py` fixture no longer claims `measured` without an artifact.
- Review findings: **B01, B02, B03: 3/3**. Analyzer: **A01–A06: 6/6**.
- `tests/audit_regression.py` 11/11 OK. `tests/candidate_defects.py`: D1 and D2 reproduced; this tree is OK.
  `tests/impl_versions.py` is OK.
- ChatGPT script on v0.3.0 (`docs/chatgpt_phaseB_checks.txt`):
  - B2: refused.
  - B3: three errors reported.
  - B1: its project is a fixture-mode project, so it validates and now says `requirements_enforced: false`. The
    production-mode refusal is covered by B01 and A04.
- Details: `docs/test_results.json` (`uc.test_results/1`, with impl versions and artifacts) and `docs/evidence/`.
  Six groups ran at once (120 s shell limit). Wall time was 214 s; the sum of test times was 691 s, inflated by the
  concurrency.

## Review findings fixed

| # | Finding | Fix | Regression test |
|---|---|---|---|
| B1 | A profile requiring webgl3d validated a card-only project | New `uc/production.py` and manifest `mode: fixture\|production` plus `requirement_bindings`. In production, every mandatory requirement must be bound, either to `shots` (only those shots carry it) or to `project` (constraints `audio_track`, `output_fps`, `output_aspect`, `min_duration_s`, `shot_count_min`). Bound shots must list the capabilities in `requires`. The planner's selected engine must have them DEMONSTRATED (adapter + version + recipe + scene sha). An optional `recipe` pins the engine recipe. Unknown or unevidenced capabilities make a requirement unsatisfiable. A waiver needs a `requirement_waiver` approval. Blocking requirements make `validate` and `run` fail before any render, and make `uc approve --kind creative_acceptance` refuse. Fixture mode is unchanged | B01, A04 |
| B2 | A nonexistent adapter, a never-run test and an unrelated checksummed file were promoted | New `uc/evidence.py` `EvidenceVerifier`. It checks: the adapter is registered at that version; the test id passed in a recorded `uc.test_results/1` with that adapter version; a capability record exists for adapter + version + recipe (covering any claimed capability ids); the artifact sha is referenced by that test result. `promote()` without a verifier refuses. User authorization comes only from `uc/approvals.py` records: `uc approve --kind ... --user-decision` writes a write-once, read-only file that is hash-chained in `approvals/log.jsonl`. Free-text `approved_by` is never trusted. Hand-written, edited and other-subject approvals are refused | B02 (11 cases + positive control), T35 |
| B3 | `validate_profile` accepted nonexistent shot ids and a shot ending at 999 s in a 4.5 s reference | `knowledge.validate_profile(p, artifact_root, media)` now checks: unique shot, observation and artifact ids; shot and keyframe times inside the duration (and the probed media when given); frames inside the frame count; shots ordered; every pointer resolves (shot, frame in range and in the cited sheet, time ranges, declared artifacts). Artifacts must exist with a matching sha256 and are copied into the immutable version dir and re-checked on load. `measured` needs value + method + a measurement-artifact pointer. `observed` needs a frame or contact-sheet pointer | B03 (14 invalid cases + artifact/probe checks), A03 |

Schema changes (backward compatible):
- `reference_profile` 1.1 adds `artifacts`, `analyzer`, `source.frame_count/start_s`, requirement
  `scope/reference_shots/project_constraints`, a pointer `artifact` kind with `pointer`, and `by`.
- The manifest adds `mode` and `requirement_bindings`.
- The promotion record requires `approval_id`.

## Reference analyzer (`uc analyze`, `uc/analyze/`)
Stages run as a plugin-style subprocess, `uc.analyze.worker`, under the interpreter named in config `analyzer.python`.
That interpreter has numpy 2.5.5 and OpenCV 5.1.0 here (already installed in `/workspace/venv_media`). Nothing was
installed.

| Stage | What it does |
|---|---|
| probe | ffprobe |
| scan | full-frame-rate signalstats + scdet at 320 px |
| frames | one streamed decode. Per-frame statistics; ORB + RANSAC similarity camera; phase-correlation cross-check; warp residual and changed area |
| shots | cuts and cut kinds; content frame rate |
| camera | per-shot pan, tilt, zoom and roll; residual-motion sequences |
| look | lighting, palette and composition |
| targeted | a second decode that keeps only the chosen frames. Contact sheets (6 per shot), up to 3 sequence strips (8 frames each), text-region heuristic |
| audio | R128 loudness, silences, onsets, numpy spectrum |

The builder (stdlib) writes the profile.
- It writes `measured`, `inferred` and `unknown`, never `observed`. Observed needs annotations with frame pointers
  and `by`.
- Mandatory requirements come only from direct measurements: camera motion per shot (`camera_motion`), a soundtrack,
  and fps/aspect.
- 3D depth (`webgl3d`) and text (`text_render`, not in any registry) are advisory.
- Candidate tools come from the capability registry, with test ids. Unknowns and unsupported items are explicit.

Bounds: a segment of 120 s or less and a width of 64–640 px. No frames go to any AI model.

Per-measurement status, with test ids, is in `registry/analyzer_capabilities.json`, including five failures found
and fixed during this phase.

Highlights:
- **Synthetic ground truth (A01):** cut at frame 60 exact. Pan 0.481 %/frame vs 0.469 truth (2.5 % error). The
  flat-card shot reports camera `unknown`, and the moving square is found as residual motion over the whole shot.
  440 Hz tone detected; silence detected from 2.0 s. Content fps 29.6, and 14.6 on a 15-in-30 version.
- **Stdlib fallback (A02):** cuts are right. Camera and text are explicit unknowns.
- **Engine render (A05):** the orbit fixture's same-scene camera jump (frame 60) and the orbit→card cut (frame 120)
  are found by the registration-break rule. Both orbit shots are non-static. This test is the evidence for the new
  registry record `camera_motion / threejs 1.1.0 / fixture:orbit`.

Reuse:
- **Ported:** v0.6.2 `cut_events.detect_candidates`, the `track_generic` ORB similarity, the `motion_gate`
  residual and the `cut_indep` registration break.
- **Not reused:** the earlier private recreation's tracking and camera-fit scripts, which are specific to one
  video's content.
- **kelano86/reverse-video (MIT, commit 0b4e1b3):** ported, with attribution, the cut-kind ECC classification and
  the content-fps idea. Not taken: Whisper, OCR, Demucs, AST/CLAP and YuNet (large model downloads), and yt-dlp.
  See docs/INVENTORY.md.

## Example profiles
- **Packaged:** `knowledge/niches/synthetic-example/references/synthetic-clip/v1/`, from the original synthetic
  clip. It has 2 shots, 1 cut, a measured pan in S01, and 14 artifacts (JPG/PNG/JSON, 182 KB in total). There is no
  video: tests regenerate the clip with `fixtures/analyze/make_clip.py`.
- **Private (local only, never packaged):** a first real profile of the user's private reference segment (30 s, analysed at
  320 px) was written to the machine-local knowledge root, as v1 and v2 (v2 adds cut kinds, content fps and the
  alignment fix; v1 stays immutable). A production-mode engine-selection demo was run against it. Its summary is in the
  local private report only, and nothing derived from it is in this package.

## Measurements

| Run | probe | scan | frames | shots | camera | look | targeted | audio | worker total | end to end | peak RSS |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Private 30 s 720p clip, OpenCV path | 0.07 | 2.34 | 15.96 | 0.17 | 0.03 | 0.04 | 4.50 | 0.42 | 23.8 s | 23.9 s | worker 69.8 MB, ffmpeg 68.9 MB, uc 11.4 MB |
| Private 30 s clip, stdlib path | 0.07 | 2.30 | 4.66 | 0.01 | 0.00 | 0.02 | 3.96 | 0.39 | 11.4 s | — | worker 20.8 MB, ffmpeg 56.1 MB |
| Synthetic 3.5 s 640x360, OpenCV path (packaged profile) | 0.08 | 0.15 | 0.62 | 0.01 | 0.00 | 0.03 | 0.65 | 0.17 | 1.95 s | 2.23 s | worker 48.0 MB, ffmpeg 48.0 MB, uc 8.9 MB |

All stage times are in seconds. Of the end-to-end time, profile build plus validate/write took 0.15 s on the
private run and 0.27 s on the synthetic run.

Agent consumption for this phase: about 37 minutes of wall time to this point and about 95 tool calls; $0.

GitHub: the bounded compatibility plan (`tools/github_compat_plan.py`) was prepared and dry-planned locally. It
covers 1 task, 1 job and 10 frames; the measured artifact is 134,675 bytes. It was not run remotely. The docs are
corrected: a live collector is only needed when accrued artifacts approach the 500 MB allowance (docs/GITHUB_READINESS.md).

## Not done
- No creative rendering or acceptance of a real project. The private benchmark manifests are not migrated.
- No ground-truth fixtures yet for:
  - cut kinds jump/punch/transition;
  - text regions;
  - composition and lighting values;
  - dissolves (unsupported).
- The analyzer's thresholds were tuned with the private clip in view (not an independent validation).
- The GitHub compatibility test was not executed. Windows and cross-machine determinism remain untested.
