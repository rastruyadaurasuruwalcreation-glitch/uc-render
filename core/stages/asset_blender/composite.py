# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Universal Creator contributors
# Composite check (M2; seed of the M3 compositor). Runs INSIDE Blender (bpy + the numpy Blender ships); started by
#   stage.py composite (which validates the inputs and computes every placement on the host side):
#   blender -b --factory-startup --python composite.py -- JOB.json
# JOB = {"plate": png, "out": png, "shadow_strength": 0..1,
#        "layers": [{"body": png, "shadow": png, "scale": s, "offset_px": [x, y]}]}  (offset = top-left on the plate, y down)
# Deterministic pixel maths only: plate x (1 - shadow alpha x strength), then the body "over" it, in the PNGs' own
# (sRGB-encoded) values. shortcut: sRGB-space blending, upgrade to linear-light blending in M3.
import bpy, json, sys
import numpy as np

JOB = json.load(open(sys.argv[sys.argv.index("--") + 1]))


def load(path, scale=None):
    im = bpy.data.images.load(path)
    if scale:
        im.scale(max(1, round(im.size[0] * scale)), max(1, round(im.size[1] * scale)))
    w, h = im.size; a = np.empty(w * h * 4, np.float32); im.pixels.foreach_get(a)
    return a.reshape(h, w, 4)[::-1].copy()          # Blender rows start at the bottom: flip to top-left origin


def paste(dst, src, x, y, fn):
    H, W = dst.shape[:2]; h, w = src.shape[:2]
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
    if x0 < x1 and y0 < y1:
        fn(dst[y0:y1, x0:x1], src[y0 - y:y1 - y, x0 - x:x1 - x])


plate = load(JOB["plate"]); plate[..., 3] = 1.0; k = JOB.get("shadow_strength", 0.85)
for L in JOB["layers"]:                             # all shadows first, so no shadow falls on another character's body
    x, y = (round(v) for v in L["offset_px"])
    def shade(d, s): d[..., :3] *= (1.0 - s[..., 3:4] * k)
    paste(plate, load(L["shadow"], L["scale"]), x, y, shade)
for L in JOB["layers"]:
    x, y = (round(v) for v in L["offset_px"])
    def over(d, s): d[..., :3] = s[..., :3] * s[..., 3:4] + d[..., :3] * (1.0 - s[..., 3:4])
    paste(plate, load(L["body"], L["scale"]), x, y, over)

H, W = plate.shape[:2]
out = bpy.data.images.new("composite", W, H, alpha=False)
out.pixels.foreach_set(np.clip(plate[::-1], 0, 1).ravel())
out.filepath_raw = JOB["out"]; out.file_format = "PNG"; out.save()
