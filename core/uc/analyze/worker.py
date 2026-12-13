"""Reference-analysis measurement worker (plugin-style stages).

Run by `uc analyze` as a subprocess with the interpreter named in the machine config (`analyzer.python`),
so the stdlib core can use numpy/OpenCV where a machine already has them, without making them a core
dependency. Every stage declares what it needs; a stage whose dependency is missing records `unavailable`
and the profile builder turns that into an explicit unknown. Nothing is sent to any AI model.

    python -m uc.analyze.worker --src VIDEO --out STAGING [--start S] [--duration D] [--width 320] [--no-cv]

Writes STAGING/measurements/*.json, STAGING/sheets/*.jpg (contact sheet per shot),
STAGING/sequences/*.jpg (selected detailed frame sequences), STAGING/frames/*.png (targeted frames) and
STAGING/run.json (per-stage wall time, peak RSS, availability).

Reused/ported: cut rules from v0.6.2 tools/cut_events.py (uc/analyze/cuts.py); per-pair ORB + RANSAC
similarity camera from v0.6.2 tools/legacy/track_generic.py; warp-residual object-motion measure from
v0.6.2 tools/legacy/motion_gate.py (residual after compensating the fitted camera)."""
import argparse, array, json, math, os, re, resource, subprocess, sys, time
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from uc.analyze import cuts as C          # noqa: E402

WORKER_VERSION = "uc.analyze.worker/1.1.0"
try:
    import numpy as np
    import cv2
    HAVE_CV = True
except Exception:                          # pragma: no cover - depends on the machine
    np = cv2 = None
    HAVE_CV = False


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, **kw)


def jdump(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=1, sort_keys=True))


def rnd(x, n=4):
    return None if x is None else round(float(x), n)


