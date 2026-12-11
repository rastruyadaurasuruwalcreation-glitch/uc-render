"""Writes the uc.adapter/1 task line for one layer of a preview project: every frame of timeline.json, proxy quality.
    python3 tools/preview_task.py <project_dir> <layer>"""
import json, sys
from pathlib import Path
proj, layer = Path(sys.argv[1]).resolve(), sys.argv[2]
n = json.loads((proj / "timeline.json").read_text())["frames"]
print(json.dumps({"task_id": layer, "data_dir": str(proj), "frames": list(range(n)),
                  "out_dir": str(Path("out/frames").resolve()), "params": {"quality": "proxy"}}))
