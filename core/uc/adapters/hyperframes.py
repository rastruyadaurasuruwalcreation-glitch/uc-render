"""HyperFrames adapter (uc.adapter/1): renders a HyperFrames composition folder (index.html at its root, root element
with data-composition-id/data-width/data-height/data-duration) for an exact frame range through the pinned
`hyperframes` CLI (engine_env/hyperframes) as an RGBA PNG sequence, with the engine env's pinned headless Chromium.

Composition time: frame i of a shot is drawn at t = (i - shot.frames[0] + shot.composition_frame_offset) / fps.
Pinned libraries are mounted into a staged copy of the folder at ./_uc_lib/ (three/three.module.js + three.core.js), so
a composition imports Three.js through an importmap and nothing is fetched from the network at render time.
shortcut: one CLI process (browser launch included) per chunk; the CLI has no persistent session. Upgrade to the
HyperFrames producer API when measured setup_s dominates chunk time."""
import json, os, re, shutil, struct, subprocess, tempfile, time
from fractions import Fraction
from pathlib import Path
from .base import EngineAdapter, Session, AdapterError, TaskTimeout
from ..util import sha256_text, tree_sha, kill_tree

UC = Path(__file__).resolve().parents[2]
LIB = "_uc_lib"
# a reference that would make the browser fetch from the network (attributes, imports, css url(), importmap values)
NET = re.compile(r"""(?:\b(?:src|href|from|import)\s*=?\s*\(?\s*["']?|url\(\s*["']?|:\s*["'])(?:https?:)?//[a-z0-9]""", re.I)
ENV = {"HYPERFRAMES_SKIP_SKILLS": "1", "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1",
       "HYPERFRAMES_NO_UPDATE_CHECK": "1", "PRODUCER_PAGE_UNRESPONSIVE_TIMEOUT_MS": "0", "HYPERFRAMES_RENDER_LOCK": "off"}
FLAGS = ["--format", "png-sequence", "--workers", "1", "--no-browser-gpu", "--player-ready-timeout", "600000",
         "--protocol-timeout", "900000", "--frames-cache-dir", "off"]


def _attr(html, name):
    m = re.search(r"<[^>]*data-composition-id[^>]*>", html)
    if not m:
        raise AdapterError("composition index.html has no root element with data-composition-id")
    a = re.search(rf'\b{name}\s*=\s*"([^"]*)"', m.group(0))
    return a.group(1) if a else None


