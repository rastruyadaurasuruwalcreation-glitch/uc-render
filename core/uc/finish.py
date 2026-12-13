"""Assembly, continuity check, finishing and mastering.
- visual stage: concat verified chunks -> cut-aware seam check -> finishing filters (temporal
  filters run here, on the continuous sequence, never per chunk) -> visual master (lossless).
- master stage: visual master + captions + audio -> delivery file. Caption or audio edits
  re-run only this stage.
Phase A.1: every stage output is probed (media.verify) against the authorized spec BEFORE it is
published; a mismatch records a failed attempt and nothing is published. The master never uses
-shortest: the timeline (video frame count) is authoritative and audio follows an explicit policy."""
import math, re, shutil, time
from pathlib import Path
from .util import run, new_id
from .store import Store, OK_STATES
from . import media


class OutputValidationError(ValueError):
    pass


class AudioPolicyError(ValueError):
    pass


def _concat_list(store, chunk_ids, path):
    lines = []
    for tid in chunk_ids:
        st = store.state(tid, deep=True)
        p = store.output_path(tid)
        if p is None or st not in OK_STATES:
            raise RuntimeError(f"chunk {tid} is not verified (state={st}); cannot assemble")
        lines.append("file '" + str(p.resolve()).replace("\\", "/").replace("'", "'\\''") + "'")
    Path(path).write_text("\n".join(lines) + "\n")


def seam_check(concat_list, render_tasks, store, drop_db=6.0):
    """PSNR of every adjacent frame pair in one pass; inspect only chunk seams inside a shot
    (shot changes are intentional cuts and are skipped)."""
    stats = Path(concat_list).with_suffix(".psnr.txt")
    run(["ffmpeg", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list),
         "-f", "concat", "-safe", "0", "-i", str(concat_list),
         "-lavfi", f"[1:v]trim=start_frame=1,setpts=PTS-STARTPTS[b];[0:v][b]psnr=stats_file='{str(stats).replace(chr(92), '/')}'",
         "-f", "null", "-"])
    vals = []
    for line in stats.read_text().splitlines():
        m = re.search(r"psnr_avg:(\S+)", line)
        vals.append(float("inf") if m.group(1) == "inf" else float(m.group(1)))
    pos, seams = 0, []
    for a, b in zip(render_tasks, render_tasks[1:]):
        pos += len(a["frames"])
        k = pos - 1
        if a["shot"] != b["shot"]:
            continue
        bp = vals[k] if k < len(vals) else None
        nb = [vals[j] for j in (k - 1, k + 1) if 0 <= j < len(vals)]
        ref = min(nb) if nb else None
        flagged = bool(bp is not None and ref is not None and math.isfinite(ref) and bp < ref - drop_db)
        seams.append({"shot": a["shot"], "frame_index": k, "boundary_psnr": bp, "neighbour_min_psnr": ref, "flagged": flagged})
    stats.unlink(missing_ok=True)
    return seams


def _cached_or_clear(store, tid, what, log):
    st = store.state(tid, deep=True)
    if st in ("corrupt", "unverified"):
        store.quarantine(tid, f"state={st} before {what}")
    elif st in OK_STATES:
        log(f"{what} {tid} cached ({st})"); return {"cached": True, "outcome": "cached", "state": st}
    elif st == "flagged":
        log(f"{what} {tid} FLAGGED (duplicate_mismatch unresolved)"); return {"cached": False, "outcome": "flagged"}
    return None


def _validate_or_fail(store, tid, aid, tmp, spec, rec, log, what):
    try:
        actual = media.verify(tmp, spec)
    except ValueError as e:
        store.record_failure(tid, aid, "technical", f"output_validation: {e}", {**rec, "expect": spec})
        tmp.unlink(missing_ok=True)
        log(f"{what} {tid} REJECTED: {e}")
        raise OutputValidationError(str(e))
    return actual


def assemble_visual(manifest, store, plan, log=print):
    v = plan["visual"]; tid = v["task_id"]
    c = _cached_or_clear(store, tid, "visual", log)
    if c:
        return c
    aid = new_id(); sc = store.scratch(aid)
    try:
        lst = sc / "chunks.txt"
        ids = [t["task_id"] for t in plan["render"]]
        _concat_list(store, ids, lst)
        t0 = time.time()
        seams = seam_check(lst, plan["render"], store)
        fin = manifest.finishing
        filters = list(fin.get("temporal_filters", [])) + list(fin.get("filters", []))
        vf = ["-vf", ",".join(filters)] if filters else []
        tmp = sc / "visual.mkv"
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), *vf,
             "-c:v", "ffv1", "-level", "3", "-g", "1", "-pix_fmt", "yuv444p",
             "-fflags", "+bitexact", "-flags:v", "+bitexact", "-map_metadata", "-1", str(tmp)])
        rec = {"stage": "visual", "chunks": ids, "seams": seams, "seams_flagged": sum(s["flagged"] for s in seams),
               "finishing": fin}
        rec["media"] = _validate_or_fail(store, tid, aid, tmp, v["expect"], rec, log, "visual")
        rec["assemble_s"] = round(time.time() - t0, 2)
        rec = store.publish(tid, aid, tmp, rec)
    finally:
        shutil.rmtree(sc, ignore_errors=True)
    log(f"visual {tid} -> {rec['outcome']} ({rec['frames']} frames, seams flagged {rec['seams_flagged']})")
    return rec


