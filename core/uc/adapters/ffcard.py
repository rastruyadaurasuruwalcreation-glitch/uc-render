"""Second adapter (extensibility test only, not a creative capability):
a flat title card rendered by ffmpeg. Proves a new engine plugs in without core changes."""
import time
from pathlib import Path
from .base import EngineAdapter, Session
from ..util import run, hash_obj, ffmpeg_version

class FFCardAdapter(EngineAdapter):
    name = "ffcard"
    version = "1.1.0"   # 1.1.0: portable fingerprint (normalised ffmpeg version), task timeout
    engine_capabilities = frozenset({"title_card", "any_resolution", "cpu_only"})
    default_recipe = "ffcard:flat_color"
    temporal = False

    def fingerprint(self, profile, manifest):
        return {"adapter": self.name, "adapter_version": self.version, "ffmpeg": ffmpeg_version()}

    def task_inputs(self, shot, frames, profile, manifest):
        return {"card": shot.get("card", {}), "size": [manifest.output["width"], manifest.output["height"]]}

    def open_session(self, profile, manifest, tier):
        return FFCardSession(manifest, tier)

class FFCardSession(Session):
    def __init__(self, manifest, tier):
        self.m = manifest; self.tier = tier
    def render(self, task, data_dir, frames_dir):
        card = task["_shot"].get("card", {})
        w, h = self.m.output["width"], self.m.output["height"]
        color = card.get("color", "0x101018")
        t0 = time.time()
        Path(frames_dir).mkdir(parents=True, exist_ok=True)
        n = len(task["frames"])
        run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}:r=30",
             "-frames:v", str(n), "-start_number", "0", str(Path(frames_dir) / "f_%06d.png")],
            timeout=self.timeout_s)
        dt = time.time() - t0
        return {"setup_s": 0.0, "frame_wall_s": [dt / max(n, 1)] * n}
