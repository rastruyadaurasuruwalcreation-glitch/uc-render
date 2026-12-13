# Limitations (v0.4.0-phaseB2, 2026-12-10)

## New in Phase B2
- Engine eligibility (a demonstrated capability) is NOT proof of scene quality and NOT proof of reproducing a
  specific reference shot or camera move. Creative acceptance is a user decision recorded against a verified master
  and a written inspection; the tool checks that the evidence exists and matches, not that the work is good.
- Execution plans and approvals are an audit trail, not cryptography. A remote worker without the knowledge root
  verifies plan integrity, manifest hash and task ids only; a hand-forged plan file is detectable only where the
  approval log lives.
- Production eligibility needs recorded test results (config `test_results`) whose entries name the demonstrated
  capability/adapter/version/recipe; without them production projects block.
- New capability ids (keyframed_rigid_object_motion, rigid_fracture_split, emissive_glow, animated_overlay_ui) are
  defined but have NO evidence: any requirement using them is unsatisfiable until an evidence test exists.
- Segment analysis: tested on one synthetic 12 s clip (3 segments); real long references untested. Camera
  continuity across a boundary needs >= 3 measured pairs on each side. Dissolves at boundaries are not handled.
- Semantic layer: observations are only as good as the person/agent who viewed the selection; the selection is
  bounded (key triptychs + top residual-motion strips), so motion outside the chosen windows stays unknown.
- GitHub compatibility runner tested only against a local fake API (G01); real GitHub behaviour (rate limits,
  artifact redirect, timing of run listing, default-branch rule for workflow_dispatch) is unverified.


## Not done / not claimed
- No creative capability is claimed. No premium output, reference reproduction, narration, music or long-form result.
  A satisfied production requirement means an engine has a DEMONSTRATED capability of that kind (e.g. `camera_motion`
  on the orbit fixture, test A05), not that it reproduces the reference's shot.
- The reference analyzer measures; it does not understand. What moves, materials, physics, words, music identity and
  text content are `unknown` unless a person/agent annotates them with frame pointers (`observed`/`inferred`, with `by`).
  See `registry/analyzer_capabilities.json` for what is demonstrated, by which test, and what cannot be measured.
- Analyzer thresholds are heuristics. Cut confirmation was tuned while looking at the private clip (6/6 cuts there,
  5 flash/overlay spikes rejected): that is not an independent validation. Cut kinds jump/punch/transition, text regions,
  composition and lighting statistics have no ground-truth fixture yet.
- The camera model is a 2D similarity per frame pair: pan cannot be told from lateral translation, an orbit reads as
  pan+roll, parallax and object motion both land in the residual. Flat textureless shots report camera `unknown`.
- Analyzer extras need numpy+OpenCV in the interpreter named by config `analyzer.python` (the core stays stdlib).
  Without them: cuts (no registration-break check), statistics, sheets and audio work; camera, residual motion,
  cut kinds, sharpness and text are `unknown`.
- Approval records are an audit trail on a machine the user controls (hash-chained log, write-once files), not
  cryptographic proof: anyone with write access could run `uc approve --user-decision`. Agents must run it only after
  the user decided in their own words, quoted in `--statement`.
- Recorded test results (`uc.test_results/1`) are trusted as written by `tests/run_tests.py`; they are not signed.
- The REC01 benchmark was not re-run; the private REC01 manifests are still `uc.manifest/1` and need migration.
- GitHub backend: prepared, fail-closed, never run. The bounded compatibility plan (`tools/github_compat_plan.py`) is
  ready but not executed. See docs/GITHUB_READINESS.md.
- Windows untested (T03/T26 POSIX semantics; read-only profile/artifact files may need `chmod` before deleting a tree).
- Cross-machine pixel determinism untested (task-id portability is tested, T24).
- `npm ci` with the lockfile not executed (network).

## Technical limits
- Temporal adapters are refused; fixed timing driver only; audio is muxed under an explicit policy (no mixing).
- Implementation versions in task keys rely on version bumps guarded by T37; an unlisted helper could slip through.
- Output validation is technical (dims, fps, frames, durations, streams, clean decode), not creative.
- Production-mode project constraints implemented: audio_track, output_fps, output_aspect, min_duration_s,
  shot_count_min. Requirements without capabilities or constraints can only be satisfied by a waiver approval.
- Analyzer bounds: segment <= 120 s (unless `--allow-long`), analysis width 64..640 px; one decode for measurement,
  one for targeted frames; runtime ~0.8x real time for a 720p clip on 2 vCPU (24 s for 30 s).
- Disk check projects render-chunk bytes plus a reserve; visual/master/archive space not reserved separately.
- Project lock per data root; network filesystems rely on O_EXCL; other hosts use age-based staleness.
- The threejs adapter needs scenes exposing window.info.ready / window.renderFrame(i).
