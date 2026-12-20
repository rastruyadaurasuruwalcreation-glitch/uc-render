#!/usr/bin/env python3
"""Validate a reusable visual style profile before rendering (stdlib only)."""
import json
import re
import sys
from pathlib import Path

def fail(message):
    print(f"style profile invalid: {message}", file=sys.stderr)
    raise SystemExit(1)

def main():
    if len(sys.argv) != 2:
        fail("usage: validate_style_profile.py PROFILE.json")
    path = Path(sys.argv[1])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(str(exc))
    required = ("schema", "id", "observed", "style_parameters", "reuse_rules")
    missing = [key for key in required if key not in data]
    if missing:
        fail("missing keys: " + ", ".join(missing))
    if data["schema"] != "uc.visual_style_profile/1":
        fail("unsupported schema version")
    if not re.fullmatch(r"[a-z0-9_]+", data["id"]):
        fail("id must use lowercase letters, digits, and underscores")
    observed = data["observed"]
    for key in ("format", "render_style", "composition", "palette", "lighting", "materials", "camera", "tone"):
        if key not in observed:
            fail(f"observed.{key} is required")
    params = data["style_parameters"]
    if not re.fullmatch(r"[0-9]+:[0-9]+", str(params.get("aspect_ratio", ""))):
        fail("style_parameters.aspect_ratio must look like 16:9")
    resolution = params.get("resolution_reference")
    if not isinstance(resolution, list) or len(resolution) != 2 or any(not isinstance(v, int) or v < 64 for v in resolution):
        fail("style_parameters.resolution_reference must contain two integers >= 64")
    palette = params.get("palette_hex")
    if not isinstance(palette, list) or len(palette) < 3 or any(not isinstance(v, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", v) for v in palette):
        fail("style_parameters.palette_hex needs at least three #RRGGBB colours")
    fov = params.get("camera_fov_degrees")
    if not isinstance(fov, (int, float)) or not 1 < fov < 179:
        fail("style_parameters.camera_fov_degrees must be between 1 and 179")
    if not isinstance(data["reuse_rules"], list) or not data["reuse_rules"]:
        fail("reuse_rules must contain at least one rule")
    print(f"style profile valid: {data['id']} ({len(palette)} palette colours)")
if __name__ == "__main__":
    main()
