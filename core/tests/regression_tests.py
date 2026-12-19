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


def _norq(m):
    """Scene copies are not the evidence-pinned fixture: require nothing (tests check sizes/requests only)."""
    for s in m["shots"]:
        if s["engine"] == "orbit3d":
            s["requires"] = []


def _render_one(tmp, c, mp, tier_name):
    """Render the first frame of the first render task through the adapter session; returns the PNG size."""
    from uc import adapters as A
    import struct
    m = Manifest(mp, c); pl = P.build(m, c, tier_name); t = dict(pl["render"][0]); t["frames"] = t["frames"][:1]
    ad = A.get("threejs", c); dd, fd = tmp / f"d_{m.project_id}", tmp / f"f_{m.project_id}"
    ad.prepare(t, dd, m); s = ad.open_session(t["_profile"], m, P.tier_settings(m, tier_name))
    try:
        s.render(t, dd, fd)
    finally:
        s.close()
    return struct.unpack(">II", sorted(fd.glob("f_*.png"))[0].read_bytes()[16:24])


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
    # an external (unfingerprinted) dependency is refused at render time
    orbit = (UC / "fixtures" / "orbit" / "scene.html").read_text()
    ext = orbit.replace("const W = 640, H = 360;", "try { await fetch('http://example.invalid/dep.js'); } catch (e) {}\nconst W = 640, H = 360;")
    mp3 = _orbit_project(tmp, "external", _norq, scene_text=ext)
    try:
        _render_one(tmp, c, mp3, "final"); raise AssertionError("external request allowed")
    except Exception as e:
        assert "blocked external request: http://example.invalid/dep.js" in str(e), e
    return {"rekeyed_tasks": len(ids1), "scene_in_project_folder": "refused", "external_request": "blocked, task failed"}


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
    (sc / "link.js").symlink_to(tmp / "sc2" / "secret.js"); (sc / "linkdir").symlink_to(tmp / "sc2")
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
        links = (status("/link.js"), status("/linkdir/secret.js"))
    finally:
        p.stdin.close(); p.wait(timeout=60)
    assert leak == 404, f"sibling folder served: HTTP {leak}"
    assert mods == 200, f"relative node_modules not served: HTTP {mods}"
    assert links == (404, 404), f"symlink escaped the scene folder: HTTP {links}"
    return {"manifest_paths": "absolute, ../ and root escape refused", "server": "sibling 404, symlinked file/dir 404, node_modules 200"}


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
    bpin = json.loads((UC / "engine_env" / "blender_pin.json").read_text())
    if lock["blender"]["version"] != bpin["version"]:
        problems.append(f"blender: lock {lock['blender']['version']} pin {bpin['version']}")
    hfp = UC / "engine_env" / "hyperframes"          # HyperFrames adapter env (own prefix; ci.yml installs it)
    hf_pkg = json.loads((hfp / "package.json").read_text())["dependencies"]
    hf_lock = json.loads((hfp / "package-lock.json").read_text())["packages"]
    hf_locked = {k: hf_lock.get(f"node_modules/{k}", {}).get("version") for k in hf_pkg}
    if lock.get("hyperframes", {}).get("packages") != hf_pkg or hf_pkg != hf_locked:
        problems.append(f"hyperframes: lock {lock.get('hyperframes')} package.json {hf_pkg} package-lock {hf_locked}")
    if lock.get("uc_version") != _uc.__version__:
        problems.append(f"uc_version: lock {lock.get('uc_version')} code {_uc.__version__}")
    if pyreq is None or lock["python"].get("analyzer_packages") != pyreq:
        problems.append(f"python analyzer: lock {lock['python'].get('analyzer_packages')} requirements {pyreq}")
    assert not problems, problems
    return {"node": pkg, "hyperframes": hf_pkg, "ffmpeg": pin["version"], "blender": bpin["version"], "uc": _uc.__version__, "analyzer": pyreq}


@test("R06_proxy_render_size_exact")
def r06(tmp):
    cfg = env_for(tmp); c = Config(cfg)
    one_frame = lambda mp, tier_name: _render_one(tmp, c, mp, tier_name)
    orbit = (UC / "fixtures" / "orbit" / "scene.html").read_text()
    viewport = orbit.replace("const W = 640, H = 360;", "const W = innerWidth, H = innerHeight;")
    norq = _norq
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