class HyperFramesAdapter(EngineAdapter):
    name = "hyperframes"
    version = "1.0.0"
    engine_capabilities = frozenset({"webgl3d", "dom_overlay", "cpu_only", "rgba_frames"})
    temporal = False   # a frame is drawn from its own time (seek), never from earlier frames
    _browser_cache = {}

    def native(self, profile):
        return tuple(profile.get("native_resolution", [1280, 720]))

    def output_reasons(self, profile, tier, output):
        w, h = self.native(profile); sc = tier.get("scale", 1.0)
        if tier.get("name") == "final" and (w, h) != (output["width"], output["height"]):
            return [f"final output {output['width']}x{output['height']} != composition native {w}x{h}; refusing to change resolution silently"]
        if output["width"] * sc > w or output["height"] * sc > h:
            return [f"tier needs {output['width'] * sc}x{output['height'] * sc} but the composition renders {w}x{h} (no upscaling)"]
        f = Fraction(output["fps"]).limit_denominator(1001) / tier.get("frame_step", 1)
        if not 1 <= f <= 240:
            return [f"render fps {f} outside HyperFrames' 1-240"]
        return []

    # -- pinned tools --
    def _prefix(self):
        p = self.cfg.p(self.cfg.raw["hyperframes_prefix"]) if self.cfg.raw.get("hyperframes_prefix") else UC / "engine_env" / "hyperframes"
        pkg = p / "node_modules" / "hyperframes" / "package.json"
        if not pkg.exists():
            raise AdapterError("hyperframes is not installed: npm ci --prefix engine_env/hyperframes --ignore-scripts")
        bin_ = p / "node_modules" / "hyperframes" / json.loads(pkg.read_text())["bin"]["hyperframes"]
        return p, bin_, json.loads(pkg.read_text())["version"]

    def _browser(self):
        """The engine env's pinned chrome-headless-shell (same build the threejs adapter uses)."""
        root = self.cfg.env().get("PLAYWRIGHT_BROWSERS_PATH")
        hits = sorted(Path(root).glob("chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell*")) if root else []
        hits = [h for h in hits if h.is_file() and h.suffix in ("", ".exe")]
        if not hits:
            raise AdapterError("no chrome-headless-shell under PLAYWRIGHT_BROWSERS_PATH (playwright-core install chromium-headless-shell)")
        exe = hits[-1]
        if exe not in self._browser_cache:
            out = subprocess.run([str(exe), "--version"], capture_output=True, text=True, env=self.cfg.env(), timeout=60).stdout
            m = re.search(r"\d+\.\d+\.\d+\.\d+", out)
            self._browser_cache[exe] = (exe.parents[1].name, m.group(0) if m else "unknown")
        return exe, *self._browser_cache[exe]

    def _three(self):
        nm = self.cfg.node_modules
        b = nm / "three" / "build" if nm else None
        if not b or not (b / "three.module.js").exists():
            raise AdapterError("config.node_modules must contain three (mounted at ./_uc_lib/three/)")
        return b, json.loads((nm / "three" / "package.json").read_text())["version"]

    # -- composition checks --
    def composition(self, profile, manifest):
        idx = manifest.resolve(profile["scene"])
        if idx.name != "index.html":
            raise AdapterError(f"scene {profile['scene']} must be a composition folder's index.html")
        d = idx.parent
        if d == manifest.dir or d in manifest.dir.parents:
            raise AdapterError(f"composition {profile['scene']} must live in its own folder (the whole folder is fingerprinted)")
        if (d / LIB).exists():
            raise AdapterError(f"composition folder must not contain {LIB}/ (reserved for pinned libraries)")
        html = idx.read_text(encoding="utf-8")
        w, h = _attr(html, "data-width"), _attr(html, "data-height")
        if (w, h) != tuple(str(v) for v in self.native(profile)):
            raise AdapterError(f"composition data-width/data-height {w}x{h} != declared native_resolution {list(self.native(profile))}")
        dur = _attr(html, "data-duration")
        if dur is None:
            raise AdapterError("composition root has no data-duration")
        fps = _attr(html, "data-fps")
        if fps is not None and Fraction(fps) != Fraction(manifest.output["fps"]):
            raise AdapterError(f"composition data-fps {fps} != manifest fps {manifest.output['fps']}")
        for p in sorted(d.rglob("*")):
            if p.is_symlink():
                raise AdapterError(f"symbolic link in composition folder (refused): {p.relative_to(d)}")
            if p.is_file() and p.suffix.lower() in (".html", ".js", ".mjs", ".css", ".json", ".svg"):
                m = NET.search(p.read_text(encoding="utf-8", errors="replace"))
                if m:
                    raise AdapterError(f"network reference in {p.relative_to(d)} ({m.group(0)!r}): renders must not fetch; "
                                       f"vendor the file into the folder or use ./{LIB}/")
        return d, Fraction(dur)

    def fingerprint(self, profile, manifest):
        d, _ = self.composition(profile, manifest)
        _, _, hfv = self._prefix(); _, build, chrome = self._browser(); _, three = self._three()
        return {"adapter": self.name, "adapter_version": self.version, "hyperframes": hfv, "three": three,
                "browser_build": build, "chrome": chrome, "flags": FLAGS, "env": ENV,
                "scene_sha": sha256_text(d / "index.html"), "scene_tree_sha": tree_sha(d),
                "native_resolution": list(self.native(profile))}

    def task_inputs(self, shot, frames, profile, manifest):
        _, dur = self.composition(profile, manifest)
        off = int(shot.get("composition_frame_offset", 0))
        fps = Fraction(manifest.output["fps"]).limit_denominator(1001)
        last = shot["frames"][1] - shot["frames"][0] + off
        if Fraction(last + 1) / fps > dur:
            raise AdapterError(f"shot {shot['id']} needs composition frames up to {last} but data-duration {dur}s holds "
                               f"{int(dur * fps)} frames at {fps} fps")
        return {"shot_first": shot["frames"][0], "composition_frame_offset": off, "variables": shot.get("variables", {})}

    def open_session(self, profile, manifest, tier):
        return HyperFramesSession(self, profile, manifest, tier)


