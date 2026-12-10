"""Generates the original fixture timelines (no reference material). Usage: python make_fixture.py <out_dir> <variant>"""
import json, math, sys
from pathlib import Path
out, variant = Path(sys.argv[1]), sys.argv[2]
out.mkdir(parents=True, exist_ok=True)
speed = 0.05 if variant == "a" else -0.08
frames = []
for i in range(0, 120):
    shot = "S1" if i < 60 else "S2"
    ang = 0.6 + i * 0.01 if shot == "S1" else 2.0 - (i - 60) * 0.015
    r = 7.5 if shot == "S1" else 5.5
    frames.append({"i": i, "shot": shot, "phase": i * speed, "cam": [r * math.cos(ang), 3.0 if shot == "S1" else 1.6, r * math.sin(ang)]})
(out / "timeline.json").write_text(json.dumps({"frames": frames}))
(out / "shot_params.json").write_text(json.dumps({"S1": {"exposure": 1.0}, "S2": {"exposure": 1.15}}))
(out / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nInfrastructure fixture " + variant.upper() + "\n\n2\n00:00:02,000 --> 00:00:04,500\nNot a creative sample.\n")
