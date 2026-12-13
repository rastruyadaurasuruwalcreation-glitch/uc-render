"""Targeted semantic interpretation layer (Phase B2).

The analyzer MEASURES; it does not understand what is on screen. This layer turns understanding into a
structured, schema-validated record made by a person or an agent who actually LOOKED at a small, deliberate
selection of images (never every frame, and nothing is sent anywhere by this tool).

    uc semantic select   --profile-dir PROFILE_VERSION_DIR --src SOURCE --out DIR [--max-strips 8]
        -> DIR/images/*.jpg   per shot: a key-frame triptych (first / middle / last frame);
                              per high-residual-motion moment: a short motion strip (8 consecutive-ish frames)
           DIR/selection.json every image with id, kind, shot, the global frame of each tile, sha256
           DIR/semantic_observations.json   the SLOT FILE: one record per shot, every field `unknown`
    uc semantic validate --file DIR/semantic_observations.json

Slot file (uc.semantic_observations/1): per shot, FIELDS below, each
    {"status": "observed" | "inferred" | "unknown", "value": str|null, "pointers": [{"image": id, "tile": k}], "reason": str|null}
  observed  value + >= 1 pointer to a selected image the observer listed in `viewed_images` (tile within range)
  inferred  value + a reason (pointers optional: what it was inferred from)
  unknown   value null; a reason is recommended (what would be needed)
`viewed_images` must list the image ids actually viewed; `observer` names who looked. Pointers resolve to global
frames through selection.json, whose sha256 is pinned in the slot file (images are re-hashed on validate)."""
import json, subprocess
from pathlib import Path
from ..util import sha256_file, hash_obj, now_iso

SCHEMA = "uc.semantic_observations/1"
FIELDS = ("subject_identity", "independent_motion", "articulation", "deformation", "materials", "lighting", "camera",
          "interactions", "storytelling", "sound")
FIELD_HELP = {
    "subject_identity": "what the main subject(s) are (objects, characters, UI, text)",
    "independent_motion": "what moves on its own (not explained by the camera): which subject, direction, timing",
    "articulation": "jointed / part-wise motion of a subject (limbs, hinges, segments)",
    "deformation": "non-rigid change of shape (bend, stretch, split, melt, grow)",
    "materials": "surface look (emissive, glossy, translucent, matte, textured)",
    "lighting": "light sources, key/fill, pools, glows, falloff, colour of light",
    "camera": "camera move as SEEN (dolly, orbit, pan, push-in) - cross-check with the measured track",
    "interactions": "subjects affecting each other or the environment (contact, slotting, collisions, occlusion)",
    "storytelling": "what the shot communicates in the sequence",
    "sound": "only from audio measurements or listening; frames alone give unknown",
}
KEY_W, STRIP_W = 400, 320


class SemanticError(Exception):
    pass


def _ff(*a):
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *a], capture_output=True, text=True)
    if r.returncode:
        raise SemanticError(f"ffmpeg failed: {r.stderr[-400:]}")


