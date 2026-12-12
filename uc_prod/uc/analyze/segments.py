"""Long references: cached, resumable segment analysis (Phase B2).

    uc analyze-segments SRC --cache DIR [--segment-s 60] [--width 320] [--no-cv] [--out merged.json]

The source is split by TIME into segments of `--segment-s` seconds. Each segment k > 0 starts ONE FRAME early
(overlap), so the frame pair across every segment boundary is measured inside segment k: a cut exactly on a
boundary is detected and nothing between segments is unmeasured.

Cache: <cache>/<key>/ with key = sha256(source sha256, segment frame range, fps, analysis params, worker +
analyzer versions). A segment is complete only when its `done.json` exists (written last, atomically).
Resume: complete segments are reused (cache hits); a segment directory without `done.json` that carries this
tool's ownership marker (`.uc_segment.json`) is an interrupted run and is redone; a directory at a key path
WITHOUT the marker is not ours and is refused (never deleted).

Merge (global frame indices / timestamps over the whole source):
  cuts      union of per-segment cuts shifted by the segment's first global frame (deduplicated within 1 frame)
  shots     rebuilt from the merged cuts, so a shot that spans a segment boundary is ONE shot
            (`spans_segments` lists every segment it touches)
  camera    per-pair tracks stitched into one global series; per-shot rates are recomputed over the stitched
            track; at every boundary inside a shot the rate just before/after is compared (`continuity`)
  residual  residual-motion runs shifted to global frames and joined across boundaries
Bounds: no full-resolution decode is kept; per-segment artifacts (contact sheets, strips) stay in the cache."""
import json, math, os, shutil, subprocess, sys, time
from fractions import Fraction
from pathlib import Path
from ..util import sha256_file, hash_obj, now_iso, atomic_write_text

UC = Path(__file__).resolve().parents[2]
SEG_VERSION = "uc.analyze.segments/1.1.0"
MARKER = ".uc_segment.json"


class SegmentError(Exception):
    pass


def _frame_index(src):
    # Index decoded presentation timestamps, not packet count or container duration.
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_frames", "-show_streams", "-show_entries",
                        "frame=best_effort_timestamp:stream=r_frame_rate,time_base,start_time",
                        "-of", "json", str(src)], capture_output=True, text=True, timeout=3600)
    if r.returncode:
        raise SegmentError(f"ffprobe failed: {r.stderr[-300:]}")
    try:
        d = json.loads(r.stdout); stream = d["streams"][0]
        fps, tb = Fraction(stream["r_frame_rate"]), Fraction(stream["time_base"])
        pts = [int(f["best_effort_timestamp"]) for f in d["frames"]]
        # The existing merger assumes CFR and zero video start. Refuse unsupported
        # timelines instead of silently inventing timestamps. Allow bounded mux rounding (at most 5% of one frame).
        if not pts or fps <= 0 or tb <= 0 or pts[0] != 0:
            raise ValueError("requires a nonempty zero-start CFR video")
        step = 1 / (fps * tb)
        if any(b <= a for a, b in zip(pts, pts[1:])) or any(abs(p - i * step) > max(1, step / 20) for i, p in enumerate(pts)):
            raise ValueError("non-CFR or ambiguous presentation timestamps")
    except (KeyError, IndexError, ValueError, ZeroDivisionError) as exc:
        raise SegmentError(f"frame-index unsupported: {exc}") from exc
    return fps, tb, pts


def _probe(src):
    fps, _, pts = _frame_index(src)
    return fps, len(pts)


def plan_segments(nframes, fps, segment_s):
    per = max(2, int(round(segment_s * fps)))
    segs, k, b = [], 0, 0
    while b < nframes:
        g0 = b if k == 0 else b - 1                      # one-frame overlap
        g1 = min(nframes - 1, b + per - 1)
        segs.append({"index": k, "first": g0, "last": g1, "boundary": b})
        b += per; k += 1
    return segs


def seg_key(src_sha, seg, fps, width, no_cv):
    from .worker import WORKER_VERSION
    from .build import ANALYZER_VERSION
    return hash_obj({"src": src_sha, "first": seg["first"], "last": seg["last"], "fps": str(fps), "width": width,
                     "no_cv": bool(no_cv), "worker": WORKER_VERSION, "analyzer": ANALYZER_VERSION, "seg": SEG_VERSION})[:32]


