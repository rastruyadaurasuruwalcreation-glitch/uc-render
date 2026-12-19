# HyperFrames adapter tests (Workstream A, 19 Dec 2026). Exec'd by run_tests.py (shares its helpers).
# Fixture: fixtures/hyperframes_orbit (original; 640x360, 30 fps, 1 s). Every output frame carries its own frame index
# as 8 binary squares (#code), so frame-range exactness is read from the pixels, not from file counts.
import hashlib, struct, zlib

HF_FIX = UC / "fixtures" / "hyperframes_orbit"


def _png(path):
    """Minimal stdlib PNG decoder (8-bit RGB/RGBA, non-interlaced) -> (w, h, channels, rows[bytes])."""
    b = Path(path).read_bytes(); assert b[:8] == b"\x89PNG\r\n\x1a\n", path
    i, idat, w = 8, b"", None
    while i < len(b):
        n, t = struct.unpack(">I4s", b[i:i + 8]); d = b[i + 8:i + 8 + n]; i += 12 + n
        if t == b"IHDR":
            w, h, depth, ct, _, _, il = struct.unpack(">IIBBBBB", d)
            assert depth == 8 and ct in (2, 6) and il == 0, (depth, ct, il)
        elif t == b"IDAT":
            idat += d
    ch = 4 if ct == 6 else 3; raw = zlib.decompress(idat); st = w * ch; rows, prev = [], bytearray(st)
    for y in range(h):
        f = raw[y * (st + 1)]; cur = bytearray(raw[y * (st + 1) + 1:(y + 1) * (st + 1)])
        for x in range(st):
            a = cur[x - ch] if x >= ch else 0; up = prev[x]; c = prev[x - ch] if x >= ch else 0
            if f == 1: cur[x] = (cur[x] + a) & 255
            elif f == 2: cur[x] = (cur[x] + up) & 255
            elif f == 3: cur[x] = (cur[x] + (a + up) // 2) & 255
            elif f == 4:
                p = a + up - c; pa, pb, pc = abs(p - a), abs(p - up), abs(p - c)
                cur[x] = (cur[x] + (a if pa <= pb and pa <= pc else up if pb <= pc else c)) & 255
        rows.append(bytes(cur)); prev = cur
    return w, h, ch, rows


def _px(img, x, y):
    w, h, ch, rows = img; return tuple(rows[y][x * ch:(x + 1) * ch])


def _code(img):
    """Frame index written by the fixture: 8 squares of 16 px at (16 + 16k, 328), white = 1."""
    return sum((1 << (7 - k)) for k in range(8) if _px(img, 16 + 16 * k + 8, 336)[0] > 128)


def _hf_project(tmp, pid="hf-fixture", frames=(0, 29), chunk=10, requires=("webgl3d", "dom_overlay", "cpu_only")):
    d = tmp / pid; d.mkdir(parents=True)
    m = {"schema": "uc.manifest/1.1", "project_id": pid, "niche_id": "synthetic-test", "reference_profile": "synthetic-ref@v1",
         "output": {"width": 640, "height": 360, "fps": 30}, "timing": {"driver": "fixed"},
         "visual_spec": {"color": "sRGB", "note": "hyperframes infrastructure fixture"},
         "engines": {"hf": {"adapter": "hyperframes", "scene": "root:uc/fixtures/hyperframes_orbit/index.html",
                            "native_resolution": [640, 360], "recipe": "fixture:hyperframes_orbit"}},
         "tiers": {"final": {"frame_step": 1, "scale": 1.0}, "proxy": {"frame_step": 2, "scale": 0.5}},
         "chunking": {"mode": "fixed", "frames": chunk},
         "shots": [{"id": "H1", "engine": "hf", "frames": list(frames), "requires": list(requires)}],
         "finishing": {"temporal_filters": [], "filters": []}, "captions": None, "audio": None,
         "delivery": {"crf": 18, "preset": "medium"}, "assets": []}
    (d / "project.json").write_text(json.dumps(m, indent=1))
    return d / "project.json"


def _hf_render(tmp, c, mp, frames, tag, tier_name="final"):
    """Render explicit global frames through one adapter session; returns (frame paths, stats)."""
    from uc import adapters as A
    m = Manifest(mp, c); pl = P.build(m, c, tier_name); t = dict(pl["render"][0]); t["frames"] = list(frames)
    t["task_id"] = f"r_test_{tag}"
    ad = A.get("hyperframes", c); dd, fd = tmp / f"d_{tag}", tmp / f"f_{tag}"
    ad.prepare(t, dd, m); s = ad.open_session(t["_profile"], m, P.tier_settings(m, tier_name)); s.timeout_s = 900
    try:
        st = s.render(t, dd, fd)
    finally:
        s.close()
    return sorted(fd.glob("f_*.png")), st


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@test("H01_hyperframes_exact_frame_range")
def h01(tmp):
    cfg = env_for(tmp); c = Config(cfg); mp = _hf_project(tmp, requires=())
    out = {}
    for a, b in ((10, 20), (7, 8), (29, 30)):            # odd boundaries: 1/3 s, a single frame, the last frame
        fr, st = _hf_render(tmp, c, mp, range(a, b), f"{a}_{b}")
        codes = [_code(_png(p)) for p in fr]
        assert codes == list(range(a, b)), f"[{a},{b}) rendered frames {codes}"
        img = _png(fr[0]); assert (img[0], img[1], img[2]) == (640, 360, 4), img[:3]
        out[f"{a}-{b}"] = {"frames": len(fr), "setup_s": round(st["setup_s"], 2),
                           "mean_frame_s": round(sum(st["frame_wall_s"]) / len(fr), 3)}
    fr, _ = _hf_render(tmp, c, mp, [4, 6, 8, 10], "proxy", "proxy")   # proxy tier: frame_step 2 -> rendered at 15 fps
    codes = [_code(_png(p)) for p in fr]
    assert codes == [4, 6, 8, 10], f"proxy frames {codes}"
    out["proxy_step2"] = codes
    return out


@test("H06_hyperframes_timeout_kills_tree")
def h06(tmp):
    from uc import adapters as A
    from uc.adapters.base import TaskTimeout
    cfg = env_for(tmp); c = Config(cfg); mp = _hf_project(tmp, requires=())
    m = Manifest(mp, c); pl = P.build(m, c); t = dict(pl["render"][0]); ad = A.get("hyperframes", c)
    ad.prepare(t, tmp / "d", m); s = ad.open_session(t["_profile"], m, P.tier_settings(m, "final")); s.timeout_s = 1.5
    t0 = time.time()
    try:
        s.render(t, tmp / "d", tmp / "f"); raise AssertionError("1.5 s timeout did not fire")
    except TaskTimeout as e:
        killed = s.p.pid
    finally:
        s.close()
    time.sleep(1)
    alive = []
    for pid_dir in Path("/proc").glob("[0-9]*"):
        try:
            if (pid_dir / "stat").read_text().split()[4] == str(killed):   # process group led by the render process
                alive.append(pid_dir.name)
        except Exception:
            pass
    assert not alive, f"processes of the killed render group still alive: {alive}"
    return {"timeout_s": 1.5, "returned_after_s": round(time.time() - t0, 2), "survivors": 0}


@test("H02_hyperframes_deterministic_and_chunk_invariant")
def h02(tmp):
    cfg = env_for(tmp); c = Config(cfg); mp = _hf_project(tmp, requires=())
    one, st1 = _hf_render(tmp, c, mp, range(0, 30), "full1")
    two, _ = _hf_render(tmp, c, mp, range(0, 30), "full2")
    h1, h2 = [_sha(p) for p in one], [_sha(p) for p in two]
    assert len(h1) == 30 and h1 == h2, f"same range twice differs at {[i for i in range(min(len(h1), len(h2))) if h1[i] != h2[i]][:5]}"
    parts = []
    for a in (0, 10, 20):
        fr, _ = _hf_render(tmp, c, mp, range(a, a + 10), f"part{a}"); parts += [_sha(p) for p in fr]
    diff = [i for i in range(30) if parts[i] != h1[i]]
    assert not diff, f"chunked render differs from single render at frames {diff}"
    return {"frames": 30, "repeat_identical": True, "chunked_3x10_identical": True,
            "setup_s": round(st1["setup_s"], 2), "mean_frame_s": round(sum(st1["frame_wall_s"]) / 30, 3)}


@test("H03_hyperframes_pipeline_and_evidence")
def h03(tmp):
    cfg = env_for(tmp); mp = _hf_project(tmp)
    r = last_json(uc(cfg, "run", str(mp)).stdout)
    assert r["complete"] and r["failed"] == 0, r
    c, m, st, pl = plan_of(cfg, mp)
    assert len(pl["render"]) == 3 and all(t["adapter"] == "hyperframes" for t in pl["render"])
    master = st.output_path(pl["master"]["task_id"]); _, n = content_hash(master)
    assert n == 30, n
    fp = pl["render"][0]["_key"]["engine"]["engine"]
    txt = json.dumps(fp)
    for bad in ("/workspace", "/tmp/", "/home/", "\\\\"):
        assert bad not in txt, f"machine path in fingerprint: {bad}"
    return {"frames": n, "chunks": 3, "fingerprint": fp, "wall_s": r.get("wall_s"),
            "_demonstrates": demonstrated_by_run(cfg, mp, {"hyperframes": ["webgl3d", "dom_overlay", "cpu_only"]})}


@test("H04_hyperframes_refusals")
def h04(tmp):
    cfg = env_for(tmp); c = Config(cfg); out = {}
    from uc import adapters as A
    ad = A.get("hyperframes", c)
    mp = _hf_project(tmp, "hf-size", requires=())
    m = Manifest(mp, c); prof = dict(m.engines["hf"]); prof["native_resolution"] = [320, 180]
    try:
        ad.fingerprint(prof, m); raise AssertionError("declared size != composition size accepted")
    except Exception as e:
        assert "data-width" in str(e), e
    out["size_mismatch"] = "refused"
    mp2 = _hf_project(tmp, "hf-long", frames=(0, 59), requires=())
    try:
        P.build(Manifest(mp2, c), c); raise AssertionError("shot longer than the composition accepted")
    except Exception as e:
        assert "duration" in str(e), e
    out["beyond_duration"] = "refused"
    d = tmp / "netcomp"; shutil.copytree(HF_FIX, d)
    (d / "index.html").write_text((d / "index.html").read_text().replace('"./_uc_lib/three/three.module.js"', '"https://cdn.example.org/three.module.js"'))
    mp3 = _hf_project(tmp, "hf-net", requires=()); mm = json.loads(mp3.read_text())
    shutil.copytree(d, mp3.parent / "comp"); mm["engines"]["hf"]["scene"] = "comp/index.html"; mp3.write_text(json.dumps(mm))
    try:
        P.build(Manifest(mp3, c), c); raise AssertionError("network reference accepted")
    except Exception as e:
        assert "network" in str(e), e
    out["network_reference"] = "refused"
    return out


@test("H05_hybrid_contract_measured")
def h05(tmp):
    """Engine-level hybrid contract facts, measured on the fixture: alpha, colour round trip, anchor projection, timing."""
    cfg = env_for(tmp); c = Config(cfg); mp = _hf_project(tmp, requires=())
    fr, _ = _hf_render(tmp, c, mp, range(0, 30), "contract")
    imgs = [_png(p) for p in fr]; res = {}
    # alpha: an empty corner is fully transparent, the DOM patch fully opaque
    a_bg, a_patch = _px(imgs[0], 600, 340)[3], _px(imgs[0], 40, 40)[3]
    assert a_bg == 0 and a_patch == 255, (a_bg, a_patch)
    # premultiplied vs straight: transparent pixels carry rgb 0 in either case; check edge pixels of the WebGL body
    edge = [(x, y) for y in range(0, 360, 2) for x in range(160, 560, 2) if 0 < _px(imgs[0], x, y)[3] < 255]
    over = sum(1 for x, y in edge if max(_px(imgs[0], x, y)[:3]) > _px(imgs[0], x, y)[3])
    res["alpha"] = {"background_alpha": a_bg, "opaque_alpha": a_patch, "partial_alpha_pixels_sampled": len(edge),
                    "partial_pixels_with_rgb_above_alpha": over,
                    "interpretation": "straight (unpremultiplied) unless every partial pixel has rgb<=alpha"}
    # colour: DOM #3366cc and WebGL #cc6633 patches in the PNG, then through the ffv1 chunk encode and the H.264 master
    def patch(img, x, y):
        return _px(img, x, y)[:3]
    gl = None
    for y in range(0, 200, 2):                         # locate the WebGL patch (orange) once
        for x in range(320, 640, 2):
            p = _px(imgs[0], x, y)
            if p[3] == 255 and abs(p[0] - 0xcc) < 12 and abs(p[1] - 0x66) < 12 and abs(p[2] - 0x33) < 12:
                gl = (x + 6, y + 6); break
        if gl: break
    assert gl, "WebGL colour patch not found"
    png = {"dom_#3366cc": patch(imgs[0], 40, 40), "webgl_#cc6633": patch(imgs[0], *gl)}
    def via(codec_args, ext, dec=()):
        o = tmp / f"enc.{ext}"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(fr[0]), *codec_args, str(o)], check=True)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(o), *dec, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, check=True).stdout
        at = lambda x, y: tuple(raw[(y * 640 + x) * 3:(y * 640 + x) * 3 + 3])
        return {"dom_#3366cc": at(40, 40), "webgl_#cc6633": at(*gl)}
    ffv1 = via(["-c:v", "ffv1", "-pix_fmt", "yuv444p"], "mkv")
    h264 = via(["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"], "mp4")
    # the master encoder (finish.py) writes untagged yuv420p with ffmpeg's default (BT.601) matrix; a player that assumes
    # BT.709 for HD decodes it like this:
    h264_709 = via(["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"], "mp4", ["-vf", "scale=in_color_matrix=bt709"])
    want = {"dom_#3366cc": (0x33, 0x66, 0xcc), "webgl_#cc6633": (0xcc, 0x66, 0x33)}
    err = lambda got: {k: max(abs(a - b) for a, b in zip(got[k], want[k])) for k in want}
    res["colour"] = {"png": png, "ffv1_yuv444p": ffv1, "h264_yuv420p_crf18": h264,
                     "h264_decoded_as_bt709": h264_709,
                     "max_abs_error": {"png": err(png), "ffv1_yuv444p": err(ffv1), "h264_yuv420p_crf18": err(h264),
                                       "h264_decoded_as_bt709": err(h264_709)}}
    assert max(err(png).values()) <= 2, res["colour"]
    # anchor projection: centroid of the unlit green 3D marker vs centroid of the magenta SVG ring drawn at the JS projection
    errs = []
    for img in imgs[::3]:
        g, mg = [], []
        for y in range(0, 360):
            row = img[3][y]
            for x in range(0, 640):
                r, gg, b, a = row[x * 4:x * 4 + 4]
                if a > 200 and gg > 200 and r < 90 and b < 90: g.append((x, y))
                elif a > 200 and r > 200 and b > 200 and gg < 90: mg.append((x, y))
        if len(g) > 20 and len(mg) > 40:
            cg = (sum(p[0] for p in g) / len(g) + 0.5, sum(p[1] for p in g) / len(g) + 0.5)
            cm = (sum(p[0] for p in mg) / len(mg) + 0.5, sum(p[1] for p in mg) / len(mg) + 0.5)
            errs.append(((cg[0] - cm[0]) ** 2 + (cg[1] - cm[1]) ** 2) ** 0.5)
    assert len(errs) >= 5, errs
    res["anchor_px_error"] = {"samples": len(errs), "max": round(max(errs), 3), "mean": round(sum(errs) / len(errs), 3)}
    assert max(errs) <= 1.5, res["anchor_px_error"]
    # timing: HyperFrames clip data-start=0.4 s -> must first appear at frame 12 (30 fps); the frame code must match index
    cue = [i for i, img in enumerate(imgs) if _px(img, 104, 40)[3] == 255]
    assert cue and cue[0] == 12 and cue == list(range(12, 30)), cue
    assert [_code(i) for i in imgs] == list(range(30))
    res["timing"] = {"cue_first_frame": cue[0], "expected": 12, "frame_codes_match": True}
    return res