def _decode_frames(src, start, dur, frames, width, tmp):
    """ONE decode with the analyzer worker's own input options (-ss START -t DUR before -i, rawvideo output), so frame
    indices are the worker's time-based indices (frame k at t = k / fps from the segment start; a stream whose first
    timestamp is > 0 gets a leading duplicate). Selecting by decode order (`select=eq(n,k)`) would be off by one there."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(src)],
                       capture_output=True, text=True)
    st = json.loads(r.stdout)["streams"][0]
    w = width - width % 2; h = int(round(w * st["height"] / st["width"] / 2)) * 2
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src), "-an",
                          "-vf", f"scale={w}:{h}:flags=area,format=rgb24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    want, got, k, sz = set(frames), {}, 0, w * h * 3
    while True:
        buf = p.stdout.read(sz)
        if len(buf) < sz:
            break
        if k in want:
            f = Path(tmp) / f"f{k:05d}.ppm"; f.write_bytes(b"P6 %d %d 255\n" % (w, h) + buf); got[k] = f
        k += 1
    p.wait()
    if set(got) != want:
        raise SemanticError(f"frames not decoded: {sorted(want - set(got))[:6]}")
    return got


def _tile(ppms, frames, out, tile_w, cols):
    lst = Path(out).with_suffix(".txt")
    lst.write_text("".join(f"file '{ppms[f]}'\n" for f in frames))
    n = len(frames); rows = (n + cols - 1) // cols
    _ff("-f", "concat", "-safe", "0", "-i", str(lst), "-vf", f"scale={tile_w}:-2,tile={cols}x{rows}:padding=2", "-frames:v", "1",
        "-q:v", "3", str(out))
    lst.unlink()


def select(profile_dir, src, out, max_strips=8):
    pd = Path(profile_dir); out = Path(out); src = Path(src)
    prof = json.loads((pd / "profile.json").read_text()) if (pd / "profile.json").exists() else {}
    want_sha = (prof.get("source") or {}).get("sha256")
    got_sha = sha256_file(src)
    if want_sha and want_sha != got_sha:
        raise SemanticError("source sha256 differs from the profile's source")
    if out.exists() and any(out.iterdir()):
        raise SemanticError(f"{out} exists and is not empty (refused; nothing deleted)")
    (out / "images").mkdir(parents=True, exist_ok=True)
    shots = json.loads((pd / "measurements" / "shots.json").read_text())["shots"]
    cam = json.loads((pd / "measurements" / "camera.json").read_text()) if (pd / "measurements" / "camera.json").exists() else {}
    fps = float(json.loads((pd / "measurements" / "probe.json").read_text())["fps"])
    pairs = cam.get("per_pair") or []
    probe = json.loads((pd / "measurements" / "probe.json").read_text())
    seg_start, seg_dur = probe["segment"]["start_s"], probe["segment"]["duration_s"]
    items = []
    tmp = out / "_tmp"; tmp.mkdir()
    for s in shots:
        a, b = s["frame_start"], s["frame_end"]
        fr = sorted({a, (a + b) // 2, b})
        items.append({"id": f"key_{s['id']}", "kind": "keyframes", "shot": s["id"], "frames": fr,
                      "t_s": [round(f / fps, 3) for f in fr], "path": f"images/key_{s['id']}.jpg"})
    # motion strips at high residual (non-camera) motion: per shot, the 16-frame window with the highest mean residual
    cands = []
    for s in shots:
        a, b = s["frame_start"], s["frame_end"]
        vals = []
        for i in range(a, b):
            if i < len(pairs):
                r = pairs[i]
                v = r.get("res_changed") if r.get("ok") else r.get("raw_changed")
                vals.append((i + 1, v or 0.0))
        if len(vals) < 8:
            continue
        win = min(16, len(vals))
        taken = []
        for _ in range(2 if (b - a) > 150 else 1):        # long shots get a second, non-overlapping window
            opts = [k for k in range(len(vals) - win + 1) if all(abs(k - t) >= 2 * win for t in taken)]
            if not opts:
                break
            best = max(opts, key=lambda k: sum(v for _, v in vals[k:k + win]))
            taken.append(best)
            seg = vals[best:best + win]
            cands.append((sum(v for _, v in seg) / win, s["id"], seg[0][0] - 1, seg[-1][0]))
    for score, sid, f0, f1 in sorted(cands, reverse=True)[:max_strips]:
        fr = sorted({f0 + round(k * (f1 - f0) / 7) for k in range(8)})
        items.append({"id": f"strip_{sid}_{f0:05d}", "kind": "motion_strip", "shot": sid, "frames": fr, "t_s": [round(f / fps, 3) for f in fr],
                      "mean_residual_changed_area": round(score, 5), "path": f"images/strip_{sid}_{f0:05d}.jpg"})
    ppms = _decode_frames(src, seg_start, seg_dur, sorted({f for i in items for f in i["frames"]}), KEY_W, tmp)
    for i in items:
        p = out / i["path"]
        _tile(ppms, i["frames"], p, KEY_W if i["kind"] == "keyframes" else STRIP_W, 3 if i["kind"] == "keyframes" else 4)
        i["sha256"] = sha256_file(p)
    for f in ppms.values():
        f.unlink()
    tmp.rmdir()
    sel = {"schema": "uc.semantic_selection/1", "source_sha256": got_sha, "fps": fps,
           "profile": f"{prof.get('profile_id')}@v{prof.get('version')}" if prof else None,
           "items": items, "tile_order": "row-major, left to right; tile k shows frames[k]",
           "frame_index": "analyzer worker convention: frame k is at t = k / fps from the segment start (same decode options)",
           "method": f"per shot a {KEY_W}px key-frame triptych (first/middle/last); per shot the 16-frame window (two non-overlapping windows for shots > 150 frames) with the highest mean "
                     f"residual changed-area (camera-compensated where the camera fit holds) as an 8-frame {STRIP_W}px strip; top {max_strips} strips"}
    (out / "selection.json").write_text(json.dumps(sel, indent=1))
    slot = {"schema": SCHEMA, "profile": sel["profile"], "source_sha256": got_sha,
            "selection_sha256": sha256_file(out / "selection.json"), "observer": "", "viewed_images": [], "created": now_iso(),
            "field_help": FIELD_HELP,
            "shots": [{"shot": s["id"], "frames": [s["frame_start"], s["frame_end"]],
                       "fields": {f: {"status": "unknown", "value": None, "pointers": [], "reason": None} for f in FIELDS}}
                      for s in shots]}
    (out / "semantic_observations.json").write_text(json.dumps(slot, indent=1))
    return {"selection": str(out / "selection.json"), "slot_file": str(out / "semantic_observations.json"),
            "images": len(items), "keyframe_triptychs": sum(i["kind"] == "keyframes" for i in items),
            "motion_strips": sum(i["kind"] == "motion_strip" for i in items)}


def validate(path, require_filled=False):
    """Returns (errors, summary). Images are re-hashed; pointers must hit viewed, selected images and valid tiles."""
    p = Path(path); d = p.parent
    errs = []
    try:
        o = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        return [f"unreadable: {e}"], {}
    if o.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA}")
    selp = d / "selection.json"
    if not selp.exists():
        return errs + ["selection.json missing next to the slot file"], {}
    if sha256_file(selp) != o.get("selection_sha256"):
        errs.append("selection.json changed after the slot file was made (sha256 differs)")
    sel = json.loads(selp.read_text())
    items = {i["id"]: i for i in sel["items"]}
    for i in sel["items"]:
        f = d / i["path"]
        if not f.is_file() or sha256_file(f) != i["sha256"]:
            errs.append(f"selected image {i['id']} missing or modified")
    if o.get("source_sha256") != sel.get("source_sha256"):
        errs.append("slot file and selection are for different sources")
    viewed = set(o.get("viewed_images") or [])
    if viewed - set(items):
        errs.append(f"viewed_images names images not in the selection: {sorted(viewed - set(items))}")
    if not isinstance(o.get("observer"), str):
        errs.append("observer must be a string")
    shots = o.get("shots") or []
    counts = {"observed": 0, "inferred": 0, "unknown": 0}
    sel_shots = {i["shot"] for i in sel["items"]}
    seen = set()
    for s in shots:
        sid = s.get("shot"); seen.add(sid)
        fl = s.get("fields") or {}
        miss = [f for f in FIELDS if f not in fl]
        extra = [f for f in fl if f not in FIELDS]
        if miss or extra:
            errs.append(f"{sid}: fields missing {miss} / unknown {extra}")
        for f in FIELDS:
            v = fl.get(f)
            if not isinstance(v, dict):
                continue
            w = f"{sid}.{f}"
            st = v.get("status")
            if st not in counts:
                errs.append(f"{w}: status must be observed|inferred|unknown"); continue
            counts[st] += 1
            ptrs = v.get("pointers") or []
            for q in ptrs:
                it = items.get(q.get("image"))
                if it is None:
                    errs.append(f"{w}: pointer to {q.get('image')!r}, not a selected image")
                elif q.get("image") not in viewed:
                    errs.append(f"{w}: pointer to {q['image']} which is not in viewed_images")
                elif not (isinstance(q.get("tile"), int) and 0 <= q["tile"] < len(it["frames"])):
                    errs.append(f"{w}: tile {q.get('tile')} out of range for {q['image']}")
                elif it["shot"] != sid and not q.get("cross_shot_ok"):
                    errs.append(f"{w}: pointer to an image of shot {it['shot']} (set cross_shot_ok with a reason)")
            if st == "observed":
                if not (isinstance(v.get("value"), str) and v["value"].strip()):
                    errs.append(f"{w}: observed needs a value")
                if not ptrs:
                    errs.append(f"{w}: observed needs >= 1 frame/contact-sheet pointer")
                if f == "sound":
                    errs.append(f"{w}: sound cannot be observed from frames (use inferred with a reason, or unknown)")
            elif st == "inferred":
                if not (isinstance(v.get("value"), str) and v["value"].strip()):
                    errs.append(f"{w}: inferred needs a value")
                if not (isinstance(v.get("reason"), str) and len(v["reason"].strip()) >= 8):
                    errs.append(f"{w}: inferred needs a reason")
            elif v.get("value") not in (None, ""):
                errs.append(f"{w}: unknown must not carry a value")
    if sel_shots - seen:
        errs.append(f"shots missing from the slot file: {sorted(sel_shots - seen)}")
    if require_filled:
        if not o.get("observer"):
            errs.append("observer is empty")
        if not viewed:
            errs.append("viewed_images is empty: nothing was looked at")
        if counts["observed"] == 0:
            errs.append("no field is observed")
    return errs, {"shots": len(shots), "fields": counts, "viewed_images": len(viewed), "selected_images": len(items)}


def cli(cfg, a):
    if a.action == "select":
        if not (a.profile_dir and a.out and a.src):
            raise SemanticError("select needs --profile-dir, --src and --out")
        return select(a.profile_dir, a.src, a.out, a.max_strips)
    errs, summ = validate(a.file, require_filled=True)
    return {"valid": not errs, "errors": errs[:40], "summary": summ}