# ---------------------------------------------------------------- stage: probe
def stage_probe(ctx):
    r = sh(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", ctx["src"]], text=True)
    if r.returncode:
        raise RuntimeError(f"ffprobe failed: {r.stderr[-300:]}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    if not v:
        raise RuntimeError("no video stream")
    num, den = (int(x) for x in v["r_frame_rate"].split("/"))
    fps = num / den
    total = float(d["format"]["duration"])
    start = max(0.0, ctx["start"])
    if start >= total:
        raise RuntimeError(f"start {start}s is beyond the source duration {total}s")
    dur = ctx["duration"] if ctx.get("frame_window") else min(ctx["duration"] or total, total - start)
    w, h = int(v["width"]), int(v["height"])
    aw = ctx["width"] - ctx["width"] % 2
    ah = int(round(aw * h / w / 2)) * 2
    ctx.update(fps=fps, seg_dur=dur, start=start, src_w=w, src_h=h, aw=aw, ah=ah, has_audio=a is not None)
    return {"source_duration_s": rnd(total, 3), "segment": {"start_s": rnd(start, 3), "duration_s": rnd(dur, 3)},
            "fps": rnd(fps, 4), "fps_rational": v["r_frame_rate"], "width": w, "height": h, "video_codec": v.get("codec_name"),
            "audio": ({"codec": a.get("codec_name"), "sample_rate": int(a.get("sample_rate", 0)), "channels": a.get("channels")} if a else None),
            "analysis_size": [aw, ah], "method": "ffprobe -show_streams -show_format"}


def _seg_in(ctx):
    if ctx.get("frame_window"):
        return ["-ss", f"{ctx['start']:.6f}", "-t", f"{ctx['seg_dur']:.6f}", "-i", ctx["src"]]
    return ["-ss", f"{ctx['start']:.3f}", "-t", f"{ctx['seg_dur']:.3f}", "-i", ctx["src"]]


# Exact video window for segmented analysis. Audio retains its independent time window.
def _video_args(ctx, vf):
    window = ctx.get("frame_window")
    if window is None:
        return [*_seg_in(ctx), "-an", "-vf", vf]
    pts = window["pts"]; tb = Fraction(window["time_base"])
    if not pts or tb <= 0:
        raise RuntimeError("invalid frame window")
    # Seek a little before the desired frame, retain source PTS, filter by integer
    # timestamps, and stop after the exact number of selected frames. No input -t.
    seek = max(0.0, float(pts[0] * tb) - 1.0)
    select = f"settb=expr={tb.numerator}/{tb.denominator},select=between(pts\\,{pts[0]}\\,{pts[-1]})"
    return ["-copyts", "-ss", f"{seek:.6f}", "-i", ctx["src"], "-map", "0:v:0", "-an",
            "-vf", select + "," + vf, "-fps_mode", "passthrough", "-frames:v", str(len(pts))]


def _check_video_count(ctx, n, stage):
    window = ctx.get("frame_window")
    if window is not None and n != len(window["pts"]):
        raise RuntimeError(f"{stage}: decoded {n}, expected {len(window['pts'])}")


# ---------------------------------------------------------------- stage: scan (ffmpeg, full frame rate)
META = re.compile(r"lavfi\.(signalstats\.(YAVG|YDIF|SATAVG|HUEAVG|YLOW|YHIGH)|scd\.score)=([-+0-9.eE]+)")


def stage_scan(ctx):
    """Full-frame-rate scan at 320 px: signalstats (YAVG, YDIF, SATAVG, HUEAVG, YLOW, YHIGH) + scdet score."""
    mf = Path(ctx["tmp"]) / "meta.txt"
    vf = f"scale=320:-2:flags=area,signalstats,scdet=threshold=100,metadata=print:file={mf}"
    r = sh(["ffmpeg", "-v", "error", "-nostdin", *_video_args(ctx, vf), "-f", "null", "-"], text=True)
    if r.returncode:
        raise RuntimeError(f"scan failed: {r.stderr[-300:]}")
    rows, cur, actual_pts = [], None, []
    for line in mf.read_text().splitlines():
        if line.startswith("frame:"):
            cur = {}; rows.append(cur)
            if ctx.get("frame_window"):
                actual_pts.append(int(re.search(r"\bpts:\s*(-?\d+)", line).group(1)))
        else:
            m = META.search(line)
            if m and cur is not None:
                key = m.group(2) or "SCD"
                cur[key] = float(m.group(3))
    mf.unlink()
    if ctx.get("frame_window") and actual_pts != ctx["frame_window"]["pts"]:
        raise RuntimeError("scan: selected presentation timestamps differ from indexed frame window")
    _check_video_count(ctx, len(rows), "scan")
    ctx["scan"] = rows
    return {"frames": len(rows), "method": "ffmpeg scale=320 signalstats + scdet (per decoded frame)",
            "per_frame": {k: [rnd(r.get(k, 0.0), 2) for r in rows] for k in ("YAVG", "YDIF", "SATAVG", "HUEAVG", "YLOW", "YHIGH", "SCD")}}


# ---------------------------------------------------------------- stage: frames (decode once, streamed)
def _hist444(rgb_bytes):
    h = [0] * 64
    for i in range(0, len(rgb_bytes), 3):
        h[(rgb_bytes[i] >> 6) * 16 + (rgb_bytes[i + 1] >> 6) * 4 + (rgb_bytes[i + 2] >> 6)] += 1
    n = len(rgb_bytes) // 3
    return [x / n for x in h]


def stage_frames(ctx):
    """Decode the segment once (rgb24 at the analysis size, streamed) and measure per frame.
    numpy+OpenCV path: luma/sat statistics, colour histogram, sharpness centre/border, 96x54 thumbnails,
    and per-pair global camera (ORB + RANSAC partial affine = similarity) with warp residual.
    stdlib path: decode at 64x36, luma/sat statistics and colour histogram; camera = unavailable."""
    use_cv = HAVE_CV and not ctx["no_cv"]
    aw, ah = (ctx["aw"], ctx["ah"]) if use_cv else (64, 36)
    # no scaler at all when the size already matches (a same-size swscale pass was measured to bias phase correlation)
    sc = "" if (aw, ah) == (ctx["src_w"], ctx["src_h"]) else f"scale={aw}:{ah}:flags=area,"
    cmd = ["ffmpeg", "-v", "error", "-nostdin", *_video_args(ctx, f"{sc}format=rgb24"),
           "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    fsz = aw * ah * 3
    per, cam, thumbs = [], [], []
    prev = None
    if use_cv:
        orb = cv2.ORB_create(nfeatures=2000, fastThreshold=3)
        bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        my, mx = ah // 10, aw // 10
        c = np.array([aw / 2.0, ah / 2.0])
        ctx["_win"] = cv2.createHanningWindow((aw, ah), cv2.CV_32F)
    while True:
        buf = p.stdout.read(fsz)
        if len(buf) < fsz:
            break
        if use_cv:
            f = np.frombuffer(buf, np.uint8).reshape(ah, aw, 3)
            g = cv2.cvtColor(f, cv2.COLOR_RGB2GRAY)
            hsv = cv2.cvtColor(f, cv2.COLOR_RGB2HSV)
            th = cv2.resize(f, (96, 54), interpolation=cv2.INTER_AREA)
            thumbs.append(th)
            q = (th >> 6).astype(np.int32)
            hist = np.bincount((q[..., 0] * 16 + q[..., 1] * 4 + q[..., 2]).ravel(), minlength=64) / (96 * 54)
            lap = cv2.Laplacian(g, cv2.CV_32F)
            inner = lap[ah // 3:2 * ah // 3, aw // 3:2 * aw // 3]
            mask = np.ones_like(lap, bool); mask[ah // 3:2 * ah // 3, aw // 3:2 * aw // 3] = False
            per.append({"luma": float(g.mean()), "p5": float(np.percentile(g, 5)), "p95": float(np.percentile(g, 95)),
                        "clip_hi": float((g >= 250).mean()), "clip_lo": float((g <= 5).mean()),
                        "sat": float(hsv[..., 1].mean()), "rgb_mean": [float(x) for x in f.reshape(-1, 3).mean(0)],
                        "hist": [float(x) for x in hist], "sharp_c": float(inner.var()), "sharp_b": float(lap[mask].var()),
                        "lhist": [float(x) for x in np.bincount((g >> 4).ravel(), minlength=16) / g.size]})
            kp, de = orb.detectAndCompute(g, None)
            if prev is not None:
                pg, pk, pd = prev
                rd = np.abs(g[my:-my, mx:-mx].astype(np.int16) - pg[my:-my, mx:-mx])
                row = {"features": len(kp), "matches": 0, "inliers": 0, "ok": False,
                       "raw_diff": float(rd.mean()), "raw_changed": float((rd > 25).mean())}
                (px, py), resp = cv2.phaseCorrelate(pg.astype(np.float32), g.astype(np.float32), ctx["_win"])
                gm = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)) > 40
                cells = sum(1 for yy in range(3) for xx in range(3)
                            if gm[yy * ah // 3:(yy + 1) * ah // 3, xx * aw // 3:(xx + 1) * aw // 3].mean() > 0.01)
                row.update(pc_dx=float(px), pc_dy=float(py), pc_resp=float(resp), texture_frac=float(gm.mean()), texture_cells=cells)
                wt = cv2.warpAffine(pg, np.float32([[1, 0, px], [0, 1, py]]), (aw, ah), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                row["pc_res_changed"] = float((np.abs(g[my:-my, mx:-mx].astype(np.int16) - wt[my:-my, mx:-mx]) > 25).mean())
                if pd is not None and de is not None and len(pk) >= 8 and len(kp) >= 8:
                    m = bf.match(pd, de)
                    row["matches"] = len(m)
                    if len(m) >= 8:
                        A = np.float32([pk[x.queryIdx].pt for x in m]); B = np.float32([kp[x.trainIdx].pt for x in m])
                        M, inl = cv2.estimateAffinePartial2D(A, B, method=cv2.RANSAC, ransacReprojThreshold=2.0, maxIters=2000)
                        if M is not None and inl is not None and int(inl.sum()) >= 12:
                            s = math.hypot(M[0, 0], M[1, 0]); rot = math.degrees(math.atan2(M[1, 0], M[0, 0]))
                            moved = M[:, :2] @ c + M[:, 2] - c
                            w = cv2.warpAffine(pg, M, (aw, ah), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                            rr = np.abs(g[my:-my, mx:-mx].astype(np.int16) - w[my:-my, mx:-mx])
                            row.update(ok=True, inliers=int(inl.sum()), dx=float(moved[0]), dy=float(moved[1]), scale=float(s), rot_deg=float(rot),
                                       residual=float(rr.mean()), res_changed=float((rr > 25).mean()),
                                       outlier_frac=float(1 - inl.sum() / len(m)))
                cam.append(row)
            prev = (g, kp, de)
        else:
            Y = [0.299 * buf[i] + 0.587 * buf[i + 1] + 0.114 * buf[i + 2] for i in range(0, fsz, 3)]
            ys = sorted(Y); n = len(Y)
            sat = sum(max(buf[i:i + 3]) - min(buf[i:i + 3]) for i in range(0, fsz, 3)) / n
            thumbs.append(buf)
            per.append({"luma": sum(Y) / n, "p5": ys[int(.05 * n)], "p95": ys[int(.95 * n)], "clip_hi": sum(y >= 250 for y in Y) / n,
                        "clip_lo": sum(y <= 5 for y in Y) / n, "sat": sat,
                        "rgb_mean": [sum(buf[k::3]) / n for k in range(3)], "hist": _hist444(buf),
                        "lhist": [sum(1 for y in Y if int(y) >> 4 == b) / n for b in range(16)]})
    if p.wait():
        raise RuntimeError("frame decoder failed")
    _check_video_count(ctx, len(per), "frames")
    ctx.update(per=per, cam=cam, thumbs=thumbs, thumb_size=(96, 54) if use_cv else (64, 36), cv_used=use_cv)
    return {"frames": len(per), "decode_size": [aw, ah], "cv_used": use_cv,
            "per_frame": {"luma": [rnd(p["luma"], 2) for p in per], "sat": [rnd(p["sat"], 2) for p in per]},
            "method": ("ffmpeg rgb24 pipe; numpy/OpenCV " + (cv2.__version__ if use_cv else "") +
                       ": luma percentiles, HSV saturation, 4x4x4 RGB histogram, Laplacian variance centre/border, "
                       "ORB(800)+BFMatcher+estimateAffinePartial2D RANSAC(2px) per frame pair, warp residual")
                      if use_cv else "ffmpeg rgb24 pipe at 64x36; stdlib luma/saturation/histograms; no camera"}


# ---------------------------------------------------------------- stage: shots/cuts
def stage_shots(ctx):
    scan, per, fps = ctx["scan"], ctx["per"], ctx["fps"]
    n = len(per)
    # The metadata-print scan can drop one frame at the segment start (observed on a stream with start_time 0.033):
    # align its YAVG series to the decoded per-frame luma (offset in -2..2 with the least mean abs difference).
    ya = [r.get("YAVG", 0.0) for r in scan]; yl = [p["luma"] for p in per]
    da = [ya[k + 1] - ya[k] for k in range(len(ya) - 1)]; dl = [yl[k + 1] - yl[k] for k in range(n - 1)]
    def score(o):      # correlation of frame-to-frame luma changes (insensitive to limited vs full range)
        pr = [(da[k], dl[k + o]) for k in range(len(da)) if 0 <= k + o < len(dl)]
        if len(pr) < 3:
            return 0.0
        ma = sum(a for a, _ in pr) / len(pr); mb = sum(b for _, b in pr) / len(pr)
        cov = sum((a - ma) * (b - mb) for a, b in pr)
        va = math.sqrt(sum((a - ma) ** 2 for a, _ in pr)); vb = math.sqrt(sum((b - mb) ** 2 for _, b in pr))
        return cov / (va * vb) if va > 0 and vb > 0 else 0.0
    sc = {o: score(o) for o in range(-2, 3)}
    off = max(sc, key=lambda o: (round(sc[o], 3), o == 0))
    if ctx.get("frame_window") or sc[off] - sc[0] < 0.05:
        off = 0                                   # keep the natural alignment unless another offset is clearly better
    al = [None] * n
    for k, r in enumerate(scan):
        if 0 <= k + off < n:
            al[k + off] = r
    ctx["scan_offset"] = off
    ydif = [(r or {}).get("YDIF", 0.0) for r in al]
    scd = [(r or {}).get("SCD", 0.0) for r in al]
    hists = [p["hist"] for p in per[:n]]
    breaks = None
    cam = ctx.get("cam")
    if cam:
        # registration break (port of the v0.6.2 cut_indep.py idea): across a real cut the camera fit between the two
        # frames fails or its inliers collapse; across a flash or an overlay appearing it holds.
        breaks = {}
        for i in range(1, n):
            if i - 1 >= len(cam):
                break
            r = cam[i - 1]
            nb = [cam[j]["inliers"] for j in range(max(0, i - 9), min(len(cam), i + 8)) if j != i - 1 and cam[j]["ok"]]
            med = sorted(nb)[len(nb) // 2] if nb else 0
            breaks[i] = (not r["ok"] and med >= 30) or (r["ok"] and med >= 30 and r["inliers"] < 0.25 * med)
    cands = C.confirm(C.detect_candidates(ydif, scd, fps), hists, scd, breaks=breaks)
    cut_frames = [c["frame"] for c in cands if c["confirmed"]]
    # cut kind and content frame rate: ported (MIT, (c) 2026 FreshStack) from kelano86/reverse-video
    # scripts/measure.py detect_cuts()/real_fps(), commit 0b4e1b3; adapted to this module's signals.
    D = [v / 255.0 for v in ydif]
    kinds = {}
    for t in cut_frames:
        lo = max(1, t - 12); hi = min(n, t + 13)
        base = sorted(D[lo:t] + D[t + 1:hi])[len(D[lo:t] + D[t + 1:hi]) // 2] if hi - lo > 2 else 0.0
        lim = max(0.5 * D[t], 3 * base + 0.02 / 2.55)
        a = t
        while a - 1 > 0 and D[a - 1] > lim:
            a -= 1
        b = t
        while b + 1 < n and D[b + 1] > lim:
            b += 1
        k = {"span_frames": b - a + 1, "kind": "transition" if b - a + 1 >= 3 else "new", "ecc_cc": None, "zoom": None}
        if ctx.get("cv_used") and k["kind"] == "new":
            g0 = cv2.cvtColor(ctx["thumbs"][max(0, a - 1)], cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
            g1 = cv2.cvtColor(ctx["thumbs"][min(n - 1, b)], cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
            best = None
            for s0 in (1.0, 1.12, 1.25, 1 / 1.12, 1 / 1.25):
                w0 = np.array([[s0, 0, (1 - s0) * 48], [0, s0, (1 - s0) * 27]], np.float32)
                try:
                    cc, w0 = cv2.findTransformECC(g0, g1, w0, cv2.MOTION_AFFINE,
                                                  (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-5), None, 3)
                except cv2.error:
                    continue
                if best is None or cc > best[0]:
                    best = (cc, w0)
            if best is not None:
                k["ecc_cc"] = rnd(best[0], 3)
                if best[0] >= 0.78:
                    zs = math.sqrt(abs(np.linalg.det(best[1][:, :2])))
                    k["zoom"] = rnd(zs, 3)
                    k["kind"] = "punch" if abs(math.log(zs)) >= math.log(1.06) else "jump"
        elif not ctx.get("cv_used") and k["kind"] == "new":
            k["kind"] = "hard_cut_unclassified"
        kinds[t] = k
    w = max(5, int(fps / 2))
    act = [sum(D[max(0, i - w):i + w + 1]) / len(D[max(0, i - w):i + w + 1]) for i in range(n)]
    moving = [a_ > 0.004 for a_ in act]
    dup = sum(1 for i in range(n) if moving[i] and D[i] < 0.0004)   # stricter than the original 0.002: small moving objects on flat ground are not repeats
    content_fps = fps if sum(moving) < fps else round(fps * (1 - dup / sum(moving)), 2)
    bounds = [0] + cut_frames + [n]
    shots = []
    for i in range(len(bounds) - 1):
        a, b = bounds[i], bounds[i + 1] - 1
        if b < a:
            continue
        shots.append({"id": f"S{i + 1:02d}", "frame_start": a, "frame_end": b, "t_start_s": rnd(a / fps, 4),
                      "t_end_s": rnd((b + 1) / fps, 4), "cut_in": "start" if i == 0 else kinds[a]["kind"]})
    fd = C.fades([p["luma"] for p in per[:n]], fps)
    flashes = [i for i in range(1, n - 1) if per[i]["luma"] - max(per[i - 1]["luma"], per[i + 1]["luma"]) > 40]
    ctx.update(shots=shots, n=n)
    return {"frames": n, "scan_alignment_offset": off, "scan_rows": len(scan), "candidates": cands,
            "cut_kinds": {str(k): v for k, v in kinds.items()}, "content_fps": content_fps,
            "cut_kind_method": "ported from kelano86/reverse-video (MIT) measure.py: span of high-difference frames >= 3 -> "
                               "transition; else affine ECC (inits 1, 1.12, 1.25, 1/1.12, 1/1.25) between the frames either side "
                               "on 96x54 thumbnails: cc >= 0.78 -> punch (zoom >= 6%) or jump (same setup), else new shot; "
                               "content fps = fps x (1 - repeated frames / moving frames)", "cuts": cut_frames, "shots": shots, "black_runs": fd, "flash_frames": flashes,
            "method": "adaptive local YDIF spike + scdet peak (port of v0.6.2 cut_events.detect_candidates), confirmed by "
                      "both detectors agreeing, RGB 4x4x4 histogram chi2 >= 0.25, scdet >= 20, YDIF >= 3x its adaptive threshold, or "
                      "(OpenCV path) a registration break: the similarity-camera fit across the pair fails or keeps < 25% of the "
                      "neighbouring inliers (v0.6.2 cut_indep idea); black runs: mean luma < 18 for >= 3 frames",
            "known_misses": ["same-setup / dark-on-dark cuts without a registration break (stdlib path: no registration check)",
                             "dissolves and wipes (not detected)"]}


# ---------------------------------------------------------------- stage: camera (global vs residual)
PAN_THR = 0.15      # % of frame width per frame (camera pan/tilt considered moving above this mean)
ZOOM_THR = 0.0008   # |scale-1| per frame
ROLL_THR = 0.03     # degrees per frame


def _robust(v):
    """median, MAD, and a clipped sum (each value clipped to median +- 4 MAD) - robust to bad pairs."""
    m = sorted(v)[len(v) // 2]
    mad = sorted(abs(x - m) for x in v)[len(v) // 2]
    lo, hi = m - 4 * mad - 1e-9, m + 4 * mad + 1e-9
    return m, mad, sum(min(max(x, lo), hi) for x in v)


def stage_camera(ctx):
    if not ctx.get("cv_used"):
        return {"available": False, "reason": "numpy/OpenCV not available to the analyzer interpreter (or --no-cv)"}
    cam, shots, aw, ah, fps = ctx["cam"], ctx["shots"], ctx["aw"], ctx["ah"], ctx["fps"]
    per_shot, seqs = [], []
    for s in shots:
        rows = [(i + 1, cam[i]) for i in range(s["frame_start"], s["frame_end"]) if i < len(cam)]   # pair (i -> i+1) inside the shot
        good = [(f, r) for f, r in rows if r["ok"]]
        base = {"shot": s["id"], "pairs": len(rows)}
        if not rows:
            per_shot.append({**base, "status": "single_frame"}); continue
        cov = len(good) / len(rows)
        base.update(fit_coverage=rnd(cov, 3), mean_raw_diff=rnd(sum(r["raw_diff"] for _, r in rows) / len(rows), 3),
                    mean_changed_area=rnd(sum(r["raw_changed"] for _, r in rows) / len(rows), 5))
        if cov >= 0.5:
            k = len(good); scale_up = len(rows) / k
            series = {"pan": [-r["dx"] / aw * 100 for _, r in good], "tilt": [-r["dy"] / ah * 100 for _, r in good],
                      "zoom": [r["scale"] - 1 for _, r in good], "roll": [r["rot_deg"] for _, r in good]}
            thr = {"pan": PAN_THR, "tilt": PAN_THR, "zoom": ZOOM_THR, "roll": ROLL_THR}
            st, moving = {}, {}
            for key, v in series.items():
                med, mad, tot = _robust(v)
                st[key] = (med, mad, tot * scale_up)
                moving[key] = abs(med) > thr[key] and abs(med) > 3 * 1.4826 * mad / math.sqrt(k)
            res = [r["residual"] for _, r in good]; raw = [r["raw_diff"] for _, r in good]
            mean = lambda v: sum(v) / len(v)
            comp = mean(raw) - mean(res)
            base.update({"pan_pct_w_per_frame": rnd(st["pan"][0], 4), "tilt_pct_h_per_frame": rnd(st["tilt"][0], 4),
                         "pan_total_pct_w": rnd(st["pan"][2], 2), "tilt_total_pct_h": rnd(st["tilt"][2], 2),
                         "zoom_factor_total": rnd(math.exp(sum(math.log(1 + z) for z in series["zoom"]) * scale_up), 4),
                         "roll_total_deg": rnd(st["roll"][2], 3),
                         "pan_pct_w_per_frame_phasecorr": rnd(sorted(-r["pc_dx"] / aw * 100 for _, r in good)[k // 2], 4),
                         "tilt_pct_h_per_frame_phasecorr": rnd(sorted(-r["pc_dy"] / ah * 100 for _, r in good)[k // 2], 4), "mean_inliers": rnd(mean([r["inliers"] for _, r in good]), 1),
                         "mean_residual_after_camera": rnd(mean(res), 3),
                         "camera_explained_fraction": rnd(comp / mean(raw), 3) if mean(raw) > 0.05 else None,
                         "moving": moving, "status": "measured", "classification": "+".join(k2 for k2, v in moving.items() if v) or "static"})
        else:
            pcs = [(f, r) for f, r in rows if r.get("pc_resp", 0) > 0.1 and r.get("texture_cells", 0) >= 4 and r.get("texture_frac", 0) >= 0.03]
            if len(pcs) / len(rows) >= 0.5:
                k = len(pcs)
                pan = [-r["pc_dx"] / aw * 100 for _, r in pcs]; tilt = [-r["pc_dy"] / ah * 100 for _, r in pcs]
                (pm, pmad, ptot), (tm, tmad, ttot) = _robust(pan), _robust(tilt)
                moving = {"pan": abs(pm) > PAN_THR and abs(pm) > 3 * 1.4826 * pmad / math.sqrt(k),
                          "tilt": abs(tm) > PAN_THR and abs(tm) > 3 * 1.4826 * tmad / math.sqrt(k), "zoom": None, "roll": None}
                base.update(status="measured_translation_only", phasecorr_coverage=rnd(k / len(rows), 3),
                            pan_pct_w_per_frame=rnd(pm, 4), tilt_pct_h_per_frame=rnd(tm, 4),
                            pan_pct_w_per_frame_phasecorr=rnd(pm, 4), tilt_pct_h_per_frame_phasecorr=rnd(tm, 4),
                            pan_total_pct_w=rnd(ptot * len(rows) / k, 2), tilt_total_pct_h=rnd(ttot * len(rows) / k, 2),
                            zoom_factor_total=None, roll_total_deg=None, moving=moving,
                            classification="+".join(k2 for k2, v in moving.items() if v) or "static",
                            note="ORB found too few features; translation from phase correlation on a textured frame "
                                 "(>= 4 of 9 cells and >= 3% of pixels with gradient > 40); zoom/roll not measured")
            else:
                base.update(status="insufficient_features",
                            note="too few trackable features and too little texture (e.g. a flat card): global camera motion "
                                 "is unobservable here; frame differences are reported as residual motion")
        per_shot.append(base)
        # residual (non-camera) motion sequences: changed-area fraction (|diff| > 25) after camera compensation,
        # or of the raw difference where no camera could be fitted
        tonly = base.get("status") == "measured_translation_only"
        vals = [(f, r["res_changed"] if (r["ok"] and not tonly) else (r["pc_res_changed"] if tonly else r["raw_changed"])) for f, r in rows]
        q1 = sorted(v for _, v in vals)[len(vals) // 4]
        # relative to the shot's own quiet level; when even the quiet quarter moves (continuous motion through
        # the shot) the absolute floor applies, so the whole stretch is reported
        thr_c = 0.002 if q1 > 0.002 else max(0.002, 3 * q1)
        run = None
        for idx, (f, v) in enumerate(vals):
            hot = v > thr_c
            if hot and run is None:
                run = [f, f, []]
            if hot:
                run[1] = f; run[2].append(v)
            if run is not None and (not hot or idx == len(vals) - 1):
                if run[1] - run[0] + 1 >= 4:
                    seqs.append({"shot": s["id"], "frames": [run[0], run[1]], "t_s": [rnd(run[0] / fps, 3), rnd((run[1] + 1) / fps, 3)],
                                 "peak_changed_area": rnd(max(run[2]), 4), "mean_changed_area": rnd(sum(run[2]) / len(run[2]), 4),
                                 "threshold": rnd(thr_c, 4), "camera_compensated": base.get("status") in ("measured", "measured_translation_only")})
                run = None
    ctx["seqs"] = seqs
    return {"available": True, "per_shot": per_shot, "residual_motion_sequences": seqs,
            "per_pair": [{k: (rnd(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in cam],
            "thresholds": {"pan_tilt_pct_per_frame": PAN_THR, "zoom_per_frame": ZOOM_THR, "roll_deg_per_frame": ROLL_THR,
                           "significance": "|median| > threshold and > 3 x robust std error"},
            "method": "ORB(2000, FAST 3) features, cross-checked Hamming matches, cv2.estimateAffinePartial2D (similarity: translation, "
                      "uniform scale, rotation) with RANSAC 2 px (>= 12 inliers) per consecutive frame pair inside a shot (pairs across cuts "
                      "excluded); cross-check: cv2.phaseCorrelate (Hann window) translation per pair; per-shot rates are medians, totals are clipped sums; residual = |frame - camera-warped previous frame| over "
                      "the inner 80% (port of the v0.6.2 motion_gate idea); residual sequences = changed-area fraction (|diff| > 25) above "
                      "max(0.002, 3 x lower quartile). A similarity model cannot separate pan from lateral camera translation or measure "
                      "parallax; parallax and object motion both appear as residual."}


# ---------------------------------------------------------------- stage: look (lighting / colour / composition)
def _palette(hist):
    cents = [(32 + 64 * (b // 16), 32 + 64 * ((b // 4) % 4), 32 + 64 * (b % 4)) for b in range(64)]
    top = sorted(range(64), key=lambda b: -hist[b])[:5]
    return [{"rgb_bin_centre": "#%02x%02x%02x" % cents[b], "share": rnd(hist[b], 3)} for b in top if hist[b] > 0.01]


def _grid(thumb, tw, th):
    """3x3 edge-energy grid + luma centroid from a thumbnail (stdlib, works for both paths)."""
    if HAVE_CV and not isinstance(thumb, (bytes, bytearray)):
        px = thumb.astype(int).tolist(); Y = [[0.299 * p[0] + 0.587 * p[1] + 0.114 * p[2] for p in row] for row in px]
    else:
        Y = [[0.299 * thumb[(y * tw + x) * 3] + 0.587 * thumb[(y * tw + x) * 3 + 1] + 0.114 * thumb[(y * tw + x) * 3 + 2]
              for x in range(tw)] for y in range(th)]
    g = [[0.0] * 3 for _ in range(3)]; tot = sx = sy = 0.0
    for y in range(1, th - 1):
        for x in range(1, tw - 1):
            e = abs(Y[y][x + 1] - Y[y][x - 1]) + abs(Y[y + 1][x] - Y[y - 1][x])
            g[min(2, 3 * y // th)][min(2, 3 * x // tw)] += e
            tot += Y[y][x]; sx += x * Y[y][x]; sy += y * Y[y][x]
    s = sum(map(sum, g)) or 1.0
    rows_dark = [sum(Y[y]) / tw < 8 for y in range(th)]
    top = next((i for i, d in enumerate(rows_dark) if not d), 0); bot = next((i for i, d in enumerate(reversed(rows_dark)) if not d), 0)
    lr = sum(abs(Y[y][x] - Y[y][tw - 1 - x]) for y in range(th) for x in range(tw // 2)) / (th * (tw // 2) * 255)
    return {"edge_energy_3x3": [[rnd(v / s, 3) for v in r] for r in g],
            "luma_centroid": [rnd(sx / tot / tw, 3), rnd(sy / tot / th, 3)] if tot else None,
            "letterbox_rows_pct": [rnd(top / th * 100, 1), rnd(bot / th * 100, 1)], "lr_asymmetry": rnd(lr, 3)}


def stage_look(ctx):
    per, shots, (tw, th) = ctx["per"], ctx["shots"], ctx["thumb_size"]
    out = []
    for s in shots:
        a, b = s["frame_start"], s["frame_end"]
        P = per[a:b + 1]; k = len(P)
        hist = [sum(p["hist"][i] for p in P) / k for i in range(64)]
        lh = [sum(p["lhist"][i] for p in P) / k for i in range(16)]
        rgb = [sum(p["rgb_mean"][c] for p in P) / k for c in range(3)]
        mid = (a + b) // 2
        row = {"shot": s["id"], "frames": [a, b], "mean_luma": rnd(sum(p["luma"] for p in P) / k, 2),
               "p5_luma": rnd(sum(p["p5"] for p in P) / k, 1), "p95_luma": rnd(sum(p["p95"] for p in P) / k, 1),
               "contrast_p95_p5": rnd(sum(p["p95"] - p["p5"] for p in P) / k, 1),
               "highlight_clip_pct": rnd(100 * sum(p["clip_hi"] for p in P) / k, 3), "shadow_crush_pct": rnd(100 * sum(p["clip_lo"] for p in P) / k, 3),
               "mean_saturation": rnd(sum(p["sat"] for p in P) / k, 2), "mean_rgb": [rnd(x, 1) for x in rgb],
               "warm_minus_cool": rnd(rgb[0] - rgb[2], 1), "luma_hist16": [rnd(x, 4) for x in lh], "palette_top5": _palette(hist),
               "luma_trend_first_last": [rnd(P[0]["luma"], 1), rnd(P[-1]["luma"], 1)],
               "composition_mid_frame": dict(_grid(ctx["thumbs"][mid], tw, th), frame=mid)}
        if "sharp_c" in P[0]:
            sc = sum(p["sharp_c"] for p in P) / k; sb = sum(p["sharp_b"] for p in P) / k
            row["sharpness_centre_over_border"] = rnd(sc / sb, 3) if sb > 1e-6 else None
        out.append(row)
    return {"per_shot": out, "method": "per-frame luma percentiles, clip (>=250) / crush (<=5) fractions, saturation, "
            "4x4x4 RGB histogram (palette = top bins, bin centres), 16-bin luma histogram, Laplacian variance centre/border "
            "(defocus cue, numpy path only), 3x3 edge-energy grid + luma centroid + letterbox rows on the mid-frame thumbnail"}


# ---------------------------------------------------------------- stage: frames for sheets, text and sequences
def stage_targeted(ctx):
    """Extract a few targeted frames (6 per shot + 8 per selected residual-motion sequence, max 3 sequences)
    in ONE decode pass, build contact sheets and sequence strips with ffmpeg xstack, and run a cheap
    text-region detector on each shot's mid frame (OpenCV path only)."""
    shots, seqs = ctx["shots"], sorted(ctx.get("seqs", []), key=lambda s: -s["peak_changed_area"])[:3]
    want = {}
    for s in shots:
        a, b = s["frame_start"], s["frame_end"]
        idx = sorted({a + round(i * (b - a) / 5) for i in range(6)})
        want[f"sheet_{s['id']}"] = idx
    for j, q in enumerate(seqs):
        a, b = q["frames"]
        want[f"seq_{j + 1:02d}_{q['shot']}"] = sorted({a + round(i * (b - a) / 7) for i in range(8)})
        q["artifact"] = f"seq_{j + 1:02d}_{q['shot']}"
    allf = sorted({f for v in want.values() for f in v})
    fd = Path(ctx["out"]) / "frames"; fd.mkdir(parents=True, exist_ok=True)
    ew = min(640, ctx["src_w"] - ctx["src_w"] % 2)
    eh = int(round(ew * ctx["src_h"] / ctx["src_w"] / 2)) * 2
    # decode again with the same input options as the frames stage, so frame indices are identical
    sc = "" if (ew, eh) == (ctx["src_w"], ctx["src_h"]) else f"scale={ew}:{eh}:flags=area,"
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", *_video_args(ctx, f"{sc}format=rgb24"),
                          "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    fsz, k, fmap, wanted = ew * eh * 3, 0, {}, set(allf)
    while True:
        buf = p.stdout.read(fsz)
        if len(buf) < fsz:
            break
        if k in wanted:
            dst = fd / f"f{k:05d}.ppm"
            dst.write_bytes(b"P6 %d %d 255\n" % (ew, eh) + buf)
            fmap[k] = dst
        k += 1
    if p.wait():
        raise RuntimeError("targeted frame decoder failed")
    _check_video_count(ctx, k, "targeted")
    if set(fmap) != wanted:
        raise RuntimeError(f"targeted extract missing frames {sorted(wanted - set(fmap))[:5]}")
    built = {}
    for name, idx in want.items():
        sub = "sheets" if name.startswith("sheet_") else "sequences"
        dst = Path(ctx["out"]) / sub / f"{name}.jpg"; dst.parent.mkdir(exist_ok=True)
        cols = 3 if name.startswith("sheet_") else 4
        ins, filt = [], []
        for i, f in enumerate(idx):
            ins += ["-i", str(fmap[f])]
            filt.append(f"[{i}:v]scale=256:-2[v{i}]")
        if len(idx) == 1:
            rr = sh(["ffmpeg", "-v", "error", "-y", *ins, "-vf", "scale=256:-2", "-q:v", "4", str(dst)], text=True)
        else:
            layout = "|".join(f"{(i % cols) * 256}_{'0' if i < cols else '+'.join(['h0'] * (i // cols))}" for i in range(len(idx)))
            fc = ";".join(filt) + ";" + "".join(f"[v{i}]" for i in range(len(idx))) + f"xstack=inputs={len(idx)}:layout={layout}:fill=black"
            rr = sh(["ffmpeg", "-v", "error", "-y", *ins, "-filter_complex", fc, "-q:v", "4", str(dst)], text=True)
        if rr.returncode:
            raise RuntimeError(f"sheet {name} failed: {rr.stderr[-300:]}")
        built[name] = {"path": f"{sub}/{name}.jpg", "frames": idx, "tile_width": 256, "columns": cols}
    text = {}
    if ctx.get("cv_used"):
        for s in shots:
            mid = want[f"sheet_{s['id']}"][len(want[f"sheet_{s['id']}"]) // 2]
            text[s["id"]] = dict(_text_regions(fmap[mid]), frame=mid)
    keep = {f for v in want.values() for f in v[len(v) // 2:len(v) // 2 + 1]}     # keep only each set's middle frame
    for f, pth in fmap.items():
        if f in keep:
            sh(["ffmpeg", "-v", "error", "-y", "-i", str(pth), str(pth.with_suffix(".png"))])
        pth.unlink()
    return {"artifacts": built, "kept_frames": {f"frames/f{f:05d}.png": f for f in sorted(keep)}, "text_regions": text,
            "sequences": seqs, "extract_width": ew,
            "method": "one streamed decode (same input options as the frames stage, so indices match) keeping only the targeted frames; xstack contact sheets (6 frames/shot, 3 columns) "
                      "and sequence strips (8 frames, 4 columns) at 256 px tiles; text: morphological gradient + horizontal close + "
                      "contour filter (aspect >= 1.8, height 6-60 px, fill >= 0.45) on each shot's mid frame"}


def _text_regions(ppm):
    raw = Path(ppm).read_bytes(); hdr = raw.split(b"\n", 1)
    w0, h0 = (int(x) for x in hdr[0].split()[1:3])
    g = cv2.cvtColor(np.frombuffer(hdr[1], np.uint8).reshape(h0, w0, 3), cv2.COLOR_RGB2GRAY)
    h, w = g.shape
    grad = cv2.morphologyEx(g, cv2.MORPH_GRADIENT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    _, bw = cv2.threshold(grad, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    con = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 1)))
    cnts, _ = cv2.findContours(con, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in cnts:
        x, y, bw_, bh = cv2.boundingRect(c)
        if 6 <= bh <= 60 and bw_ >= 1.8 * bh and bw_ < 0.9 * w:
            fill = cv2.countNonZero(bw[y:y + bh, x:x + bw_]) / float(bw_ * bh)
            if fill >= 0.45:
                boxes.append([round(x / w, 3), round(y / h, 3), round(bw_ / w, 3), round(bh / h, 3)])
    return {"text_like_regions": len(boxes), "boxes_norm_xywh": sorted(boxes)[:20]}


# ---------------------------------------------------------------- stage: audio
def stage_audio(ctx):
    if not ctx["has_audio"]:
        return {"available": False, "reason": "no audio stream"}
    r = sh(["ffmpeg", "-nostdin", "-hide_banner", *_seg_in(ctx), "-vn", "-af", "silencedetect=noise=-45dB:d=0.25,ebur128=peak=true",
            "-f", "null", "-"], text=True)
    err = r.stderr
    def grab(pat):
        m = re.findall(pat, err)
        return float(m[-1]) if m else None
    loud = {"integrated_lufs": grab(r"I:\s+(-?[\d.]+) LUFS"), "lra_lu": grab(r"LRA:\s+(-?[\d.]+) LU"),
            "true_peak_dbfs": grab(r"Peak:\s+(-?[\d.]+) dBFS")}
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", err)]
    sil = [[rnd(max(0, s), 3), rnd(ends[i], 3) if i < len(ends) else rnd(ctx["seg_dur"], 3)] for i, s in enumerate(starts)]
    sr = 8000
    pr = sh(["ffmpeg", "-v", "error", "-nostdin", *_seg_in(ctx), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"])
    x = array.array("h"); x.frombytes(pr.stdout[:len(pr.stdout) // 2 * 2])
    hop = sr // 50                                    # 20 ms
    env = []
    for i in range(0, len(x) - hop + 1, hop):
        seg = x[i:i + hop]
        env.append(math.sqrt(sum(v * v for v in seg) / hop) / 32768.0)
    db = [20 * math.log10(max(e, 1e-6)) for e in env]
    onsets, last = [], -10
    for i in range(3, len(db)):
        base = sorted(db[max(0, i - 25):i])[len(db[max(0, i - 25):i]) // 2]
        if db[i] - base > 9 and db[i] > -45 and db[i] - db[i - 1] > 4 and i - last > 5:
            onsets.append(rnd(i * 0.02, 2)); last = i
    out = {"available": True, "loudness": loud, "silences_s": sil, "onsets_s": onsets,
           "onset_rate_per_s": rnd(len(onsets) / max(ctx["seg_dur"], 1e-6), 3),
           "rms_envelope_db_20ms_summary": {"p10": rnd(sorted(db)[len(db) // 10], 1), "p50": rnd(sorted(db)[len(db) // 2], 1),
                                            "p90": rnd(sorted(db)[9 * len(db) // 10], 1)} if db else None,
           "method": "ffmpeg ebur128 (peak=true) + silencedetect(-45 dB, 0.25 s); mono 8 kHz RMS envelope (20 ms) with "
                     "onset = rise > 9 dB over the 0.5 s median and > 4 dB frame-to-frame"}
    if HAVE_CV and len(x) > sr:
        a = np.frombuffer(x.tobytes(), np.int16).astype(np.float32) / 32768.0
        win = sr // 2; doms, flat = [], []
        for i in range(0, len(a) - win + 1, win):
            s = a[i:i + win] * np.hanning(win)
            sp = np.abs(np.fft.rfft(s)) + 1e-9
            if (s ** 2).mean() < 1e-6:
                continue
            doms.append(float(np.argmax(sp[1:]) + 1) * sr / win)
            flat.append(float(np.exp(np.log(sp).mean()) / sp.mean()))
        e = np.array(env) - np.mean(env)
        mod = None
        if len(e) > 100:
            ms = np.abs(np.fft.rfft(e)); fr = np.fft.rfftfreq(len(e), 0.02)
            band = ms[(fr >= 2) & (fr <= 8)].sum(); tot = ms[(fr >= 0.5) & (fr <= 25)].sum()
            mod = float(band / tot) if tot > 0 else None
        out["spectral"] = {"dominant_hz_per_0_5s": [rnd(d, 1) for d in doms][:120], "mean_spectral_flatness": rnd(np.mean(flat), 4) if flat else None,
                           "envelope_modulation_2_8hz_fraction": rnd(mod, 3),
                           "method": "numpy rfft, Hann 0.5 s windows on the 8 kHz mono mix (frequencies above 4 kHz are not seen); "
                                     "envelope modulation spectrum of the 20 ms RMS envelope"}
    return out


STAGES = [("probe", stage_probe, "stdlib+ffprobe"), ("scan", stage_scan, "stdlib+ffmpeg"), ("frames", stage_frames, "numpy+opencv (stdlib fallback)"),
          ("shots", stage_shots, "stdlib"), ("camera", stage_camera, "numpy+opencv"), ("look", stage_look, "stdlib"),
          ("targeted", stage_targeted, "stdlib+ffmpeg (+opencv for text)"), ("audio", stage_audio, "stdlib+ffmpeg (+numpy spectral)")]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--start", type=float, default=0.0); ap.add_argument("--duration", type=float, default=0.0)
    ap.add_argument("--width", type=int, default=320); ap.add_argument("--no-cv", action="store_true")
    ap.add_argument("--frame-window", type=Path, help="internal exact video window for segmented analysis")
    a = ap.parse_args(argv)
    out = Path(a.out); (out / "measurements").mkdir(parents=True, exist_ok=True)
    tmp = out / "_tmp"; tmp.mkdir(exist_ok=True)
    ctx = {"src": a.src, "out": str(out), "tmp": str(tmp), "start": a.start, "duration": a.duration, "width": a.width, "no_cv": a.no_cv}
    if a.frame_window:
        ctx["frame_window"] = json.loads(a.frame_window.read_text())
    run = {"worker": WORKER_VERSION, "python": sys.version.split()[0], "numpy_opencv": HAVE_CV and not a.no_cv,
           "opencv_version": cv2.__version__ if HAVE_CV else None, "numpy_version": np.__version__ if HAVE_CV else None,
           "stages": {}}
    t_all = time.time()
    for name, fn, needs in STAGES:
        t0 = time.time()
        res = fn(ctx)
        res["stage"] = name; res["needs"] = needs
        jdump(out / "measurements" / f"{name}.json", res)
        run["stages"][name] = {"wall_s": round(time.time() - t0, 3), "rss_self_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)}
    try:
        tmp.rmdir()
    except OSError:
        pass
    run["wall_s"] = round(time.time() - t_all, 3)
    run["peak_rss_mb"] = {"worker": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
                          "largest_child_ffmpeg": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 1)}
    jdump(out / "run.json", run)
    print(json.dumps({"ok": True, "wall_s": run["wall_s"], "peak_rss_mb": run["peak_rss_mb"]}))


if __name__ == "__main__":
    main()