def audio_plan(audio_path, spec, policy, tolerance):
    """Decide how the given audio maps onto the fixed timeline. Never changes the video.
    require_exact: |audio - timeline| <= tolerance, else refuse.
    pad_silence:   shorter -> pad with silence; longer than tolerance -> refuse.
    trim_audio:    longer -> trim; shorter than tolerance -> refuse.
    pad_or_trim:   pad or trim as needed (candidate policy)."""
    dur = spec["frames"] / float(media.Fraction(spec["fps"]))
    p = media.probe(audio_path)
    ast = next((s for s in p.get("streams", []) if s.get("codec_type") == "audio"), None)
    if ast is None:
        raise AudioPolicyError(f"required audio stream missing in {Path(audio_path).name}")
    ad = media._dur(ast, p.get("format", {}))
    short, long_ = ad < dur - tolerance, ad > dur + tolerance
    if short and policy in ("require_exact", "trim_audio"):
        raise AudioPolicyError(f"audio shorter than visual timeline ({ad:.3f}s < {dur:.3f}s, tolerance {tolerance}s, "
                               f"policy {policy}); authorize silence padding or retime")
    if long_ and policy in ("require_exact", "pad_silence"):
        raise AudioPolicyError(f"audio exceeds visual timeline ({ad:.3f}s > {dur:.3f}s, tolerance {tolerance}s, "
                               f"policy {policy}); authorize trim or retime")
    return {"policy": policy, "tolerance_s": tolerance, "input_duration": ad, "timeline_duration": dur,
            "padding_seconds": round(max(0.0, dur - ad), 6), "trim_seconds": round(max(0.0, ad - dur), 6)}


def master(manifest, store, plan, log=print):
    mt = plan["master"]; tid = mt["task_id"]
    c = _cached_or_clear(store, tid, "master", log)
    if c:
        return c
    vtid = plan["visual"]["task_id"]
    if store.state(vtid, deep=True) not in OK_STATES:
        raise RuntimeError(f"visual {vtid} is not verified; cannot master")
    vis = store.output_path(vtid)
    spec = mt["expect"]
    aid = new_id(); sc = store.scratch(aid)
    d = manifest.m.get("delivery", {"crf": 18, "preset": "medium"})
    rec = {"stage": "master", "visual": vtid, "captions": bool(mt["captions"]), "audio": bool(mt["audio"]), "delivery": d}
    try:
        adj = None
        if mt["audio"]:
            a = mt["audio_spec"]
            try:
                adj = audio_plan(mt["audio"], spec, a["policy"], a["tolerance_s"])
            except AudioPolicyError as e:
                store.record_failure(tid, aid, "technical", f"audio_policy: {e}", rec)
                log(f"master {tid} REFUSED: {e}")
                raise
        rec["audio_adjustment"] = adj
        tmp = sc / "master.mp4"
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(vis)]
        maps = ["-map", "0:v:0"]
        n = 1
        if mt["audio"]:
            cmd += ["-i", mt["audio"]]; maps += ["-map", f"{n}:a:0"]; n += 1
        if mt["captions"]:
            cmd += ["-i", mt["captions"]]; maps += ["-map", f"{n}:s:0"]; n += 1
        cmd += maps + ["-frames:v", str(spec["frames"]),
                       "-c:v", "libx264", "-crf", str(d.get("crf", 18)), "-preset", d.get("preset", "medium"),
                       "-pix_fmt", "yuv420p", "-threads", "1", "-flags:v", "+bitexact", "-fflags", "+bitexact",
                       "-map_metadata", "-1"]
        if mt["audio"]:
            # timeline is authoritative: pad (silence) then cut audio to exactly the video duration
            cmd += ["-c:a", "aac", "-b:a", "192k", "-af", f"apad,atrim=duration={adj['timeline_duration']:.9f}"]
        if mt["captions"]:
            cmd += ["-c:s", "mov_text"]
        run(cmd + [str(tmp)])
        rec["media"] = _validate_or_fail(store, tid, aid, tmp, spec, rec, log, "master")
        rec = store.publish(tid, aid, tmp, rec)
    finally:
        shutil.rmtree(sc, ignore_errors=True)
    log(f"master {tid} -> {rec['outcome']}")
    return rec
