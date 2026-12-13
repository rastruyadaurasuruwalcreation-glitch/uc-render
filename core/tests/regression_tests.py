# Step 1 regression tests (13 Dec 2026). Exec'd by run_tests.py (shares its helpers). Each test was written to FAIL on
# the pre-fix core (commit before the fix) and PASS after it; the CI runs of both commits are the proof (STATUS.md).


def _reg_cfg(tmp, records, caps=None):
    """Config with one extra machine-local capability registry."""
    reg = tmp / "local_registry.json"
    reg.write_text(json.dumps({"schema": "uc.capreg/1", "capabilities": caps or {}, "evidence": records}))
    return env_for(tmp, {"capability_registries": [str(reg)]})


def _orbit_project(tmp, name, mutate=None, scene_dir="scenes", scene_text=None):
    """fixture_a with its own copy of the orbit scene in <project>/<scene_dir>/scene.html."""
    mp = make_project(tmp, "a", name); d = mp.parent
    sd = d / scene_dir if scene_dir else d; sd.mkdir(exist_ok=True)
    (sd / "scene.html").write_text(scene_text or (UC / "fixtures" / "orbit" / "scene.html").read_text())
    m = json.loads(mp.read_text())
    m["engines"]["orbit3d"]["scene"] = (scene_dir + "/" if scene_dir else "") + "scene.html"
    if mutate:
        mutate(m)
    mp.write_text(json.dumps(m, indent=1))
    return mp


def _ver():
    from uc import adapters as A
    return A.REGISTRY["threejs"].version


@test("R01_capability_limits_enforced")
def r01(tmp):
    rec = {"capability": "motion_blur_velocity_rigid", "adapter": "threejs", "adapter_version": _ver(), "test_id": "R01",
           "scene_or_recipe": "fixture:orbit", "evidence_level": "measured",
           "limits": {"max_motion_w_per_frame": 0.12, "excludes_features": ["fast_rotation"]}}
    cfg = _reg_cfg(tmp, [rec], {"motion_blur_velocity_rigid": {"kind": "engine", "description": "R01 test capability"}})
    def shot(**kw):
        def f(m):
            m["engines"]["orbit3d"]["recipe"] = "fixture:orbit"
            m["shots"][0].update(requires=["motion_blur_velocity_rigid"], **kw)
        return f
    c = Config(cfg)
    m = Manifest(_orbit_project(tmp, "fast", shot(motion_w_per_frame=0.3, features=["fast_rotation"])), c)
    try:
        P.select_engine(m, m.shots[0], P.tier_settings(m, "final"), c); raise AssertionError("fast rotating shot accepted")
    except ManifestError as e:
        assert "not within demonstrated 0.12" in str(e) and "outside the demonstrated scope" in str(e), e
    m = Manifest(_orbit_project(tmp, "undeclared", shot()), c)
    try:
        P.select_engine(m, m.shots[0], P.tier_settings(m, "final"), c); raise AssertionError("undeclared motion accepted")
    except ManifestError as e:
        assert "undeclared = refused" in str(e), e
    m = Manifest(_orbit_project(tmp, "slow", shot(motion_w_per_frame=0.05, features=["linear_rigid"])), c)
    n, _, _ = P.select_engine(m, m.shots[0], P.tier_settings(m, "final"), c)
    assert n == "orbit3d"
    return {"refused": "fast rotation 0.3 W/frame; undeclared motion", "accepted": "0.05 W/frame linear rigid"}


@test("R02_auto_engine_picks_lowest_measured_cost")
def r02(tmp):
    recs = [{"capability": "webgl3d", "adapter": "threejs", "adapter_version": _ver(), "test_id": "R02", "scene_or_recipe": r,
             "evidence_level": "measured", "s_per_frame": s} for r, s in (("r02:slow", 40.0), ("r02:fast", 5.0))]
    cfg = _reg_cfg(tmp, recs)
    def mut(m):
        base = m["engines"]["orbit3d"]
        m["engines"] = {"slow": {**base, "recipe": "r02:slow"}, "fast": {**base, "recipe": "r02:fast"}}
        for s in m["shots"]:
            s["engine"] = "auto"
    c = Config(cfg); m = Manifest(_orbit_project(tmp, "cost", mut), c)
    n, _, _ = P.select_engine(m, m.shots[0], P.tier_settings(m, "final"), c)
    assert n == "fast", f"auto picked {n} (first eligible) instead of the measured-cheaper profile"
    return {"auto": "fast (5.0 s/frame) over slow (40.0 s/frame, first in manifest order)"}


@test("R03_fingerprint_covers_scene_folder")
def r03(tmp):
    cfg = env_for(tmp); c = Config(cfg)
    mp = _orbit_project(tmp, "fp"); helper = mp.parent / "scenes" / "helper.js"
    helper.write_text("export const k = 1;\n")
    ids0 = [t["task_id"] for t in P.build(Manifest(mp, c), c, "final")["render"]]
    helper.write_text("export const k = 2;\n")       # an imported module changed; scene.html did not
    ids1 = [t["task_id"] for t in P.build(Manifest(mp, c), c, "final")["render"]]
    assert set(ids0[:-1]).isdisjoint(ids1[:-1]) and ids0[-1] == ids1[-1], "render task ids unchanged after a scene dependency changed (stale cache reuse)"
    mp2 = _orbit_project(tmp, "flat", scene_dir="")
    try:
        P.build(Manifest(mp2, c), c, "final"); raise AssertionError("scene in the project folder accepted")
    except Exception as e:
        assert "must live in its own folder" in str(e), e
    return {"rekeyed_tasks": len(ids1), "scene_in_project_folder": "refused"}


