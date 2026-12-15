# Asset stage: Blender character builder (M1)

One data file (`core/specs/**/*.character.json`, schema `core/schemas/character.v1.schema.json`) -> one reusable builder.
No character-specific code: a new character or a variant is a new spec file.

## Run
```
python3 stage.py key    SPEC --quality smoke|preview|final            # cache identity only
python3 stage.py build  SPEC --out ROOT --quality Q --blender EXE      # -> ROOT/<id>/<Q>/
python3 stage.py verify ROOT/<id>/<Q>                                   # Blender-free output check
```
On GitHub: `.github/workflows/uc_asset_build.yml` (workflow_dispatch: `spec`, `quality`). Blender is the official 4.5 LTS
x64 tarball pinned by sha256 in `core/engine_env/blender_pin.json` (`core/tools/gh_setup_blender.sh`); official Linux builds
are x64 only.

## Stage contract (inputs / outputs / cache identity)
| | |
|---|---|
| Inputs | spec file (validated against `character.v1`; fail closed), quality preset, pinned Blender |
| Quality | `smoke`: first angle x first pose at spec resolution and samples; `preview`: same at 1/3 size, <=24 samples; `final`: every angle x pose |
| Cache identity | `cache_key = sha256(canonical{spec, quality, IMPL, Blender pin version + sha256})`; key order and whitespace do not matter |
| Skip | a build is skipped when `asset_manifest.json` has the same key, was built by the pinned Blender, and every output still matches its sha256 |
| Outputs | `<id>.blend` (editable master), per render `<render>_body.png` (RGBA, character only), `_shadow.png` (RGBA shadow-catcher pass, character hidden), `_depth.exr` (32-bit Z), `_mask.png` (16-bit alpha); `anchors.json` (world, normal, pixel, facing per anchor + `ground_contact`) |
| Identity record | `asset_manifest.json` (`core/schemas/asset_manifest.v1.schema.json`): spec sha256, cache key, builder IMPL, Blender version vs pin, output sha256 + bytes. Written only when every output exists |
| Measurements | `metrics.json`: install, setup (build), render and Blender wall seconds, peak RSS (`/usr/bin/time -v`), disk, output sizes, failures; `build_log.json`, `blender.log` |
| Versioning | `IMPL` in `stage.py`; `tests/impl_versions.py` fails CI when `blender_build.py` changes without a bump |

Mechanisms in `blender_build.py` (MIT): lofted-profile geometry (monotone outline curves, superellipse sections, elliptical
caps, subdivision); ordered surface layers (geometry: groove, ribs, noise; shader bump: papillae scatter, fine noise);
material recipe (Principled: SSS random walk, colour variation, roughness variation, thin coat broken into wet patches whose
normal follows only `film_follow` of the bumps, optional transmission); poses (curl, lean, squash); anchors; shared
`soft3pt_v1` light rig; spec camera (focal, frame fill, elevation, target, horizontal offset).

## Not connected to the shot planner yet (TODO M3)
The planner (`uc/plan.py`, `uc/execplan.py`) plans per-shot frame tasks for `uc.adapter/1` engines; an asset build is a
pre-production step with no frames, so wiring it in is not a one-line extension. M3: let a project manifest list
`assets: [{spec, quality}]`, resolve each to its `cache_key`, and make shot tasks depend on the asset manifest's output
sha256s (so a changed asset re-keys the shots that use it). Until then the stage runs on its own (CLI / workflow).