def _run_segment(py, src, d, seg, fps, width, no_cv, tb, pts):
    work = d / "work"
    if work.exists():
        shutil.rmtree(work)
    n = seg["last"] - seg["first"] + 1
    selected = pts[seg["first"]:seg["last"] + 1]
    window = d / "frame_window.json"
    atomic_write_text(window, json.dumps({"time_base": str(tb), "pts": selected}))
    start = float(selected[0] * tb)
    dur = n / float(fps)
    cmd = [py, "-m", "uc.analyze.worker", "--src", str(src), "--out", str(work), "--start", f"{start:.9f}",
           "--duration", f"{dur:.9f}", "--frame-window", str(window.resolve()), "--width", str(width)] + (["--no-cv"] if no_cv else [])
    t0 = time.time()
    r = subprocess.run(cmd, cwd=str(UC), capture_output=True, text=True, timeout=3600, env={**os.environ, "PYTHONPATH": str(UC)})
    if r.returncode:
        raise SegmentError(f"segment {seg['index']} worker failed: {r.stderr[-800:]}")
    shots = json.loads((work / "measurements" / "shots.json").read_text())
    if shots["frames"] != n:
        raise SegmentError(f"segment {seg['index']}: decoded {shots['frames']} frames, expected {n} (frame-exact seek failed)")
    done = {"schema": "uc.segment_done/1", "index": seg["index"], "first": seg["first"], "last": seg["last"],
            "frames": n, "wall_s": round(time.time() - t0, 3), "finished": now_iso()}
    atomic_write_text(d / "done.json", json.dumps(done, indent=1))
    return done


def analyze_segments(src, cache, segment_s=60.0, width=320, no_cv=False, py=None, stop_after=None, log=None):
    src = Path(src).resolve(); cache = Path(cache)
    if not src.is_file():
        raise SegmentError(f"source not found: {src}")
    if not (64 <= width <= 640):
        raise SegmentError("--width must be within 64..640")
    if segment_s < 1:
        raise SegmentError("--segment-s must be >= 1")
    cache.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    src_sha = sha256_file(src)
    fps, tb, pts = _frame_index(src)
    nframes = len(pts)
    segs = plan_segments(nframes, fps, segment_s)
    py = py or sys.executable
    stats = {"hits": 0, "computed": 0, "redone_partial": 0}
    seg_out = []
    for seg in segs:
        key = seg_key(src_sha, seg, fps, width, no_cv)
        d = cache / key
        if (d / "done.json").exists():
            stats["hits"] += 1
        else:
            if d.exists():
                if not (d / MARKER).exists():
                    raise SegmentError(f"{d} exists but was not created by uc analyze-segments (no {MARKER}); refused, nothing deleted")
                stats["redone_partial"] += 1
            else:
                d.mkdir(parents=True)
                (d / MARKER).write_text(json.dumps({"tool": SEG_VERSION, "key": key, "segment": seg, "created": now_iso()}))
            if stop_after is not None and stats["computed"] >= stop_after:
                raise SegmentError(f"stopped after {stop_after} computed segment(s) (simulated interruption)")
            _run_segment(py, src, d, seg, fps, width, no_cv, tb, pts)
            stats["computed"] += 1
        seg_out.append({**seg, "key": key, "dir": d})
    merged = merge(seg_out, fps, nframes)
    merged.update({"schema": "uc.segment_analysis/1", "version": SEG_VERSION, "source_sha256": src_sha,
                   "fps": str(fps), "frames": nframes, "duration_s": round(nframes / float(fps), 3), "segment_s": segment_s,
                   "params": {"width": width, "no_cv": bool(no_cv)}, "cache": stats,
                   "segments": [{k: s[k] for k in ("index", "first", "last", "boundary", "key")} for s in seg_out],
                   "wall_s": round(time.time() - t0, 3)})
    return merged


def _load(d, name):
    p = d / "work" / "measurements" / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else {}


def _median(v):
    v = sorted(v)
    return None if not v else (v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2)


