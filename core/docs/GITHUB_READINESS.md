# GitHub Actions backend — readiness (v0.3.0-phaseB, 2026-12-10)

**Status: NOT ready to run, and deliberately fail-closed.** Nothing has been created or triggered:
no repository, no token, no workflow run, no artifact.

## What exists
- `uc github-prepare` writes `matrix.json` (batches of pending render task ids; skips verified and flagged tasks) plus a copy of `templates/github_workflow.yml`.
- Workflow template: fail-closed first step; pinned `ubuntu-24.04`; `permissions: contents: read`; inputs only via `env:`; a regex validation step (relative project path without `..`, tier `proxy|final`, task ids `r_[0-9a-f]{24}`); argv-only use; no `${{ }}` inside `run:`; `npm ci --ignore-scripts` against `engine_env/package-lock.json`; artifacts kept 1 day.
- `uc.config.github.json`: relative paths, limits, 10 GB budget, 2 GB free-disk reserve, no credentials.
- `uc run-tasks`: refuses unknown/empty ids; exit non-zero unless every requested task is verified and exported. Remote workers never load niche/reference knowledge.
- `uc collect`: accepts only current-plan render tasks after id, schema, task key, engine fingerprint, adapter version, sha256, media and content-hash checks; rejects go to quarantine.
- Task ids are machine-independent (T24) and do not include tool banners or raw source bytes.

## Tested offline
T22 (export → collect across two data roots, 8 rejection cases + valid import), T23 (unknown ids), T24 (task-id portability), T30 (static workflow check: no interpolation in run scripts, lockfile pins match package.json). The workflow YAML itself has never been executed.

## Remaining prerequisites (in order)
1. **User authorization** for remote execution, in writing, per run scope. GitHub-hosted runners are for the repository's software project. Check the use against GitHub's terms first.
2. **One repository per account owner.** Each account is used only by its owner. No account rotation, and no work-passing between accounts.
3. **Token** only through Hark's secure form (never pasted in chat). Least privilege (actions:write + contents:read on that one repo). Stored in the vault.
4. **Lockfile verification online**: run `npm ci` once on the runner, confirm the integrity hashes resolve, and record the browser build (`chromium_headless_shell-1255`) the runner installs. A different build changes task ids by design.
5. **Artifact storage (500 MB on the Free plan).** Small runs do NOT need a live collector: a bounded run whose
   artifacts stay well under the allowance (and expire after the 1-day retention) can be collected once, after it ends.
   A collector loop on the laptop (`uc collect`, then delete artifacts) is needed only when accrued artifacts approach
   the limit, i.e. long or many-batch runs. Size batches from measured chunk bytes: FFV1 chunks vary widely with
   content (the 640x360 orbit fixture measured ~13 KB/frame; the config default `bytes_per_frame_estimate` of
   1.5 MB/frame is a conservative 720p planning value).
6. **Cross-machine determinism test**: render the same small fixture locally and on a runner and compare content hashes. A mismatch shows up as `duplicate_mismatch` → `flagged`, never as a silent replacement. Until this passes, use remote chunks only for proxies.
7. Remove the fail-closed step only after 1–6, in the user's own repository.

## Bounded original-fixture compatibility test (prepared in v0.3.0, NOT run)
`tools/github_compat_plan.py` prepares the smallest useful remote check and the offline comparison; it never contacts
GitHub, creates a repository or asks for a token.
- Scope: original orbit fixture (no reference material), shot S1 cut to 10 frames, final tier, **1 render task, 1 job**,
  ~10 runner minutes, one artifact of ~0.14 MB (measured locally: 134,675 bytes for 10 frames), retention 1 day.
  No collector loop is needed (far below the 500 MB allowance).
- `plan` writes `compat_plan.json` (task id, task-key sha, engine fingerprint sha, budget, the exact
  `workflow_dispatch` inputs) and, with `--local-reference`, renders the one task locally and records its content hash.
  Dry run on this sandbox: task `r_fa8d39e50154a9911b378f69`, local content hash `7adb5348...` (work dir only, not packaged).
- `compare` imports a downloaded artifact with `uc collect` (all integrity checks) and reports id / fingerprint /
  content-hash identity. A pixel difference shows up as `duplicate_mismatch` -> `flagged`, never as a silent replacement.
- Remote execution still needs prerequisites 1-4 and 7 above (user authorization in writing for this one run, the
  user's own repository, a least-privilege token through Hark's secure form, the fail-closed step removed only there).

## Phase B2: compatibility runner ready (not run)
`tools/github_compat_run.py prepare|run` + `templates/github_compat_workflow.yml` (installed as
.github/workflows/uc-compat.yml). See docs/PHASE_B2_REPORT.md. Requires `--authorized "<user's words>"`, a token in
UC_GITHUB_TOKEN/GITHUB_TOKEN or --token-file (never printed), a dedicated repo with an initialized default branch.
Tested offline against a fake API (G01). Production projects dispatched remotely carry an execution plan file.
