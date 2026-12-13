"""Three.js adapter: drives any scene HTML that exposes window.info.ready and
window.renderFrame(i) -> {url: PNG dataURL}. Per-frame state comes from data files
served at the scene's own URLs (data_routes), sliced to the task's frame range."""
import json, os, queue, re, struct, subprocess, threading, time
from pathlib import Path
from .base import EngineAdapter, Session, AdapterError, TaskTimeout
from ..util import sha256_text, hash_obj, kill_tree, tree_sha


class ThreeJSAdapter(EngineAdapter):
    name = "threejs"
    version = "1.3.0"   # 1.3.0: real-path containment, external requests blocked; 1.2.0: scene-folder fingerprint, native proxy, frame size check
    engine_capabilities = frozenset({"webgl3d", "pbr_materials", "instancing", "postfx_bloom_dof",
                              "subframe_motion_blur", "cpu_only"})
    temporal = False  # stateless per frame: frame i depends only on timeline[i]

    def native(self, profile):
        return tuple(profile.get("native_resolution", [1280, 720]))

    def render_size(self, profile, tier):
        """Pixels the browser renders. proxy_native scenes (sized from the viewport) render a scaled tier at its own size
        instead of full size + downscale; everything else renders native."""
        w, h = self.native(profile); sc = (tier or {}).get("scale", 1.0)
        return (int(w * sc), int(h * sc)) if profile.get("proxy_native") and sc != 1.0 else (w, h)

    def output_reasons(self, profile, tier, output):
        w, h = self.native(profile)
        scale = tier.get("scale", 1.0)
        want = (output["width"] * scale, output["height"] * scale)
        if tier.get("name") == "final" and (w, h) != (output["width"], output["height"]):
            return [f"final output {output['width']}x{output['height']} != scene native {w}x{h}; "
                    "refusing to change resolution silently"]
        if want[0] > w or want[1] > h:
            return [f"tier needs {want} but scene renders {w}x{h} (no upscaling allowed)"]
        return []

    def _nm(self):
        nm = self.cfg.node_modules
        if not nm or not (nm / "playwright-core").exists() or not (nm / "three").exists():
            raise AdapterError("config.node_modules must contain playwright-core and three")
        return nm

    def fingerprint(self, profile, manifest):
        nm = self._nm()
        scene = manifest.resolve(profile["scene"])
        if scene.parent == manifest.dir or scene.parent in manifest.dir.parents:
            raise AdapterError(f"scene {profile['scene']} must live in its own folder (not the project folder or above): "
                               "its whole folder is fingerprinted so imported modules and assets re-key renders")
        env = self.cfg.env()
        browsers = env.get("PLAYWRIGHT_BROWSERS_PATH")
        # build directory NAMES only (e.g. chromium_headless_shell-1255): versions, never machine paths
        brev = sorted(p.name for p in Path(browsers).iterdir() if re.match(r"^[a-z_]+-\d+$", p.name)) \
            if browsers and Path(browsers).exists() else []
        return {"adapter": self.name, "adapter_version": self.version,
                "renderer_js_sha": sha256_text(Path(__file__).with_name("threejs_render.mjs"))[:16],
                "three": json.loads((nm / "three" / "package.json").read_text())["version"],
                "playwright_core": json.loads((nm / "playwright-core" / "package.json").read_text())["version"],
                "browser_builds": brev, "scene_sha": sha256_text(scene), "scene_tree_sha": tree_sha(scene.parent),
                "native_resolution": list(self.native(profile)), "proxy_native": bool(profile.get("proxy_native"))}

    def _load_data(self, shot, manifest):
        data = shot.get("data", {})
        tl = json.loads(manifest.resolve(data["timeline"]).read_text())
        params = json.loads(manifest.resolve(data["params"]).read_text()) if data.get("params") else {}
        return tl, params

    def task_inputs(self, shot, frames, profile, manifest):
        tl, params = self._load_data(shot, manifest)
        fs = set(frames)
        rows = [f for f in tl["frames"] if f["i"] in fs]
        if len(rows) != len(fs):
            raise AdapterError(f"timeline lacks frames for shot {shot['id']}: {sorted(fs - {r['i'] for r in rows})[:5]}")
        key = shot.get("data", {}).get("shot_key", shot["id"])
        glob = {k: v for k, v in tl.items() if k != "frames"}   # scene-wide data (e.g. layout constants)
        return {"timeline_rows_hash": hash_obj(rows), "timeline_globals_hash": hash_obj(glob), "params": params.get(key, {}),
                "scene_params": shot.get("scene_params", {})}

    def prepare(self, task, data_dir, manifest):
        shot = task["_shot"]
        tl, params = self._load_data(shot, manifest)
        fs = set(task["frames"])
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        rows = [f for f in tl["frames"] if f["i"] in fs]
        glob = {k: v for k, v in tl.items() if k != "frames"}
        (Path(data_dir) / "timeline.json").write_text(json.dumps({**glob, "frames": rows}))
        key = shot.get("data", {}).get("shot_key", shot["id"])
        (Path(data_dir) / "shot_params.json").write_text(json.dumps({key: params.get(key, {})} if params else {}))

    def open_session(self, profile, manifest, tier):
        return ThreeJSSession(self, profile, manifest, tier)


