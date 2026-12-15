# Asset stage: Blender character + set builder (M1, M2)

One data file (`core/specs/**/*.character.json`, schema `core/schemas/character.v1.schema.json`, or `*.set.json`, schema
`core/schemas/set.v1.schema.json`) -> one reusable builder. No asset-specific code: a new character, variant or set is a new
spec file. set.v1 reuses character.v1's `$defs` (material recipe, layers, lofted profile, rig id), merged by `stage.py`.

## Run
```
python3 stage.py key    SPEC --quality smoke|preview|final            # cache identity only
python3 stage.py build  SPEC --out ROOT --quality Q --blender EXE      # -> ROOT/<id>/<Q>/
python3 stage.py verify ROOT/<id>/<Q>                                   # Blender-free output check
python3 stage.py composite CHECK.composite.json --assets ROOT --out DIR --blender EXE   # characters on a set plate
```
On GitHub: `.github/workflows/uc_asset_build.yml` (workflow_dispatch: `specs` (1-6, one parallel job each), `quality`,
optional `composite`). Blender is the official 4.5 LTS
x64 tarball pinned by sha256 in `core/engine_env/blender_pin.json` (`core/tools/gh_setup_blender.sh`); official Linux builds
are x64 only.

## Stage contract (inputs / outputs / cache identity)
| | |
|---|---|
| Inputs | spec file (validated against `character.v1`; fail closed), quality preset, pinned Blender |
| Quality | `smoke`: first angle x first pose at spec resolution and samples; `preview`: same at 1/3 size, <=24 samples; `final`: every angle x pose. A set has one render (smoke == final) |
| Cache identity | `cache_key = sha256(canonical{spec, quality, IMPL, Blender pin version + sha256})`; key order and whitespace do not matter |
| Skip | a build is skipped when `asset_manifest.json` has the same key, was built by the pinned Blender, and every output still matches its sha256 |
| Set outputs | `<id>.blend`, `<id>_sharp.png` (master plate), `<id>_dof.png` (stylised depth blur from the depth pass: radius = blur_max_px x abs(1 - focus/depth)), `<id>_depth.exr`, `cameras.json` (camera, crop framings = longer-lens equivalents, marks with pixel + px_per_m, rig id) |
| Composite check | `stage.py composite`: re-verifies every input build, scales each body so its px_per_m at the ground contact equals the mark's, puts the contact on the mark; `composite.py` (Blender + numpy) draws shadows then bodies; writes `<id>.png` + `<id>.json` (placements, input + output sha256). Seed of the M3 compositor |
| Outputs | `<id>.blend` (editable master), per render `<render>_body.png` (RGBA, character only), `_shadow.png` (RGBA shadow-catcher pass, character hidden), `_depth.exr` (32-bit Z), `_mask.png` (16-bit alpha); `anchors.json` (world, normal, pixel, facing per anchor + `ground_contact`) |
| Identity record | `asset_manifest.json` (`core/schemas/asset_manifest.v1.schema.json`): spec sha256, cache key, builder IMPL, Blender version vs pin, output sha256 + bytes. Written only when every output exists |
| Measurements | `metrics.json`: install, setup (build), render and Blender wall seconds, peak RSS (`/usr/bin/time -v`), disk, output sizes, failures; `build_log.json`, `blender.log` |
| Versioning | `IMPL` in `stage.py`; `tests/impl_versions.py` fails CI when `blender_build.py` changes without a bump |

Mechanisms in `blender_build.py` (MIT): lofted-profile geometry (monotone outline curves, superellipse sections, elliptical
caps, subdivision, `bend` = spine curve); ordered surface layers (geometry: groove, ribs, crease, noise; shader bump: papillae
scatter, fine noise); material recipe (Principled: SSS random walk, height gradient, colour variation, cavity colour from
curvature, roughness variation, coat with micro roughness variation, coat broken into wet patches whose normal follows only
`film_follow` of the bumps, optional transmission, emission); attached parts (ellipsoid, capsule, or a lofted shape with its
own layers and material, with rotation); poses (curl, lean, squash); anchors (+ `px_per_m_at_contact`); shared light rigs
`soft3pt_v1` and `soft_wet_v2` (high soft key = short contact shadow, glossy-only sheen card, shadowless rim; a set places it
at its `rig_anchor` exactly as for a character there); spec camera; set props (box, cylinder, sphere, lofted; bevel, cloud
displacement, repeat) and practical lights.

## Not connected to the shot planner yet (TODO M3)
The planner (`uc/plan.py`, `uc/execplan.py`) plans per-shot frame tasks for `uc.adapter/1` engines; an asset build is a
pre-production step with no frames, so wiring it in is not a one-line extension. M3: let a project manifest list
`assets: [{spec, quality}]`, resolve each to its `cache_key`, and make shot tasks depend on the asset manifest's output
sha256s (so a changed asset re-keys the shots that use it). Until then the stage runs on its own (CLI / workflow).
