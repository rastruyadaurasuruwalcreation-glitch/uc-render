# STATUS (15 Dec 2026: M1 asset stage added; Step 1 + checker corrections below)

## M1 asset stage (15 Dec 2026, owner-approved)
| Claim | Evidence |
|---|---|
| Spec-driven character builder in the canonical core: `core/schemas/character.v1` (+ `set.v1` skeleton, `asset_manifest.v1`), `core/stages/asset_blender/` (stage.py host side, stdlib; blender_build.py MIT), specs `core/specs/examples/` | commit 02f32db5 |
| Suite green with 3 new Blender-free tests (U01 schema, U02 cache identity, U03 manifest + rebuild skip + fail-closed) | CI run 49578688636 (branch `m1/asset-stage`): 66/66; main fast-forwarded to the same commit |
| Pinned Blender 4.5.18 LTS (official x64 tarball, sha256 in `core/engine_env/blender_pin.json`) installs, verifies and renders headless on ubuntu-latest | uc-asset-build runs 49579490592 (variant, preview 640x360: success, render 11.9 s, peak RSS 751 MB) and 49580028958 (tongue, smoke 1920x1080, 96 spp + OIDN: success, body 271 s + shadow 94 s, peak RSS 2333 MB, install 11.3 s, job ~6 min); `stage.py verify` passed in both |
| Variant built by the same code with zero code change (proportions, colour, ribs, capsule feet) | run 49579490592 |

UNVERIFIED / limits: not wired into the shot planner (contract + TODO M3 in `core/stages/asset_blender/README.md`); look judged by Hark only (owner judgement pending); anchors sit on the subdivision cage; renders are not claimed bit-identical across runs (cache key is input-based); the `tests-first` red run was not made separately for M1.

## Proven (with evidence)
| Claim | Evidence |
|---|---|
| One canonical core in `core/`; `uc_prod/`, `uc_compat/`, `uc_preview/` gone from `main` | tree of this commit; `docs/RECONCILIATION.md` (every difference and its resolution) |
| Tests written first fail on the old core | CI run 49115393119 (branch `step1/tests-first`, commit 2cd6c2dc): 55/61 passed, failing exactly R01-R06 |
| Fixes make the whole suite green from a clean checkout | CI run 49115436486 (commit 3319ce8a): 61/61 passed, repo checks clean |
| Hark package builds from a clean checkout | package run 49115436464: `uc-hark-package-v0.1.0` (17 manifest files + manifest, 14 pinned core refs) |
| Install check in a fresh runner passes; tamper test names both files and stops | same run, job install-check: all stages pass at the pinned commit; tamper: missing `skills/uc-learning/SKILL.md`, changed `settings/uc.settings.example.json`, exit 2, stopped at integrity |
| No side channels active | only `ci.yml`, `package.yml`, `uc_render.yml` in `.github/workflows/`; everything else frozen on `archive/2026-12-13-pre-consolidation` (workflows moved out of `.github/`) |

## Checker corrections (ChatGPT audit of 65d4a372, 13 Dec 2026)
| Claim | Evidence |
|---|---|
| New tests fail on the audited core | CI run 49125261960 (branch `step1b/tests-first`, a4394e6c): 59/63, failing exactly R03 (external request allowed), R04 (symlink HTTP 200/200), R07 (workflow in upload set), R08 (5/40 wrong registries) |
| Corrections make the suite green from a clean checkout | CI run 49125673092 (commit 6d881ee9): 63/63, repo checks clean (158 files) |
| Install check pins the whole executable core | package run 49125673149: 133 core files + 3 workflows pinned by sha256; core tamper (change `core/uc/plan.py`, add `core/uc/extra.py`) stops at `core` naming both |
| No credentials cannot report readiness | same run: package_ok true, ready false, GET /user 401, exit 3 |
| An authorised connection reports readiness | Hark run of that artifact against this repo with the owner's connection: package_ok true, ready true, push true, 3 workflows active (Actions-permissions endpoint 403 for the fine-grained token, so Actions is inferred from active workflows) |

## Checker correction 2 (ChatGPT recheck of 43a1a4a9)
- Uploader followed symbolic links: `gh_render_run.py prepare` now refuses any link in a scene folder or on a copied path, and any file whose real path leaves the project; copies never follow links. R07 extended (link to a private file, to a private folder, and a linked timeline: all refused, nothing copied). Evidence: see the tests-first branch `step1c/tests-first` (R07 fails on 43a1a4a9) and the CI run of the commit after it.
- `uc-production` skill now separates built QC from planned QC, matching docs/GUIDE.md.

## Regression tests (R01-R08, `core/tests/regression_tests.py`)
- R01 capability limits: evidence can carry `limits`; a shot outside them, or with undeclared motion/features, is refused (the velocity-blur-on-fast-rotation failure of 12 Dec).
- R02 auto engine: lowest measured `s_per_frame` wins; unmeasured after, manifest order on ties.
- R03 fingerprint: a scene's whole folder is hashed (imported modules, assets); scenes must live in their own folder. threejs adapter 1.2.0; its 3 package evidence records re-keyed to 1.2.0 and re-demonstrated by T01/A05 in run 49115436486.
- R04 paths: absolute, `../` and root-escaping manifest paths refused; renderer file server uses segment containment; relative node_modules path works.
- R05 lock: `tools.lock.json` equals package.json, package-lock, ffmpeg pin, analyzer requirements and `uc.__version__`.
- R06 proxy: `proxy_native` scenes render proxy tiers at proxy size; every frame's PNG size is checked.
- R03/R04 extended (threejs 1.3.0): symlinked file/folder pointing outside the scene folder -> 404; any request outside the task's own server is blocked and fails the task.
- R07 upload: a render upload writes only project paths (never core, never workflows); a declared original project asset passes the repo check, undeclared media and references fail.
- R08 registry: the planner cached registries by object id; CPython reuses ids, so a new config could get a dead config's evidence. Now cached on the config object.

## UNKNOWN / UNVERIFIED
- Second-AI check of the corrections: not done yet (ChatGPT is the checker).
- Install in a different person's fresh Hark + GitHub account: not done (fresh runner + the owner's own account only).
- Black/frozen-frame detection, loudness check against target, caption sync check: planned, not built (docs/GUIDE.md).
- Files in the private/working sandbox folders were classified by folder, not file by file (docs/SANDBOX_INVENTORY.md).
- Native proxy on real production scenes: only the fixture is tested; existing scenes must opt in with `proxy_native`.
- Old project manifests whose scene sits in the project folder now fail closed until the scene moves to its own folder.
- Cost-based auto choice depends on `s_per_frame` evidence; the package registry has none yet, so manifest order still decides.
- BtbN ffmpeg release asset may be removed upstream; CI then relies on the actions cache. Mirror: not set up.
- edge-tts licence (NOASSERTION) and narration voice commercial rights; URW fonts (archive branch only); faster-whisper model weights licence.
- Archive branch and git history are public; Sorting Station example and fonts remain visible there.
- Generic audio stage (the sandbox one is project-coupled) and caption/word-timing job: not built.

## Next
Step 2: learning-first proof on one niche (3-6 references from the operator).