@test("R04_paths_contained")
def r04(tmp):
    cfg = env_for(tmp); c = Config(cfg); m = Manifest(make_project(tmp, "a", "paths"), c)
    for bad in ("../../outside/scene.html", "/etc/hostname", "root:uc/../../etc/hostname"):
        try:
            m.resolve(bad); raise AssertionError(f"path accepted: {bad}")
        except ManifestError as e:
            assert "absolute" in str(e) or "leaves" in str(e), e
    # renderer file server: segment containment (no /sc vs /sc2 prefix leak) and a relative node_modules path works
    sc = tmp / "sc"; sc.mkdir(); (sc / "scene.html").write_text("<html></html>")
    (tmp / "sc2").mkdir(); (tmp / "sc2" / "secret.js").write_text("secret")
    nm = c.node_modules
    p = subprocess.Popen([c.node, str(UC / "uc" / "adapters" / "threejs_render.mjs"), str(sc / "scene.html"), nm.name, "64", "64"],
                         cwd=str(nm.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=c.env())
    try:
        ready = json.loads(p.stdout.readline())
        import urllib.request, urllib.error
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # never via an HTTP proxy
        def status(u):
            try:
                return direct.open(f"http://127.0.0.1:{ready['port']}{u}", timeout=10).status
            except urllib.error.HTTPError as e:
                return e.code
        leak, mods = status("/%2e%2e/sc2/secret.js"), status("/node_modules/three/package.json")
    finally:
        p.stdin.close(); p.wait(timeout=60)
    assert leak == 404, f"sibling folder served: HTTP {leak}"
    assert mods == 200, f"relative node_modules not served: HTTP {mods}"
    return {"manifest_paths": "absolute, ../ and root escape refused", "server": "sibling 404, node_modules 200"}


@test("R05_dependency_lock_matches_pins")
def r05(tmp):
    import uc as _uc
    lock = json.loads((UC / "tools.lock.json").read_text())
    pkg = json.loads((UC / "engine_env" / "package.json").read_text())["dependencies"]
    plock = {k.split("node_modules/")[-1]: v["version"] for k, v in
             json.loads((UC / "engine_env" / "package-lock.json").read_text())["packages"].items() if k}
    pin = json.loads((UC / "engine_env" / "ffmpeg_pin.json").read_text())
    req = UC / "engine_env" / "requirements-analyzer.txt"
    pyreq = dict(l.strip().split("==") for l in req.read_text().splitlines() if "==" in l) if req.exists() else None
    problems = []
    if lock["node"]["packages"] != pkg or pkg != plock:
        problems.append(f"node: lock {lock['node']['packages']} package.json {pkg} package-lock {plock}")
    if lock["ffmpeg"]["version"] != pin["version"]:
        problems.append(f"ffmpeg: lock {lock['ffmpeg']['version']} pin {pin['version']}")
    if lock.get("uc_version") != _uc.__version__:
        problems.append(f"uc_version: lock {lock.get('uc_version')} code {_uc.__version__}")
    if pyreq is None or lock["python"].get("analyzer_packages") != pyreq:
        problems.append(f"python analyzer: lock {lock['python'].get('analyzer_packages')} requirements {pyreq}")
    assert not problems, problems
    return {"node": pkg, "ffmpeg": pin["version"], "uc": _uc.__version__, "analyzer": pyreq}


@test("R06_proxy_render_size_exact")
def r06(tmp):
    from uc import adapters as A
    cfg = env_for(tmp); c = Config(cfg)
    def one_frame(mp, tier_name):
        m = Manifest(mp, c); pl = P.build(m, c, tier_name); t = dict(pl["render"][0]); t["frames"] = t["frames"][:1]
        ad = A.get("threejs", c); dd, fd = tmp / f"d_{m.project_id}", tmp / f"f_{m.project_id}"
        ad.prepare(t, dd, m); s = ad.open_session(t["_profile"], m, P.tier_settings(m, tier_name))
        try:
            s.render(t, dd, fd)
        finally:
            s.close()
        import struct
        return struct.unpack(">II", sorted(fd.glob("f_*.png"))[0].read_bytes()[16:24])
    orbit = (UC / "fixtures" / "orbit" / "scene.html").read_text()
    viewport = orbit.replace("const W = 640, H = 360;", "const W = innerWidth, H = innerHeight;")
    def norq(m):          # these scene copies are not the evidence-pinned fixture: require nothing, test sizes only
        for s in m["shots"]:
            if s["engine"] == "orbit3d":
                s["requires"] = []
    mp = _orbit_project(tmp, "native-proxy", lambda m: (norq(m), m["engines"]["orbit3d"].update(proxy_native=True)), scene_text=viewport)
    size = one_frame(mp, "proxy")
    assert size == (320, 180), f"proxy rendered {size}, expected 320x180 natively (no full-size render + downscale)"
    small = orbit.replace("const W = 640, H = 360;", "const W = 320, H = 180;")     # scene ignores its declared native size
    mp2 = _orbit_project(tmp, "wrong-size", norq, scene_text=small)
    try:
        one_frame(mp2, "final"); raise AssertionError("frames of the wrong size accepted")
    except Exception as e:
        assert "expected 640x360" in str(e), e
    return {"native_proxy": "320x180", "wrong_size": "refused"}
