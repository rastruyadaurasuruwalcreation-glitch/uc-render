# Hybrid contract (draft): WebGL + DOM/SVG compositions rendered by the HyperFrames adapter

Status: draft, 19 Dec 2026. Measured in the sandbox (arm64) and on GitHub ubuntu-24.04 (ci run 50468984305, hf-adapter run 50468984448). Only facts measured by tests are stated; everything else is TODO.
Engine: `hyperframes` adapter 1.0.0 = HyperFrames CLI 0.10.49, engine-env chrome-headless-shell (build dir
`chromium_headless_shell-1255`), software GL (`--no-browser-gpu`), `--format png-sequence`, one worker.
Fixture: `core/fixtures/hyperframes_orbit/` (original, 640x360, 30 fps, 1 s). Evidence: test H05 (and H01/H02),
numbers in the test results (`detail` of each test) and in `notes/impl/A_hyperframes.md` of the build log.

## Input (what the adapter accepts)
- A composition folder with `index.html` at its root. Root element: `data-composition-id`, `data-width`, `data-height`
  (must equal the engine profile's `native_resolution`), `data-duration` (seconds; a shot may not need more frames),
  optional `data-fps` (must equal the manifest fps). Children with `class="clip"` and `data-start`/`data-duration`.
- Drawing is a pure function of composition time: listen to `hf-seek`, draw from `e.detail.time`, pass the work to
  `e.detail.waitUntil(promise)`; register async setup in `window.__hf.buildReady[key]`.
- Pinned libraries are mounted by the adapter at `./_uc_lib/three/three.module.js` (+ `three.core.js`); import Three.js
  through an importmap `{"three": "./_uc_lib/three/three.module.js"}`. HyperFrames' bundler accepted the local importmap
  as is (H01-H03 render it). The folder must not contain `_uc_lib/`, symbolic links, or network references
  (src/href/import/url()/importmap values starting with `http(s)://` or `//`): the adapter refuses them (H04).
- Time mapping: frame i of a shot is drawn at t = (i - shot.frames[0] + shot.composition_frame_offset) / fps.

## Measured facts
| Contract item | Result | Test |
|---|---|---|
| Frame range exactness | `--start/--end` from exact frame indices render exactly the requested frames, verified by the frame index each frame paints: [10,20) at 30 fps (1/3 s boundaries), [7,8), [29,30); proxy tier step 2 -> frames 4,6,8,10 rendered at 15 fps | H01 |
| Determinism | same range rendered twice -> identical PNG bytes (30/30 frames), same machine | H02 |
| Chunk invariance | 3 chunks of 10 frames == one 30-frame render, byte-identical PNGs | H02 |
| Alpha | PNG sequence is RGBA; empty background alpha 0, opaque DOM element alpha 255; partial-alpha pixels have rgb > alpha, i.e. **straight (unpremultiplied)** alpha in the PNGs | H05 |
| Alpha in the pipeline | the chunk encode (ffv1 yuv444p) drops alpha; transparent areas become their stored rgb (black). RGBA delivery needs the PNGs (or an alpha-capable chunk codec): TODO | code reading [I] |
| Colour (sRGB) | DOM `#3366cc` and WebGL `#cc6633` (unlit, `toneMapped:false`, `outputColorSpace=SRGB`) round-trip exactly in the PNG (error 0); through ffv1 yuv444p max error 1 level; through H.264 yuv420p CRF 18 max error 3 levels (2-3 on GitHub) when decoded with the same (BT.601 default) matrix | H05 |
| Colour tagging risk | the master encode is untagged yuv420p (ffmpeg default BT.601 matrix); a player that assumes BT.709 shows errors up to 8 levels (GitHub x86_64, ffmpeg 8.1.4) / 10 levels (sandbox arm64, ffmpeg 7.1.6) on the same patches. Fix (tag or convert to BT.709) is a finishing change: TODO | H05 |
| Anchor projection | a 3D point projected in JS (`Vector3.project`) and drawn as an SVG ring lands on the WebGL-rendered marker: centroid error max 0.70 px, mean 0.26 px over 9 sampled frames (same on sandbox arm64 and GitHub x86_64) | H05 |
| Timing | a HyperFrames clip with `data-start="0.4"` first appears at frame 12 (30 fps) and stays through frame 29; every frame's painted index equals its frame number | H05 |

## Not handled / TODO
- Occlusion: an overlay pinned to a 3D anchor is drawn on top even when the anchor is hidden behind geometry (seen in
  the fixture contact sheet, frame 15); compositions must hide/clip overlays themselves. TODO: a measured occlusion helper.
- GSAP timelines (HyperFrames' default animation path) are not exercised: GSAP is not vendored; HyperFrames fetches it
  from a CDN unless `HYPERFRAMES_GSAP_BASE_URL` is set. TODO before compositions use GSAP.
- Fonts: the fixture uses `sans-serif` from the host; cross-machine text identity is not measured. TODO: vendored fonts.
- Cross-machine determinism (sandbox arm64 vs GitHub x86_64) is not claimed; task keys include browser build and chrome
  version so outputs from different engines are never mixed.
- Premultiplied input from WebGL with `premultipliedAlpha: true` is un-premultiplied by the capture; edge-colour
  accuracy of that conversion is not measured.