def merge(segs, fps, nframes):
    f = float(fps)
    cuts, pairs, resid, arts, aw = [], {}, [], [], None
    for s in segs:
        g0 = s["first"]
        sh = _load(s["dir"], "shots")
        for c in sh.get("cuts", []):
            g = g0 + c
            if g > s["first"] and all(abs(g - x) > 1 for x in cuts):
                cuts.append(g)
        cam = _load(s["dir"], "camera")
        pr = _load(s["dir"], "probe")
        if pr.get("analysis_size"):
            aw = aw or pr["analysis_size"]
        for i, r in enumerate(cam.get("per_pair", []) or []):
            g = g0 + i + 1                                  # pair (g-1 -> g)
            if g not in pairs:
                pairs[g] = dict(r, segment=s["index"])
        for q in cam.get("residual_motion_sequences", []) or []:
            resid.append({"frames": [g0 + q["frames"][0], g0 + q["frames"][1]], "peak_changed_area": q["peak_changed_area"],
                          "segment": s["index"]})
        tg = _load(s["dir"], "targeted")
        for name, a in (tg.get("artifacts") or {}).items():
            arts.append({"segment": s["index"], "name": name, "path": f"{s['key']}/work/{a['path']}",
                         "global_frames": [g0 + x for x in a["frames"]]})
    cuts.sort()
    bounds = [0] + cuts + [nframes]
    shots = []
    for i in range(len(bounds) - 1):
        a, b = bounds[i], bounds[i + 1] - 1
        touch = sorted({s["index"] for s in segs if not (s["last"] < a or s["boundary"] > b)})
        shots.append({"id": f"S{i + 1:02d}", "frame_start": a, "frame_end": b, "t_start_s": round(a / f, 3),
                      "t_end_s": round((b + 1) / f, 3), "spans_segments": touch,
                      "crosses_boundaries": [s["boundary"] for s in segs if s["index"] and a < s["boundary"] <= b]})
    # stitched camera track
    W = (aw or [320, 180])[0]; H = (aw or [320, 180])[1]
    def pan_of(r):
        if r.get("ok") and r.get("dx") is not None:
            return -r["dx"] / W * 100, -r["dy"] / H * 100, "orb"
        if r.get("pc_resp", 0) > 0.1 and r.get("texture_cells", 0) >= 4:
            return -r["pc_dx"] / W * 100, -r["pc_dy"] / H * 100, "phasecorr"
        return None, None, None
    cam_shots = []
    for s in shots:
        g = [k for k in range(s["frame_start"] + 1, s["frame_end"] + 1) if k in pairs]
        trk = [(k,) + pan_of(pairs[k]) for k in g]
        good = [t for t in trk if t[1] is not None]
        row = {"shot": s["id"], "pairs": len(g), "measured_pairs": len(good), "segments": sorted({pairs[k]["segment"] for k in g})}
        if g and len(good) / len(g) >= 0.5:
            pan = _median([t[1] for t in good]); tilt = _median([t[2] for t in good])
            row.update(pan_pct_w_per_frame=round(pan, 4), tilt_pct_h_per_frame=round(tilt, 4),
                       pan_total_pct_w=round(sum(t[1] for t in good) * len(g) / len(good), 2),
                       track=[[t[0], round(t[1], 4), round(t[2], 4)] for t in good], status="measured")
            cont = []
            for b in s["crosses_boundaries"]:
                pre = [t[1] for t in good if b - 15 <= t[0] < b]; post = [t[1] for t in good if b <= t[0] < b + 15]
                if len(pre) < 3 or len(post) < 3:
                    cont.append({"boundary_frame": b, "continuous": None, "note": "fewer than 3 measured pairs on one side"})
                else:
                    mp, mq = _median(pre), _median(post)
                    tol = max(0.05, 0.25 * abs(pan))
                    cont.append({"boundary_frame": b, "pan_before": round(mp, 4), "pan_after": round(mq, 4),
                                 "continuous": abs(mp - mq) <= tol, "tolerance": round(tol, 4)})
            row["continuity"] = cont
        else:
            row["status"] = "insufficient_features"
        cam_shots.append(row)
    # residual runs joined across boundaries (same shot, gap <= 1 frame)
    resid.sort(key=lambda q: q["frames"][0])
    joined = []
    for q in resid:
        sid = next((s["id"] for s in shots if s["frame_start"] <= q["frames"][0] <= s["frame_end"]), None)
        if joined and joined[-1]["shot"] == sid and q["frames"][0] <= joined[-1]["frames"][1] + 1:
            j = joined[-1]; j["frames"][1] = max(j["frames"][1], q["frames"][1])
            j["peak_changed_area"] = max(j["peak_changed_area"], q["peak_changed_area"]); j["segments"] = sorted(set(j["segments"]) | {q["segment"]})
        else:
            joined.append({"shot": sid, "frames": list(q["frames"]), "peak_changed_area": q["peak_changed_area"], "segments": [q["segment"]]})
    for j in joined:
        j["t_s"] = [round(j["frames"][0] / f, 3), round((j["frames"][1] + 1) / f, 3)]
    return {"cuts": cuts, "shots": shots, "camera": cam_shots, "residual_motion": joined, "artifacts": arts,
            "method": "time segments with a one-frame overlap; per-segment uc.analyze.worker measurements cached by "
                      "source sha + frame range + params + versions; global merge of cuts, shots, stitched camera tracks "
                      "(ORB similarity, phase-correlation fallback) and residual-motion runs"}


def cli(cfg, a):
    from .run import analyzer_python
    res = analyze_segments(a.src, a.cache, a.segment_s, a.width, a.no_cv, py=analyzer_python(cfg),
                           stop_after=a.stop_after)
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1))
    slim = {k: res[k] for k in ("cuts", "frames", "fps", "cache", "wall_s")}
    slim["shots"] = [{k: s[k] for k in ("id", "frame_start", "frame_end", "spans_segments")} for s in res["shots"]]
    slim["camera"] = [{k: c.get(k) for k in ("shot", "pan_pct_w_per_frame", "status", "continuity")} for c in res["camera"]]
    return slim
