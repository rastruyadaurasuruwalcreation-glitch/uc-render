# Brain + Heart lounge (HyperFrames composition)

Built with code (Three.js 0.187, HyperFrames). No AI image generation was used for the frames.

## Models
- `assets/models/brain_hra.glb` — HRA Brain male v1.3, Allen Human Reference Atlas 3D (Ding et al. 2016), Human Reference Atlas / HuBMAP. Licence: CC BY 4.0. https://purl.humanatlas.io/ref-organ/brain-male/v1.3 . Modified: parts removed, smoothed, recoloured.
- `assets/models/heart_grab3d.glb` — "Human Heart" (light) by Grab3D, CC0 1.0. AI disclosure from the author: base mesh generated with an AI image-to-3D tool (Meshy), then cleaned up in Blender. Modified here: voxel remesh + blur (stylised), recoloured.

## Libraries
- three.js (MIT), loaded from jsDelivr.
- HyperFrames by HeyGen (Apache 2.0), installed in CI.
