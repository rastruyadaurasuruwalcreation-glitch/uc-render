# NEXT_TASK (proposed, NOT started; needs review + the user's go-ahead)

1. Review v0.4.0 (docs/PHASE_B2_REPORT.md); re-run ChatGPT's checks (docs/chatgpt_v030_checks_after.txt).
2. GitHub compatibility test, only after the user's written authorization: dedicated repo of the user's own with an
   initialized default branch, fine-grained token via the secure form, then
   `python tools/github_compat_run.py prepare --config CFG --out DIR --local-reference` and
   `python tools/github_compat_run.py run --config CFG --out DIR --repo OWNER/NAME --authorized "<user's words>"`.
   Result: DIR/compat_result.json (timings, sha/frame verification, determinism vs local reference).
3. The user decides which reference the hardest-scene test uses, and which advisory requirements become mandatory.
4. Evidence tests on ORIGINAL fixtures for the capabilities the hardest scene needs (keyframed rigid motion,
   rigid split, emissive glow, overlay UI, instancing), each naming what it demonstrates; then a cheap proxy preview
   and 6 representative full-quality frames, only after approval.
5. Still open from Phase B: cut-kind/text/lighting ground-truth fixtures; REC01 manifests migration; narration
   timing driver; Windows run.
