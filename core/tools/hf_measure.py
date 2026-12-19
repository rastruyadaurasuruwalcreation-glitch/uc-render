"""Measure the HyperFrames adapter on this machine: render the fixture (30 frames) as 1x30 and 3x10 chunks through
adapter sessions, report setup / per-frame / total seconds and write a contact sheet (ffmpeg tile).
  python tools/hf_measure.py <uc.config.json> <out_dir>"""
import json, shutil, subprocess, sys, tempfile, time
from pathlib import Path
UC = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(UC))
from uc.config import Config
from uc.manifest import Manifest
from uc import plan as P, adapters as A

cfg, out = Config(sys.argv[1]), Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp(prefix="uc_hfm_")); pd = tmp / "proj"; pd.mkdir()
m = {"schema": "uc.manifest/1.1", "project_id": "hf-measure", "niche_id": "synthetic-test", "reference_profile": "synthetic-ref@v1",
     "output": {"width": 640, "height": 360, "fps": 30}, "timing": {"driver": "fixed"}, "visual_spec": {"note": "fixture"},
     "engines": {"hf": {"adapter": "hyperframes", "scene": "root:uc/fixtures/hyperframes_orbit/index.html",
                        "native_resolution": [640, 360], "recipe": "fixture:hyperframes_orbit"}},
     "tiers": {"final": {"frame_step": 1, "scale": 1.0}}, "chunking": {"mode": "fixed", "frames": 30},
     "shots": [{"id": "H1", "engine": "hf", "frames": [0, 29], "requires": []}],
     "finishing": {"temporal_filters": [], "filters": []}, "captions": None, "audio": None, "delivery": {"crf": 18}, "assets": []}
(pd / "project.json").write_text(json.dumps(m))
man = Manifest(pd / "project.json", cfg); pl = P.build(man, cfg); task = pl["render"][0]
ad = A.get("hyperframes", cfg); res = {"fingerprint": ad.fingerprint(task["_profile"], man), "runs": {}}
for name, chunks in (("single_1x30", [range(0, 30)]), ("chunked_3x10", [range(0, 10), range(10, 20), range(20, 30)])):
    t0 = time.time(); s = ad.open_session(task["_profile"], man, P.tier_settings(man, "final")); s.timeout_s = 1800
    open_s = time.time() - t0; stats = []
    try:
        for k, r in enumerate(chunks):
            t = dict(task, frames=list(r)); fd = tmp / name / f"c{k}"
            st = s.render(t, tmp / name / f"d{k}", fd); stats.append({"frames": len(r), **{x: st[x] for x in ("setup_s", "wall_s")},
                                                                     "mean_frame_s": round(sum(st["frame_wall_s"]) / len(r), 3)})
    finally:
        s.close()
    res["runs"][name] = {"session_open_s": round(open_s, 2), "chunks": stats, "total_s": round(time.time() - t0, 2)}
seq = tmp / "seq"; seq.mkdir()
for i, p in enumerate(sorted((tmp / "single_1x30" / "c0").glob("f_*.png"))):
    shutil.copy2(p, seq / f"f_{i:06d}.png")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(seq / "f_%06d.png"), "-vf",
                "select='not(mod(n\\,3))',scale=320:180,tile=5x2:color=0x404040", "-frames:v", "1", str(out / "contact_sheet.png")], check=True)
(out / "hf_measure.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
shutil.rmtree(tmp, ignore_errors=True)
