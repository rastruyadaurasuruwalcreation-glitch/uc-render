# M1 asset stage tests (15 Dec 2026). Exec'd by run_tests.py (shares its helpers). No Blender needed: a stand-in
# executable writes the files the real builder writes. The real Blender build is checked by `stage.py verify` in
# .github/workflows/uc_asset_build.yml (the Blender-dependent test; runs only there).
sys.path.insert(0, str(UC / "stages" / "asset_blender"))
import stage as AS   # noqa: E402
from uc.jsonschema_lite import check as _check   # noqa: E402
from uc.util import hash_obj as _hash_obj   # noqa: E402

_SPECS = UC / "specs" / "examples"


def _spec(name="tongue"):
    return json.loads((_SPECS / f"{name}.character.json").read_text())


def _spec_set(name="courtroom"):
    return json.loads((_SPECS / f"{name}.set.json").read_text())


_FAKE = r'''#!PYTHON
import json, struct, sys, zlib
a = sys.argv; job = json.load(open(a[a.index("--") + 1])); s = job["spec"]; out = job["out"]; w, h = job["resolution"]
cfg = json.load(open(sys.argv[0] + ".json")); open(cfg["counter"], "a").write("x")
def png(path, depth, ctype):
    ihdr = struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0)
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", ihdr) + ch(b"IEND", b""))
open(f"{out}/{s['id']}.blend", "wb").write(b"BLENDER-fake")
if job.get("kind") == "set":
    png(f"{out}/{s['id']}_sharp.png", 8, 2); png(f"{out}/{s['id']}_dof.png", 8, 2); open(f"{out}/{s['id']}_depth.exr", "wb").write(b"v/1\x01fake")
    mk = {m["name"]: {"world_m": m["location_m"], "pixel": [w * cfg.get("mark_x", 0.5), h * 0.8], "distance_m": 8.0, "px_per_m": 100.0} for m in s["marks"]}
    json.dump({"schema": "uc.set_cameras/1", "image_size": [w, h], "marks": mk, "framings": [{"id": "wide", "crop_px": [0, 0, w, h]}]}, open(f"{out}/cameras.json", "w"))
    json.dump({"blender_version": cfg["version"], "setup_s": 0.1, "total_s": 0.2, "denoiser": "OPENIMAGEDENOISE", "warnings": [],
               "renders": [{"id": s["id"], "body_s": 0.1, "shadow_s": 0.0}]}, open(f"{out}/build_log.json", "w"))
    sys.exit(0)
recs = []
for r in job["renders"]:
    rid = f"{s['id']}_a{int(round(r['angle'])) % 360:03d}_{r['pose']['id']}"
    png(f"{out}/{rid}_body.png", 8, 6); png(f"{out}/{rid}_shadow.png", 8, 6)
    if not cfg.get("skip_mask"): png(f"{out}/{rid}_mask.png", 16, 0)
    open(f"{out}/{rid}_depth.exr", "wb").write(b"v/1\x01fake")
    an = {x["name"]: {"world_m": [0, 0, 0], "normal": [0, -1, 0], "pixel": [w / 2, h / 2], "facing_camera": True} for x in s["anchors"]}
    an["ground_contact"] = {"world_m": [0, 0, 0], "normal": [0, 0, -1], "pixel": [w / 2, h - 1], "facing_camera": True}
    recs.append({"render": rid, "image_size": [w, h], "anchors": an, "px_per_m_at_contact": 400.0})
json.dump({"schema": "uc.anchors/1", "renders": recs}, open(f"{out}/anchors.json", "w"))
json.dump({"blender_version": cfg["version"], "setup_s": 0.1, "total_s": 0.2, "denoiser": "OPENIMAGEDENOISE",
           "warnings": [], "renders": [{"id": x["render"], "body_s": 0.05, "shadow_s": 0.05} for x in recs]}, open(f"{out}/build_log.json", "w"))
'''


def _fake_blender(tmp, **cfg):
    exe = tmp / "fake_blender"; exe.write_text(_FAKE.replace("PYTHON", sys.executable)); exe.chmod(0o755)
    cfg = {"counter": str(tmp / "calls"), "version": AS.PIN["version"], **cfg}
    (tmp / "fake_blender.json").write_text(json.dumps(cfg)); (tmp / "calls").write_text("")
    return exe, lambda: len((tmp / "calls").read_text())