class ThreeJSSession(Session):
    """One node+browser process tree per session. The node process starts in its own session/process
    group; on timeout, failure, close or interpreter exit the whole tree (browser included) is killed."""
    def __init__(self, ad, profile, manifest, tier=None):
        w, h = self.size = ad.render_size(profile, tier)
        cmd = [ad.cfg.node, str(Path(__file__).with_name("threejs_render.mjs")),
               str(manifest.resolve(profile["scene"])), str(ad._nm()), str(w), str(h)]
        t0 = time.time()
        kw = {"start_new_session": True} if os.name != "nt" else {"creationflags": 0x00000200}  # CREATE_NEW_PROCESS_GROUP
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, env=ad.cfg.env(), bufsize=1, **kw)
        self.killed_pids = []
        self._register()
        self._q = queue.Queue()
        self._err = []
        threading.Thread(target=self._pump, args=(self.p.stdout, self._q), daemon=True).start()
        threading.Thread(target=self._pump_err, daemon=True).start()
        start_timeout = float(ad.cfg.raw.get("limits", {}).get("session_start_timeout_s", 120))
        line = self._readline(start_timeout, "renderer start")
        if not line:
            self.kill()
            raise AdapterError("renderer failed to start: " + "".join(self._err)[-1500:])
        self.launch = json.loads(line); self.launch["wall_s"] = round(time.time() - t0, 2)

    @staticmethod
    def _pump(stream, q):
        for line in iter(stream.readline, ""):
            q.put(line)
        q.put(None)

    def _pump_err(self):
        for line in iter(self.p.stderr.readline, ""):
            self._err.append(line); del self._err[:-50]

    def _readline(self, timeout, what):
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            pids = self.kill()
            raise TaskTimeout(f"timeout after {timeout}s during {what}; killed process tree pids={pids}")

    def render(self, task, data_dir, frames_dir):
        msg = {"task_id": task["task_id"], "data_dir": str(data_dir), "out_dir": str(frames_dir),
               "frames": task["frames"], "params": task["_shot"].get("scene_params", {})}
        self.p.stdin.write(json.dumps(msg) + "\n"); self.p.stdin.flush()
        line = self._readline(self.timeout_s or 6 * 3600, f"task {task['task_id']}")
        if not line:
            raise AdapterError("renderer died: " + "".join(self._err)[-1500:])
        r = json.loads(line)
        if not r.get("ok"):
            raise AdapterError("render errors: " + "; ".join(r.get("errors", []))[:1500])
        pngs = sorted(Path(frames_dir).glob("f_*.png"))
        if len(pngs) != len(task["frames"]):
            raise AdapterError(f"renderer wrote {len(pngs)} frames, task has {len(task['frames'])}")
        for p in pngs:                       # every frame must be exactly the size this session renders
            with open(p, "rb") as f:
                head = f.read(24)
            if head[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", head[16:24]) != self.size:
                got = struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else "not a PNG"
                raise AdapterError(f"frame {p.name} is {got}, expected {self.size[0]}x{self.size[1]}")
        return {"setup_s": r.get("setup_ms", 0) / 1000,
                "frame_wall_s": [f["wall_ms"] / 1000 for f in r["frames"]]}

    def kill(self):
        pids = kill_tree(self.p) if self.p.poll() is None else kill_tree(self.p.pid)
        self.killed_pids = pids
        self._unregister()
        return pids

    def close(self):
        try:
            self.p.stdin.close(); self.p.wait(timeout=30)
        except Exception:
            pass
        self.kill()            # reap any browser process left in the tree