@test("R07_render_upload_owns_only_project_paths")
def r07(tmp):
    # a production upload can add/update only project paths: never core code, never a workflow
    cfg = env_for(tmp)
    mp = _orbit_project(tmp, "upload", lambda m: m["engines"]["orbit3d"].update(scene="scenes/scene.html"))
    plan = tmp / "xp.json"; plan.write_text(json.dumps({"plan_id": "xp_test", "tier": "proxy", "render_task_ids": ["r_" + "0" * 24]}))
    out = tmp / "gh"
    r = subprocess.run([sys.executable, str(UC / "tools" / "gh_render_run.py"), "prepare", "--project", str(mp), "--plan", str(plan),
                        "--out", str(out)], capture_output=True, text=True, cwd=str(UC))
    assert r.returncode == 0, r.stderr[-800:]
    files = sorted(x.relative_to(out / "repo").as_posix() for x in (out / "repo").rglob("*") if x.is_file())
    sys.path.insert(0, str(UC / "tools")); import gh_render_run as G
    bad = [f for f in files if not any(f == o or f.startswith(o) for o in G.OWN)]
    assert not bad and not any(o.startswith(".github") for o in G.OWN), (bad, G.OWN)
    # a symbolic link (file or folder) to a private file never enters the upload set
    secret = tmp / "private_secret.txt"; secret.write_text("PRIVATE-REFERENCE-NOTES")
    (tmp / "private_dir").mkdir(); (tmp / "private_dir" / "notes.txt").write_text("PRIVATE")
    for kind, target in (("file", secret), ("dir", tmp / "private_dir")):
        mpl = _orbit_project(tmp, f"link{kind}", lambda m: None)
        (mpl.parent / "scenes" / f"leak_{kind}").symlink_to(target)
        outl = tmp / f"gh_{kind}"
        rl = subprocess.run([sys.executable, str(UC / "tools" / "gh_render_run.py"), "prepare", "--project", str(mpl), "--plan", str(plan),
                             "--out", str(outl)], capture_output=True, text=True, cwd=str(UC))
        assert rl.returncode != 0 and "symbolic link" in rl.stderr, (kind, rl.returncode, rl.stderr[-400:])
        leaked = [x for x in outl.rglob("*") if x.is_file() and b"PRIVATE" in x.read_bytes()] if outl.exists() else []
        assert not leaked, leaked
    # a symlinked data file (timeline) is refused too
    mpd = _orbit_project(tmp, "linkdata", lambda m: None)
    tl = next(v for s in json.loads(mpd.read_text())["shots"] for k, v in s.get("data", {}).items() if k == "timeline")
    (mpd.parent / tl).unlink(); (mpd.parent / tl).symlink_to(secret)
    rd = subprocess.run([sys.executable, str(UC / "tools" / "gh_render_run.py"), "prepare", "--project", str(mpd), "--plan", str(plan),
                         "--out", str(tmp / "gh_data")], capture_output=True, text=True, cwd=str(UC))
    assert rd.returncode != 0 and "symbolic link" in rd.stderr, rd.stderr[-400:]
    # repository asset rule: a declared original asset of a project passes; undeclared media and references fail
    import check_repo as CR
    rp = tmp / "repo"; pd = rp / "core" / "examples" / "p1"; (pd / "tex").mkdir(parents=True)
    (pd / "project.json").write_text(json.dumps({"assets": [{"id": "wood", "path": "tex/wood.png"}]}))
    for f in ("tex/wood.png", "tex/undeclared.png", "reference.mp4"):
        (pd / f).write_bytes(b"\x89PNG\r\n\x1a\n")
    probs = CR.media_problems(rp)
    assert probs == ["core/examples/p1/reference.mp4: media file not declared as an original asset",
                     "core/examples/p1/tex/undeclared.png: media file not declared as an original asset"], probs
    return {"upload_files": len(files), "owned_prefixes": list(G.OWN), "declared_asset": "pass", "undeclared/reference": "refused",
            "symlink_file/dir/data_to_private": "refused, nothing copied"}


@test("R08_registry_never_shared_between_configs")
def r08(tmp):
    # found while running R01: the planner cached registries by id(config); CPython reuses ids, so a new config could get
    # a dead config's registry (flaky, wrong evidence). 40 short-lived configs with alternating registries must each see their own.
    wrong = 0
    for k in range(40):
        rec = [{"capability": "webgl3d", "adapter": "threejs", "adapter_version": _ver(), "test_id": f"R08_{k}",
                "scene_or_recipe": f"r08:{k}", "evidence_level": "measured"}]
        d = tmp / str(k); d.mkdir()
        c = Config(_reg_cfg(d, rec))
        if not any(e["test_id"] == f"R08_{k}" for e in P.registry(c).evidence):
            wrong += 1
        del c
    assert wrong == 0, f"{wrong}/40 configs got another config's capability registry"
    return {"configs": 40, "wrong_registry": 0}
