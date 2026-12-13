# Phase B2 report (v0.4.0-phaseB2, 2026-12-10)

Scope: ChatGPT's review of v0.3.0 (four defects + evidence + purpose), bounded long-reference and semantic layers,
and a GitHub compatibility runner that is ready but NOT run. Core architecture and the 4 contracts unchanged;
adapter versions unchanged (threejs/ffcard 1.1.0), so task ids are unchanged. Mid-phase priority change from the
user: no further architecture expansion; segment/semantic layers were already done and tested, so they were kept
as is (no further work); the reference-specific semantic record and the hardest-scene plan are plain local files.

## Review defects (each reproduced first with ChatGPT's script: docs/chatgpt_v030_checks_before.txt)
| # | Defect | Reproduced | Fix | Test |
|---|---|---|---|---|
| 1 | creative_acceptance before any output | yes (exit 0, no render) | `uc approve --kind creative_acceptance` requires purpose `production`, final tier, no blocking requirement, an authorized execution plan for the current manifest, a VERIFIED final master (store state deep, sha256 == store record, re-probed against the final spec) and an inspection record (`uc inspect` frames + contact sheet, sha-pinned, plus a written inspection and inspector). The approval records manifest hash, plan id, profile id + version, niche, quality tier, master sha/probe and inspection artifacts | P01 |
| 2 | blocked production project rendered via run-tasks | yes (exit 0, published) | `uc/execplan.py`: `uc approve --kind execution_plan` validates and writes a write-once plan (`uc.execution_plan/1`) binding manifest hash + validation-result hash + tier + all task ids, plus a hash-chained approval. `uc run`, `uc run-tasks`, `uc github-prepare` refuse production projects without it (exit 5). Locally the validation is re-run and the approval checked; a remote worker (no knowledge root, no reference data) checks plan integrity, manifest hash and task ids. github-prepare bundles the plan file | P02 |
| 3 | waiver reused across changed reference versions | yes (exit 0) | waivers carry `waiver_binding` = sha256 of the canonical requirement + niche + profile id + profile version + project id; any mismatch (or a pre-B2 waiver without binding) blocks | P03 |
| 4 | `analyze --keep-staging` deleted existing contents | yes (sentinel deleted) | an existing non-empty directory (or a file) is refused; an empty one is used; nothing the tool did not create is deleted | P04 |
| + | evidence test-id check | (review item) | recorded results (`uc.test_results/1`) now NAME what each test demonstrates (`demonstrates`: capability, adapter, version, recipe, derived from the plan the test ran). Promotion and production eligibility accept an evidence record only when a passing result of its test id names exactly that capability/adapter/version/recipe (config `test_results`) | P05, B02, T35 |
| + | project purpose | (review item) | manifest `purpose`: infrastructure (fixture mode) / research_reconstruction / production (production mode). Only production can receive creative acceptance | P05, P01 |
After the fixes, ChatGPT's script (run with asserts off) reports all four as refused: docs/chatgpt_v030_checks_after.txt.
(In that script's own config no test_results are configured, so its creative-acceptance case is refused already at
requirement confirmation; P01 covers the no-output case with confirmed evidence.)

Engine eligibility is not proof of scene quality, nor of reproducing a specific reference shot or camera move.

## Long references (bounded) — `uc analyze-segments`
Time segments with a one-frame overlap (so a cut exactly on a boundary is measurable), per-segment cache keyed by
source sha256 + frame range + params + worker/analyzer versions, completion marker written last, resume reuses
complete segments and redoes interrupted ones (ownership marker; foreign directories refused, never deleted).
Global merge: cuts, shots rebuilt from merged cuts (a shot spanning a boundary is one shot), stitched camera
tracks with a continuity check at each in-shot boundary, residual-motion runs joined.
Synthetic 12 s fixture (fixtures/analyze/make_long_clip.py; 4 s segments; cuts at 100 and 240 = exactly on the
8 s boundary; S02 spans the 4 s boundary): cuts [100, 240] exact; S02 = one shot spanning segments 0-1;
pan S01 0.476 vs 0.469 %w/frame (1.6 %), S02 -0.326 vs -0.3125 (4 %); continuity at frame 120 holds
(-0.321 / -0.323); cached rerun 3/3 hits. Resume after an interrupted segment: 1 hit, 1 partial redone, 1 new,
identical result (S01, S02).

## Semantic layer — `uc semantic select|validate`
Selects a bounded set of images (per shot a key-frame triptych; per shot the highest residual-motion 16-frame
window as an 8-frame strip, two windows for shots > 150 frames, top N) using the analyzer's own decode options so
frame indices match the profile, and writes a slot file (`uc.semantic_observations/1`): per shot 10 fields
(subject identity, independent motion, articulation, deformation, materials, lighting, camera, interactions,
storytelling, sound), each observed (pointers to viewed images/tiles), inferred (reason) or unknown. Validation
re-hashes the images and rejects unviewed pointers, out-of-range tiles, observed without pointers, inferred
without reason, sound "observed" from frames, values on unknowns, missing fields (S03). Nothing is sent anywhere.
Found while building it: selecting frames by decode order (`select=eq(n,k)`) is off by one against the analyzer
on streams whose first timestamp is > 0 (the analyzer's `-ss` decode inserts a leading duplicate); fixed by using
the same decode.
The private reference's observations, its new profile version and the requirement/mechanism map live only in the
machine-local knowledge root (not packaged).

## GitHub compatibility test — ready, not run
`templates/github_compat_workflow.yml` + `tools/github_compat_run.py` (stdlib): `prepare` builds the minimal
original-fixture repo tree (no reference data, no videos) and the plan; `run --authorized "<user's words>"` pushes
one commit via the Git Data API, triggers workflow_dispatch with a unique run tag, polls, downloads the artifact
(token stripped on the cross-host redirect), verifies record sha256 vs chunk, decoded frame count, `uc collect`
integrity and determinism vs the local reference, and records timings (queue, setup, ffmpeg, npm ci, browser,
render, upload; API step times + in-job timestamps). Token from env/--token-file, never printed or written,
redacted from errors. G01 exercises the whole path against a local fake API (no network).
Preconditions: the user's authorization, a dedicated repo of their own with an initialized default branch
(workflow_dispatch needs the workflow on the default branch; the push replaces the branch tree), a fine-grained
token (contents + actions read/write on that repo) via the secure form.

## Tests
55/55 in tests/run_tests.py (46 previous + 9 new: P01-P05, S01-S03, G01) recorded in
docs/test_results.json; audit_regression 11/11; candidate D1/D2 still reproduced, Hark tree OK.
