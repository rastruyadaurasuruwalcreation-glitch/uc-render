# Engine requests from niche acrobic-girls

Each request: what is missing, why, evidence. Engine keeper decides; merges only after tests pass.

## ER-01 Photoreal still plates for real past events (free)
- Missing: a way to make natural-looking, modern-camera-quality 9:16 plates of places that no longer exist (e.g. the Twin Towers, 1974) with people at real scale.
- Why: the niche is realistic documentary; available public-domain photos are faded 1970s slides (about 2 MP, colour cast).
- Evidence: owner rejected 4 slide-based previews on 15 Dec 2026 ("looks very old") and the filtered retry ("looks like effects").
- Question for keeper: can the M1 Blender asset stage (`uc_asset_build`) cover photoreal environments and a full-body human at real scale, free, on GitHub runners?

## ER-02 Natural colour restoration of archival photos
- Missing: a restoration step that removes fading and colour cast and keeps a natural look (no grain, tint, vignette, oversaturation or heavy sharpening), with a measurable pass/fail.
- Why: real photos must stay truthful proof but look clean next to modern shots.
- Evidence: simple per-channel stretch plus Lab cast removal left a magenta cast on 3 of 4 plates (15 Dec 2026).

## ER-03 Still preview job
- Missing: render selected frames of a manifest as PNG previews on GitHub (owner approves stills before any full render).
- Why: owner's rule is stills first, then one scene, then the full Short.

## Already known (STATUS.md)
- Loudness check, black/frozen-frame check and caption sync are planned, not built. This niche needs all three before a full Short.