class HyperFramesSession(Session):
    def __init__(self, ad, profile, manifest, tier):
        self.ad, self.prof, self.m, self.tier = ad, profile, manifest, tier
        self.size = ad.native(profile)
        self.prefix, self.bin, _ = ad._prefix()
        self.exe = ad._browser()[0]
        self.home = Path(tempfile.mkdtemp(prefix="uc_hf_"))       # isolated HyperFrames config (telemetry off, no ~ writes)
        self.env = {**ad.cfg.env(), **ENV, "HYPERFRAMES_BROWSER_PATH": str(self.exe), "HYPERFRAMES_CONFIG_DIR": str(self.home)}
        self.p = None
        self._register()
        self._run([ad.cfg.node, str(self.bin), "telemetry", "disable"], 120)

    def _run(self, cmd, timeout):
        kw = {"start_new_session": True} if os.name != "nt" else {"creationflags": 0x00000200}
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=self.env,
                                  cwd=str(self.home), **kw)
        try:
            out, _ = self.p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            pids = self.kill()
            raise TaskTimeout(f"hyperframes timeout after {timeout}s; killed process tree pids={pids}")
        if self.p.returncode != 0:
            raise AdapterError(f"hyperframes exit {self.p.returncode}: {out[-1500:]}")
        return out

    def render(self, task, data_dir, frames_dir):
        shot = task["_shot"]; fr = task["frames"]; step = self.tier.get("frame_step", 1)
        if any(b - a != step for a, b in zip(fr, fr[1:])):
            raise AdapterError(f"task frames are not one contiguous range with step {step}")
        d, _ = self.ad.composition(self.prof, self.m)
        stage = Path(data_dir) / "comp"; shutil.rmtree(stage, ignore_errors=True)
        shutil.copytree(d, stage, ignore=shutil.ignore_patterns("__pycache__", ".git", "node_modules"))
        tb, _ = self.ad._three(); (stage / LIB / "three").mkdir(parents=True)
        for f in ("three.module.js", "three.core.js"):
            shutil.copy2(tb / f, stage / LIB / "three" / f)
        fps = Fraction(self.m.output["fps"]).limit_denominator(1001)
        rfps = fps / step
        k0 = fr[0] - shot["frames"][0] + int(shot.get("composition_frame_offset", 0))
        start = Fraction(k0) / fps; end = start + Fraction(len(fr)) / rfps
        out = Path(data_dir) / "hf_out"; shutil.rmtree(out, ignore_errors=True)
        cmd = [self.ad.cfg.node, str(self.bin), "render", str(stage), "--output", str(out), "--fps",
               str(rfps.numerator) if rfps.denominator == 1 else f"{rfps.numerator}/{rfps.denominator}",
               "--start", repr(float(start)), "--end", repr(float(end)), *FLAGS]
        if shot.get("variables"):
            cmd += ["--variables", json.dumps(shot["variables"])]
        t0 = time.time()
        log = self._run(cmd, self.timeout_s or 6 * 3600)
        wall = time.time() - t0
        pngs = sorted(out.glob("frame_*.png"))
        if len(pngs) != len(fr):
            raise AdapterError(f"hyperframes wrote {len(pngs)} frames, task has {len(fr)}: {log[-800:]}")
        Path(frames_dir).mkdir(parents=True, exist_ok=True)
        for k, p in enumerate(pngs):
            with open(p, "rb") as f:
                head = f.read(24)
            if head[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", head[16:24]) != self.size:
                raise AdapterError(f"frame {p.name} is not a {self.size[0]}x{self.size[1]} PNG")
            shutil.move(str(p), Path(frames_dir) / f"f_{k:06d}.png")
        m = re.search(r"capture ([\d.]+)s", log)
        cap = float(m.group(1)) if m else wall
        # HyperFrames reports capture time per render, not per frame: frame_wall_s is the mean (shortcut: no per-frame stamps)
        return {"setup_s": round(max(wall - cap, 0.0), 3), "frame_wall_s": [cap / len(fr)] * len(fr), "wall_s": round(wall, 3)}

    def kill(self):
        pids = []
        if self.p is not None and self.p.poll() is None:
            pids = kill_tree(self.p)
        self._unregister()
        return pids

    def close(self):
        self.kill()
        shutil.rmtree(self.home, ignore_errors=True)