@test("U01_character_spec_schema")
def u01(tmp):
    out = {}
    for n in ("tongue", "tongue_stubby", "pepper", "pepper_green_long"):
        AS.load_spec(_SPECS / f"{n}.character.json"); out[n] = "valid"
    p = tmp / "y.character.json"; s = _spec("pepper"); del s["attached_parts"][0]["profile"]; p.write_text(json.dumps(s))
    try:
        AS.load_spec(p); raise AssertionError("lofted part without profile accepted")
    except AS.StageError as e:
        assert "calyx: lofted needs profile" in str(e), e
    out["lofted_part_without_profile"] = "refused"
    bad = _spec(); del bad["material"]; bad["surface_layers"].append({"type": "spikes"}); bad["bake"]["resolution"] = [1920]
    bad["bake"]["lighting_rig"] = "studio9"
    errs = _check(bad, "character.v1.schema.json")
    for needle in ("'material' is required", "surface_layers[6]: matches 0 of oneOf", "resolution: fewer than 2 items", "lighting_rig: 'studio9' not in"):
        assert any(needle in e for e in errs), (needle, errs)
    out["invalid_named"] = len(errs)
    p = tmp / "x.character.json"; s = _spec("tongue_stubby"); s["attached_parts"][0]["anchor"] = "tail"; p.write_text(json.dumps(s))
    try:
        AS.load_spec(p); raise AssertionError("unknown anchor accepted")
    except AS.StageError as e:
        assert "unknown anchors ['foot_l']" in str(e), e
    cr = AS.load_spec(_SPECS / "courtroom.set.json"); assert AS.kind_of(cr) == "set"; out["courtroom"] = "valid"
    st = _spec_set(); del st["bake"]; st["materials"]["enamel"]["material"]["coat"]["weight"] = 2
    errs = _check(st, AS.set_schema())
    assert "$: 'bake' is required" in errs and any("materials.enamel.material.coat.weight: 2 > maximum 1" in e for e in errs), errs
    for mutate, needle in ((lambda x: x["props"][0].update(material="chrome"), "unknown material chrome"),
                           (lambda x: x["props"][0].pop("size_m"), "box needs size_m"),
                           (lambda x: [p.pop("profile") for p in x["props"] if p["shape"] == "lofted"][:1], "lofted needs profile")):
        st = _spec_set(); mutate(st); p = tmp / "z.set.json"; p.write_text(json.dumps(st))
        try:
            AS.load_spec(p); raise AssertionError(f"accepted: {needle}")
        except AS.StageError as e:
            assert needle in str(e), (needle, e)
    out["set_invalid"] = "missing bake, out-of-range material, unknown material, box without size, lofted without profile: refused"
    out["unknown_anchor"] = "refused"
    return out


@test("U02_asset_cache_identity")
def u02(tmp):
    s = _spec(); k = AS.cache_key(s, "smoke")
    shuffled = json.loads(json.dumps(dict(reversed(list(s.items())))))
    assert AS.cache_key(shuffled, "smoke") == k, "key depends on key order"
    s2 = _spec(); s2["bake"]["seed"] += 1
    assert AS.cache_key(s2, "smoke") != k and AS.cache_key(s, "preview") != k and AS.cache_key(_spec("tongue_stubby"), "smoke") != k
    impl, pin = AS.IMPL, AS.PIN
    try:
        AS.IMPL = impl + "-next"; assert AS.cache_key(s, "smoke") != k, "builder version not in key"
        AS.IMPL = impl; AS.PIN = json.loads(json.dumps(pin)); AS.PIN["assets"]["linux64"]["sha256"] = "0" * 64
        assert AS.cache_key(s, "smoke") != k, "Blender pin not in key"
    finally:
        AS.IMPL, AS.PIN = impl, pin
    assert AS.cache_key(_spec(), "smoke") == k
    j = AS.job_for(s, "smoke"); jp = AS.job_for(s, "preview"); jf = AS.job_for(s, "final")
    assert len(j["renders"]) == 1 and j["resolution"] == [1920, 1080] and jp["resolution"] == [640, 360]
    assert len(jf["renders"]) == len(s["bake"]["angles_deg"]) * len(s["bake"]["poses"])
    return {"key": k[:16], "stable": "key order", "changes_with": ["spec value", "quality", "variant", "impl", "blender pin"]}


