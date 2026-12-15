# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Universal Creator contributors
"""Asset stage (M1 characters, M2 sets), host side, stdlib only: validate a character or set spec, derive its cache identity, run the pinned Blender
builder (blender_build.py), hash the outputs into asset_manifest.json, measure into metrics.json, verify outputs.
  python3 stage.py key    SPEC --quality Q
  python3 stage.py build  SPEC --out ROOT --quality Q --blender EXE [--install-s N] [--blender-dir DIR]
  python3 stage.py verify OUTDIR
  python3 stage.py composite CHECK.composite.json --assets ROOT --out DIR --blender EXE
Outputs go to ROOT/<asset id>/<quality>/. A build whose cache key and output hashes match the existing manifest is skipped.
Stage contract (inputs / outputs / cache identity): README.md beside this file."""
import json, os, re, shutil, struct, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent; CORE = HERE.parents[1]
sys.path.insert(0, str(CORE))
from uc.jsonschema_lite import check, load_schema   # noqa: E402
from uc.util import hash_obj, sha256_file, now_iso  # noqa: E402

IMPL = "uc.asset-blender/2"     # bump when blender_build.py changes pixels (tests/impl_versions.py guard)
PIN = json.loads((CORE / "engine_env" / "blender_pin.json").read_text())
QUALITY = ("smoke", "preview", "final")


class StageError(Exception):
    pass


def kind_of(spec):
    return "set" if spec.get("schema") == "uc.set/1" else "character"


def set_schema():
    """set.v1 shares character.v1's $defs (material recipe, layers, lofted profile, rig id): one contract, no copies."""
    s = load_schema("set.v1.schema.json")
    return {**s, "$defs": {**load_schema("character.v1.schema.json")["$defs"], **s["$defs"]}}


def _shape_problems(items, key, need):
    """box/ellipsoid-like shapes need size_m; lofted shapes need dimensions + profile."""
    return [f"{x['id']}: {x[key]} needs {k}" for x in items for k in need[x[key] == "lofted"] if k not in x]


def load_spec(path):
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    if kind_of(spec) == "set":
        errs = check(spec, set_schema())
        if errs:
            raise StageError(f"{path}: invalid set spec: " + "; ".join(errs))
        bad = _shape_problems(spec["props"], "shape", (["size_m"], ["dimensions", "profile"]))
        bad += [f"{p['id']}: unknown material {p['material']}" for p in spec["props"] if p["material"] not in spec["materials"]]
        bad += [f"{L['id']}: area light needs target_m and size_m" for L in spec.get("lights", []) if L["type"] == "area" and not {"target_m", "size_m"} <= set(L)]
        if bad:
            raise StageError(f"{path}: " + "; ".join(bad))
        return spec
    errs = check(spec, "character.v1.schema.json")
    if errs:
        raise StageError(f"{path}: invalid character spec: " + "; ".join(errs))
    names = {a["name"] for a in spec["anchors"]}
    bad = [p["id"] for p in spec["attached_parts"] if p["anchor"] not in names]
    if bad or "ground_contact" in names:
        raise StageError(f"{path}: attached parts with unknown anchors {bad} or reserved anchor name ground_contact")
    bad = _shape_problems(spec["attached_parts"], "primitive", (["size_m"], ["dimensions", "profile"]))
    if bad:
        raise StageError(f"{path}: " + "; ".join(bad))
    return spec


