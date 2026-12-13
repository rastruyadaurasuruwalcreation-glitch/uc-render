# STATUS (13 Dec 2026, Step 1 complete)

## Proven (with evidence)
| Claim | Evidence |
|---|---|
| One canonical core in `core/`; `uc_prod/`, `uc_compat/`, `uc_preview/` gone from `main` | tree of this commit; `docs/RECONCILIATION.md` (every difference and its resolution) |
| Tests written first fail on the old core | CI run 49115393119 (branch `step1/tests-first`, commit 2cd6c2dc): 55/61 passed, failing exactly R01-R06 |
| Fixes make the whole suite green from a clean checkout | CI run 49115436486 (commit 3319ce8a): 61/61 passed, repo checks clean |
| Hark package builds from a clean checkout | package run 49115436464: `uc-hark-package-v0.1.0` (17 manifest files + manifest, 14 pinned core refs) |
| Install check in a fresh runner passes; tamper test names both files and stops | same run, job install-check: all stages pass at the pinned commit; tamper: missing `skills/uc-learning/SKILL.md`, changed `settings/uc.settings.example.json`, exit 2, stopped at integrity |
| No side channels active | only `ci.yml`, `package.yml`, `uc_render.yml` in `.github/workflows/`; everything else frozen on `archive/2026-12-13-pre-consolidation` (workflows moved out of `.github/`) |

## Regression tests (R01-R06, `core/tests/regression_tests.py`)
- R01 capability limits: evidence can carry `limits`; a shot outside them, or with undeclared motion/features, is refused (the velocity-blur-on-fast-rotation failure of 12 Dec).
- R02 auto engine: lowest measured `s_per_frame` wins; unmeasured after, manifest order on ties.
- R03 fingerprint: a scene's whole folder is hashed (imported modules, assets); scenes must live in their own folder. threejs adapter 1.2.0; its 3 package evidence records re-keyed to 1.2.0 and re-demonstrated by T01/A05 in run 49115436486.
- R04 paths: absolute, `../` and root-escaping manifest paths refused; renderer file server uses segment containment; relative node_modules path works.
- R05 lock: `tools.lock.json` equals package.json, package-lock, ffmpeg pin, analyzer requirements and `uc.__version__`.
- R06 proxy: `proxy_native` scenes render proxy tiers at proxy size; every frame's PNG size is checked.

## UNKNOWN / UNVERIFIED
- Second-AI check of this change: not done yet (ChatGPT is the checker).
- Install in a different person's fresh Hark + GitHub account: not done (CI fresh runner only; connection stage needs their token).
- Native proxy on real production scenes: only the fixture is tested; existing scenes must opt in with `proxy_native`.
- Old project manifests whose scene sits in the project folder now fail closed until the scene moves to its own folder.
- Cost-based auto choice depends on `s_per_frame` evidence; the package registry has none yet, so manifest order still decides.
- BtbN ffmpeg release asset may be removed upstream; CI then relies on the actions cache. Mirror: not set up.
- edge-tts licence (NOASSERTION) and narration voice commercial rights; URW fonts (archive branch only); faster-whisper model weights licence.
- Archive branch and git history are public; Sorting Station example and fonts remain visible there.
- Generic audio stage (the sandbox one is project-coupled) and caption/word-timing job: not built.

## Next
Step 2: learning-first proof on one niche (3-6 references from the operator).