@test("U03_asset_manifest_and_rebuild_skip")
def u03(tmp):
    exe, calls = _fake_blender(tmp); spec_p = _SPECS / "tongue.character.json"; root = tmp / "out"
    rc, m = AS.build(spec_p, root, "smoke", str(exe), install_s=1.5)
    assert rc == 0 and not m["failures"] and calls() == 1, m
    d = root / "tongue" / "smoke"; man = json.loads((d / "asset_manifest.json").read_text())
    assert _check(man, "asset_manifest.v1.schema.json") == []
    assert man["spec_sha256"] == _hash_obj(_spec()) and man["cache_key"] == AS.cache_key(_spec(), "smoke") and man["spec_file"] == "tongue.character.json"
    assert man["blender"]["version"] == AS.PIN["version"] and man["blender"]["matches_pin"] and man["impl"] == AS.IMPL
    names = [o["path"] for o in man["outputs"]]
    assert names == AS.expected_outputs(_spec(), AS.job_for(_spec(), "smoke")) and len(names) == 6, names
    assert AS.verify(d) == [], AS.verify(d)
    met = json.loads((d / "metrics.json").read_text())
    assert met["install_s"] == 1.5 and met["cached"] is False and "output_bytes" in met and met["render_s"] == 0.1
    rc, m = AS.build(spec_p, root, "smoke", str(exe))
    assert rc == 0 and m["cached"] and calls() == 1, "unchanged spec was rebuilt"
    (d / names[2]).write_bytes(b"tampered")
    assert any("hash mismatch" in x for x in AS.verify(d))
    rc, m = AS.build(spec_p, root, "smoke", str(exe))
    assert rc == 0 and not m["cached"] and calls() == 2, "changed output was not rebuilt"
    (tmp / "b").mkdir(); exe2, _ = _fake_blender(tmp / "b", skip_mask=True)
    rc, m = AS.build(spec_p, tmp / "out2", "smoke", str(exe2))
    assert rc == 1 and any("missing outputs" in f and "_mask.png" in f for f in m["failures"]), m
    assert not (tmp / "out2" / "tongue" / "smoke" / "asset_manifest.json").exists(), "manifest written for a failed build"
    (tmp / "c").mkdir(); exe3, _ = _fake_blender(tmp / "c", version="4.3.2")
    rc, m = AS.build(spec_p, tmp / "out3", "smoke", str(exe3))
    d3 = tmp / "out3" / "tongue" / "smoke"
    assert rc == 0 and json.loads((d3 / "asset_manifest.json").read_text())["blender"]["matches_pin"] is False
    assert any("pin is" in x for x in AS.verify(d3)) and not AS.cached(d3, AS.cache_key(_spec(), "smoke"))
    foreign = tmp / "out4" / "tongue" / "smoke"; foreign.mkdir(parents=True); (foreign / "keep.txt").write_text("x")
    try:
        AS.build(spec_p, tmp / "out4", "smoke", str(exe)); raise AssertionError("cleared a foreign folder")
    except AS.StageError as e:
        assert "refusing to clear" in str(e)
    assert (foreign / "keep.txt").exists()
    return {"outputs": names, "cached_second_run": True, "tampered_output": "rebuilt", "missing_mask": "failed, no manifest",
            "unpinned_blender": "matches_pin false, never a cache hit", "foreign_folder": "refused, untouched"}


@test("U04_set_build_manifest_and_skip")
def u04(tmp):
    exe, calls = _fake_blender(tmp); sp = _SPECS / "courtroom.set.json"; root = tmp / "out"
    j = AS.job_for(_spec_set(), "preview"); assert j["kind"] == "set" and j["resolution"] == [1280, 720] and "renders" not in j
    rc, m = AS.build(sp, root, "final", str(exe))
    assert rc == 0 and not m["failures"] and calls() == 1, m
    d = root / "courtroom" / "final"; man = json.loads((d / "asset_manifest.json").read_text())
    assert man["kind"] == "set" and [o["path"] for o in man["outputs"]] == ["courtroom.blend", "cameras.json", "courtroom_sharp.png", "courtroom_dof.png", "courtroom_depth.exr"]
    assert AS.verify(d) == [], AS.verify(d)
    rc, m = AS.build(sp, root, "final", str(exe)); assert m["cached"] and calls() == 1, "unchanged set was rebuilt"
    (tmp / "b").mkdir(); exe2, _ = _fake_blender(tmp / "b", mark_x=1.5)
    AS.build(sp, tmp / "out2", "final", str(exe2))
    assert any("mark left" in x and "outside the frame" in x for x in AS.verify(tmp / "out2" / "courtroom" / "final"))
    return {"outputs": len(man["outputs"]), "cached_second_run": True, "mark_outside_frame": "verify fails"}


@test("U05_composite_placement")
def u05(tmp):
    exe, _ = _fake_blender(tmp); root = tmp / "out"
    for n in ("courtroom.set.json", "tongue.character.json", "pepper.character.json"):
        assert AS.build(_SPECS / n, root, "final", str(exe))[0] == 0
    comp = json.loads((_SPECS / "courtroom_check.composite.json").read_text())
    assert _check(comp, "composite_check.v1.schema.json") == []
    job = AS.placements(comp, root)
    assert job["plate"].endswith("courtroom/final/courtroom_dof.png") and len(job["layers"]) == 2
    L = job["layers"][0]   # fake: mark at (1920, 1728) px of the 3840x2160 plate, 100 px/m; body 400 px/m, contact at (960, 1079)
    assert L["scale"] == 0.25 and L["offset_px"] == [1680.0, 1458.25], L
    bad = dict(comp, characters=[dict(comp["characters"][0], mark="balcony")])
    try:
        AS.placements(bad, root); raise AssertionError("unknown mark accepted")
    except AS.StageError as e:
        assert "unknown render or mark" in str(e)
    (root / "pepper" / "final" / "pepper.blend").write_bytes(b"tampered")
    try:
        AS.placements(comp, root); raise AssertionError("unverified input accepted")
    except AS.StageError as e:
        assert "does not verify" in str(e) and "hash mismatch" in str(e)
    assert _check(dict(comp, plate="raw"), "composite_check.v1.schema.json")
    return {"scale": L["scale"], "offset_px": L["offset_px"], "unknown_mark": "refused", "tampered_input": "refused", "bad_plate": "schema refuses"}
