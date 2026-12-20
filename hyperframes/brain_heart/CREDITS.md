# Brain + Heart lounge (HyperFrames composition)

Built with code (Three.js 0.187, HyperFrames). No AI image generation was used for the frames.

## Models
- `assets/models/brain_hra.glb` — HRA Brain male v1.3, Allen Human Reference Atlas 3D (Ding et al. 2016), Human Reference Atlas / HuBMAP. Licence: CC BY 4.0. https://purl.humanatlas.io/ref-organ/brain-male/v1.3 . Modified: parts removed, smoothed, recoloured.
- `assets/models/heart_grab3d.glb` — "Human Heart" (light) by Grab3D, CC0 1.0. AI disclosure from the author: base mesh generated with an AI image-to-3D tool (Meshy), then cleaned up in Blender. Not used by the still-v2 scene (kept for the earlier animation).
- Heart in still v2: original procedural geometry (`assets/heart_sdf.js`: signed-distance ventricle, atria and hollow vessel tubes, marching cubes, Taubin smoothing). No external model.
- Snack packets, wall, table and vessel textures: original procedural canvas drawings in `assets/scene.js`.

## Libraries
- three.js (MIT), loaded from jsDelivr.
- HyperFrames by HeyGen (Apache 2.0), installed in CI.