def job_for(spec, quality):
    """smoke: first angle + pose at spec resolution/samples; preview: same at 1/3 size, few samples; final: every angle x pose."""
    if quality not in QUALITY:
        raise StageError(f"quality {quality!r} not in {QUALITY}")
    b = spec["bake"]; res, smp, ssm = list(b["resolution"]), b["samples"], b.get("shadow_samples", max(1, b["samples"] // 3))
    if kind_of(spec) == "set":                  # one render (sharp + depth + DOF plate); smoke == final
        if quality == "preview":
            res = [max(16, (x // 3) // 2 * 2) for x in res]; smp = min(smp, 24)
        return {"kind": "set", "spec": spec, "resolution": res, "samples": smp, "denoise": b.get("denoise", True)}
    combos = [(a, p) for a in b["angles_deg"] for p in b["poses"]]
    if quality != "final":
        combos = combos[:1]
    if quality == "preview":
        res = [max(16, (x // 3) // 2 * 2) for x in res]; smp = min(smp, 24); ssm = min(ssm, 12)
    return {"kind": "character", "spec": spec, "renders": [{"angle": a, "pose": p} for a, p in combos], "resolution": res,
            "samples": smp, "shadow_samples": ssm, "denoise": b.get("denoise", True)}


def render_ids(spec, job):
    if job["kind"] == "set":
        return [spec["id"]]
    return [f"{spec['id']}_a{int(round(r['angle'])) % 360:03d}_{r['pose']['id']}" for r in job["renders"]]


def expected_outputs(spec, job):
    if job["kind"] == "set":
        return [spec["id"] + ".blend", "cameras.json"] + [f"{spec['id']}_{k}" for k in ("sharp.png", "dof.png", "depth.exr")]
    out = [spec["id"] + ".blend", "anchors.json"]
    for rid in render_ids(spec, job):
        out += [f"{rid}_body.png", f"{rid}_shadow.png", f"{rid}_depth.exr", f"{rid}_mask.png"]
    return out


def cache_key(spec, quality):
    """Stable asset identity: spec content (key order/whitespace-free) + quality + builder version + pinned Blender."""
    return hash_obj({"spec": spec, "quality": quality, "impl": IMPL,
                     "blender": [PIN["version"], PIN["assets"]["linux64"]["sha256"]]})


def cached(outdir, key):
    m = outdir / "asset_manifest.json"
    if not m.is_file():
        return False
    man = json.loads(m.read_text())
    return (man.get("cache_key") == key and man["blender"]["matches_pin"]
            and all((outdir / o["path"]).is_file() and sha256_file(outdir / o["path"]) == o["sha256"] for o in man["outputs"]))


def _dir_bytes(d):
    return sum(f.stat().st_size for f in Path(d).rglob("*") if f.is_file() and not f.is_symlink()) if d else None


def build(spec_path, root, quality, blender, install_s=None, blender_dir=None):
    spec = load_spec(spec_path); job = job_for(spec, quality); key = cache_key(spec, quality)
    outdir = Path(root) / spec["id"] / quality
    metrics = {"schema": "uc.asset_metrics/1", "asset_id": spec["id"], "quality": quality, "cache_key": key,
               "install_s": install_s, "cpus": os.cpu_count(), "failures": []}
    if cached(outdir, key):
        metrics.update(cached=True, blender_wall_s=0.0)
        (outdir / "metrics.json").write_text(json.dumps(metrics, indent=1))
        return 0, metrics
    if outdir.exists():                         # only ever clear a folder this stage made (or an empty one)
        if any(outdir.iterdir()) and not (outdir / "asset_manifest.json").exists() and not (outdir / "build_log.json").exists():
            raise StageError(f"{outdir}: not empty and not an asset-stage folder; refusing to clear it")
        shutil.rmtree(outdir)
    outdir.mkdir(parents=True)
    tmp = Path(tempfile.mkdtemp(prefix="uc_asset_"))
    jf = tmp / "job.json"; jf.write_text(json.dumps({**job, "out": str(outdir)}))
    cmd = [blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(HERE / "blender_build.py"), "--", str(jf)]
    tv = tmp / "time.txt"
    if Path("/usr/bin/time").exists():
        cmd = ["/usr/bin/time", "-v", "-o", str(tv)] + cmd
    t0 = time.time()
    with open(outdir / "blender.log", "w") as log:
        rc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
    metrics["blender_wall_s"] = round(time.time() - t0, 2)
    if tv.exists():
        m = re.search(r"Maximum resident set size \(kbytes\): (\d+)", tv.read_text())
        metrics["peak_rss_mb"] = round(int(m.group(1)) / 1024, 1) if m else None
    shutil.rmtree(tmp, ignore_errors=True)
    blog = json.loads((outdir / "build_log.json").read_text()) if (outdir / "build_log.json").exists() else {}
    names = expected_outputs(spec, job)
    missing = [n for n in names if not (outdir / n).is_file() or (outdir / n).stat().st_size == 0]
    if rc != 0:
        metrics["failures"].append(f"blender exit code {rc} (see blender.log)")
    if missing:
        metrics["failures"].append(f"missing outputs: {missing}")
    metrics.update(cached=False, build_s=blog.get("setup_s"), blender_total_s=blog.get("total_s"),
                   render_s=round(sum(r["body_s"] + r["shadow_s"] for r in blog.get("renders", [])), 2) if blog else None,
                   renders=blog.get("renders"), denoiser=blog.get("denoiser"), warnings=blog.get("warnings"),
                   resolution=job["resolution"], samples=job["samples"], shadow_samples=job.get("shadow_samples"),
                   disk_mb={"blender_install": round(_dir_bytes(blender_dir) / 2**20, 1) if blender_dir else None,
                            "outputs": round(_dir_bytes(outdir) / 2**20, 2)},
                   output_bytes={n: (outdir / n).stat().st_size for n in names if (outdir / n).is_file()})
    if not metrics["failures"]:
        ver = blog.get("blender_version", "")
        man = {"schema": "uc.asset_manifest/1", "asset_id": spec["id"], "kind": job["kind"], "cache_key": key, "impl": IMPL,
               "spec_file": Path(spec_path).name, "spec_sha256": hash_obj(spec), "quality": quality,
               "blender": {"version": ver, "pin_version": PIN["version"], "pin_sha256": PIN["assets"]["linux64"]["sha256"],
                           "matches_pin": ver.split(" ")[0] == PIN["version"], "denoiser": blog.get("denoiser")},
               "renders": render_ids(spec, job),
               "outputs": [{"path": n, "sha256": sha256_file(outdir / n), "bytes": (outdir / n).stat().st_size} for n in names],
               "created": now_iso()}
        errs = check(man, "asset_manifest.v1.schema.json")
        if errs:
            metrics["failures"].append(f"manifest invalid: {errs}")
        else:
            (outdir / "asset_manifest.json").write_text(json.dumps(man, indent=1))
    (outdir / "metrics.json").write_text(json.dumps(metrics, indent=1))
    return (1 if metrics["failures"] else 0), metrics


def png_info(p):
    b = Path(p).read_bytes()[:33]
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        raise StageError(f"{p}: not a PNG")
    w, h, depth, ctype = struct.unpack(">IIBB", b[16:26])
    return w, h, depth, ctype


def verify(outdir):
    """Blender-free check of a finished build: manifest schema + hashes, image sizes/channels, anchors."""
    outdir = Path(outdir); man = json.loads((outdir / "asset_manifest.json").read_text()); p = []
    p += [f"manifest: {e}" for e in check(man, "asset_manifest.v1.schema.json")]
    p += [f"{o['path']}: hash mismatch" for o in man["outputs"] if sha256_file(outdir / o["path"]) != o["sha256"]]
    if not man["blender"]["matches_pin"]:
        p.append(f"built with Blender {man['blender']['version']}, pin is {man['blender']['pin_version']}")
    if man["kind"] == "set":
        cams = json.loads((outdir / "cameras.json").read_text()); w, h = cams["image_size"]; sid = man["asset_id"]
        for k in ("sharp", "dof"):
            try:
                got = png_info(outdir / f"{sid}_{k}.png")
            except (StageError, OSError, struct.error) as e:
                p.append(str(e)); continue
            if got != (w, h, 8, 2):
                p.append(f"{sid}_{k}.png: (w, h, bit depth, colour type) {got}, expected {(w, h, 8, 2)}")
        if (outdir / f"{sid}_depth.exr").read_bytes()[:4] != b"v/1\x01":
            p.append(f"{sid}_depth.exr: not an OpenEXR file")
        for n, m in cams["marks"].items():
            if not (0 <= m["pixel"][0] <= w and 0 <= m["pixel"][1] <= h and m["px_per_m"] > 0):
                p.append(f"mark {n} at {m['pixel']} is outside the frame or behind the camera")
        for f in cams["framings"]:
            x, y, fw, fh = f["crop_px"]
            if x < 0 or y < 0 or x + fw > w or y + fh > h:
                p.append(f"framing {f['id']} crop {f['crop_px']} leaves the plate")
        return p
    anchors = json.loads((outdir / "anchors.json").read_text())
    for rec in anchors["renders"]:
        w, h = rec["image_size"]
        for kind, depth, ctype in (("body", 8, 6), ("shadow", 8, 6), ("mask", 16, 0)):
            try:
                got = png_info(outdir / f"{rec['render']}_{kind}.png")
            except (StageError, OSError, struct.error) as e:
                p.append(str(e)); continue
            if got != (w, h, depth, ctype):
                p.append(f"{rec['render']}_{kind}.png: (w, h, bit depth, colour type) {got}, expected {(w, h, depth, ctype)}")
        if (outdir / f"{rec['render']}_depth.exr").read_bytes()[:4] != b"v/1\x01":
            p.append(f"{rec['render']}_depth.exr: not an OpenEXR file")
        for n, a in rec["anchors"].items():
            x, y = a["pixel"]
            if a["facing_camera"] and not (0 <= x <= w and 0 <= y <= h):
                p.append(f"{rec['render']}: anchor {n} at {a['pixel']} is outside the frame")
        if "ground_contact" not in rec["anchors"]:
            p.append(f"{rec['render']}: no ground_contact anchor")
    return p


def placements(comp, root):
    """Host-side placement for composite.py: each body is scaled so its pixels-per-metre at its ground contact equals the
    set's at the mark, and moved so the contact lands on the mark. Refuses any input whose build does not verify."""
    q = comp["quality"]; sdir = Path(root) / comp["set"] / q
    for d in [sdir] + [Path(root) / c["asset"] / q for c in comp["characters"]]:
        if not (d / "asset_manifest.json").is_file():
            raise StageError(f"{d}: no asset manifest (build it first)")
        bad = verify(d)
        if bad:
            raise StageError(f"{d}: does not verify: {bad}")
    cams = json.loads((sdir / "cameras.json").read_text()); layers = []
    for c in comp["characters"]:
        d = Path(root) / c["asset"] / q
        rec = next((r for r in json.loads((d / "anchors.json").read_text())["renders"] if r["render"] == c["render"]), None)
        if rec is None or c["mark"] not in cams["marks"] or not rec.get("px_per_m_at_contact"):
            raise StageError(f"{c}: unknown render or mark, or a build without px_per_m_at_contact")
        m = cams["marks"][c["mark"]]; s = m["px_per_m"] / rec["px_per_m_at_contact"]; g = rec["anchors"]["ground_contact"]["pixel"]
        layers.append({"asset": c["asset"], "render": c["render"], "mark": c["mark"], "scale": round(s, 5),
                       "offset_px": [round(m["pixel"][0] - g[0] * s, 2), round(m["pixel"][1] - g[1] * s, 2)],
                       "body": str(d / f"{c['render']}_body.png"), "shadow": str(d / f"{c['render']}_shadow.png")})
    return {"plate": str(sdir / f"{comp['set']}_{comp['plate']}.png"), "shadow_strength": comp.get("shadow_strength", 0.85), "layers": layers}


def composite(comp_path, root, out, blender):
    comp = json.loads(Path(comp_path).read_text(encoding="utf-8"))
    errs = check(comp, "composite_check.v1.schema.json")
    if errs:
        raise StageError(f"{comp_path}: invalid composite check: " + "; ".join(errs))
    job = placements(comp, root); Path(out).mkdir(parents=True, exist_ok=True)
    png = Path(out) / f"{comp['id']}.png"; job["out"] = str(png)
    tmp = Path(tempfile.mkdtemp(prefix="uc_comp_")); jf = tmp / "job.json"; jf.write_text(json.dumps(job))
    t0 = time.time()
    rc = subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(HERE / "composite.py"), "--", str(jf)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
    shutil.rmtree(tmp, ignore_errors=True)
    if rc != 0 or not png.is_file():
        raise StageError(f"composite failed (blender exit {rc})")
    inputs = sorted({job["plate"]} | {L[k] for L in job["layers"] for k in ("body", "shadow")})
    rec = {"schema": "uc.composite_record/1", "id": comp["id"], "spec_sha256": hash_obj(comp), "wall_s": round(time.time() - t0, 2),
           "layers": [{k: v for k, v in L.items() if k not in ("body", "shadow")} for L in job["layers"]],
           "inputs": {Path(p).name: sha256_file(p) for p in inputs}, "output": {"path": png.name, "sha256": sha256_file(png)}}
    (Path(out) / f"{comp['id']}.json").write_text(json.dumps(rec, indent=1))
    return rec


def main(argv):
    a = argv[1:]
    opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
    if a[:1] == ["key"]:
        spec = load_spec(a[1]); print(cache_key(spec, opt("--quality", "smoke"))); return 0
    if a[:1] == ["build"]:
        ins = opt("--install-s")
        rc, m = build(a[1], opt("--out"), opt("--quality", "smoke"), opt("--blender"), float(ins) if ins else None, opt("--blender-dir"))
        print(json.dumps(m, indent=1)); return rc
    if a[:1] == ["composite"]:
        print(json.dumps(composite(a[1], opt("--assets"), opt("--out"), opt("--blender")), indent=1)); return 0
    if a[:1] == ["verify"]:
        p = verify(a[1]); print(json.dumps({"ok": not p, "problems": p}, indent=1)); return 1 if p else 0
    print(__doc__); return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except StageError as e:
        print(f"asset stage: {e}", file=sys.stderr); sys.exit(2)
