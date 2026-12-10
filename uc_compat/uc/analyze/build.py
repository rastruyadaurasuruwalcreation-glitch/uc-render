"""Turn analyzer measurements (worker staging dir) into a reference profile (uc.reference_profile/1.1).

Evidence levels written by the analyzer itself:
  measured  a number from a deterministic measurement, with its method and a pointer into a measurement artifact;
  inferred  a rule applied to measurements (e.g. "camera motion => needs a renderer that can move a camera"),
            always citing the measurements it rests on;
  unknown   what the analyzer cannot measure (what moves, materials, physics, words, music identity ...).
The analyzer never writes `observed`: that needs someone to look at a frame. Semantic judgements from a
person or an agent come in through an annotations file, each with frame/contact-sheet pointers and `by`.
Mandatory requirements are only the ones the measurements support directly (camera motion per shot, output
frame rate/aspect, a soundtrack). Everything interpretive is advisory (mandatory=false) until the user
confirms it in an annotation."""
import json
from pathlib import Path
from ..util import sha256_file, now_iso

ANALYZER_VERSION = "uc.analyze/1.0.0"
SECTIONS = ("motion_articulation", "camera", "lighting_materials", "geometry_composition", "physics_interactions",
            "timing_transitions_pacing", "typography_design", "narration_sound_music")


def _load(st, name):
    p = Path(st) / "measurements" / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def collect_artifacts(st):
    st = Path(st); arts = []
    tg = _load(st, "targeted") or {}
    built = tg.get("artifacts", {})
    for p in sorted((st / "measurements").glob("*.json")):
        meth = json.loads(p.read_text()).get("method", "")
        arts.append({"id": f"m_{p.stem}", "path": f"measurements/{p.name}", "kind": "measurement", "method": str(meth)[:400]})
    if (st / "run.json").exists():
        arts.append({"id": "runtime", "path": "run.json", "kind": "runtime", "method": "worker stage wall times + peak RSS"})
    for name, b in sorted(built.items()):
        arts.append({"id": name, "path": b["path"], "kind": "contact_sheet" if name.startswith("sheet_") else "frame_sequence",
                     "frames": b["frames"], "method": "ffmpeg xstack of decoded frames (256 px tiles)"})
    for rel, f in sorted(tg.get("kept_frames", {}).items()):
        arts.append({"id": f"frame_{f:05d}", "path": rel, "kind": "frame", "frames": [f], "method": "decoded frame, max 640 px wide"})
    if (st / "annotations" / "annotations.json").exists():
        arts.append({"id": "annotations", "path": "annotations/annotations.json", "kind": "annotation",
                     "method": "semantic labels by a person/agent with frame pointers"})
    for a in arts:
        a["sha256"] = sha256_file(st / a["path"])
    return arts


def _meas(i, statement, value, method, ref, pointer, unit=None, extra=None, conf=None):
    o = {"id": i, "statement": statement, "evidence_level": "measured", "value": value, "method": method,
         "sources": [{"kind": "measurement", "ref": ref, "pointer": pointer}] + (extra or []), "by": "analyzer"}
    if unit:
        o["unit"] = unit
    if conf is not None:
        o["confidence"] = conf
    return o


def _inf(i, statement, sources, conf, value=None):
    o = {"id": i, "statement": statement, "evidence_level": "inferred", "sources": sources, "confidence": conf, "by": "analyzer"}
    if value is not None:
        o["value"] = value
    return o


def _unk(i, statement):
    return {"id": i, "statement": statement, "evidence_level": "unknown", "sources": [], "by": "analyzer"}


def build_profile(st, niche_id, profile_id, version, label, registry, source_sha=None, source_kind="video",
                  synthetic=False, rights_note=None, annotations=None):
    st = Path(st)
    probe, shots_m, cam, look, tg, aud, frames = (_load(st, n) for n in ("probe", "shots", "camera", "look", "targeted", "audio", "frames"))
    run = json.loads((st / "run.json").read_text())
    fps = probe["fps"]; n = shots_m["frames"]
    arts = collect_artifacts(st)
    art_ids = {a["id"] for a in arts}
    P = {s: [] for s in SECTIONS}
    unknowns, reqs, cands = [], [], []
    shots = []
    for i, s in enumerate(shots_m["shots"]):
        sid = s["id"]
        obs = [_meas(f"dur_{sid}", f"shot {sid} lasts {s['t_end_s'] - s['t_start_s']:.3f}s ({s['frame_end'] - s['frame_start'] + 1} frames)",
                     round(s["t_end_s"] - s["t_start_s"], 4), "frame count / fps between confirmed cuts", "m_shots", f"/shots/{i}", "s")]
        shots.append({"id": sid, "t_start_s": s["t_start_s"], "t_end_s": min(s["t_end_s"], round(n / fps, 4)),
                      "frame_start": s["frame_start"], "frame_end": s["frame_end"], "cut_in": s["cut_in"], "observations": obs})
    # ---- timing / transitions / pacing
    durs = [s["t_end_s"] - s["t_start_s"] for s in shots]
    P["timing_transitions_pacing"] += [
        _meas("cuts", f"{len(shots_m['cuts'])} hard cuts at frames {shots_m['cuts']}", shots_m["cuts"], shots_m["method"], "m_shots", "/cuts", "frame"),
        _meas("asl", f"average shot length {sum(durs) / len(durs):.2f}s, median {sorted(durs)[len(durs) // 2]:.2f}s, "
                     f"{60 * len(shots_m['cuts']) / (n / fps):.1f} cuts/min", {"mean_s": round(sum(durs) / len(durs), 3),
                     "median_s": round(sorted(durs)[len(durs) // 2], 3), "cuts_per_min": round(60 * len(shots_m["cuts"]) / (n / fps), 2)},
              "from confirmed cuts", "m_shots", "/shots", "s")]
    if shots_m.get("cut_kinds"):
        P["timing_transitions_pacing"].append(_meas("cut_kinds", "cut kinds: " + ", ".join(f"{k}={v['kind']}" for k, v in sorted(shots_m["cut_kinds"].items(), key=lambda x: int(x[0]))),
                                                    shots_m["cut_kinds"], shots_m["cut_kind_method"], "m_shots", "/cut_kinds"))
        P["timing_transitions_pacing"].append(_meas("content_fps", f"new content arrives at ~{shots_m['content_fps']} fps (file {round(fps, 3)} fps)",
                                                    shots_m["content_fps"], "repeated-frame ratio over moving stretches", "m_shots", "/content_fps", "fps"))
    if shots_m["black_runs"]:
        P["timing_transitions_pacing"].append(_meas("black_runs", f"{len(shots_m['black_runs'])} near-black runs (mean luma < 18); "
                                                    "fade ramps flagged per run", shots_m["black_runs"], "per-frame mean luma", "m_shots", "/black_runs"))
    weak = [c for c in shots_m["candidates"] if not c["confirmed"]]
    if weak:
        P["timing_transitions_pacing"].append(_meas("change_spikes", f"{len(weak)} short luma-change spikes that are not cuts "
                                                    f"(flashes, fast motion or graphics) at frames {[c['frame'] for c in weak]}",
                                                    [c["frame"] for c in weak], "local YDIF spike without cut confirmation", "m_shots", "/candidates"))
    unknowns.append({"item": "dissolves, wipes and other gradual transitions", "kind": "unsupported",
                     "reason": "a gradual transition is only flagged when its high-difference span (>= 3 frames) passes the cut "
                               "detector; slow dissolves and wipes are missed"})
    # ---- camera
    if cam and cam.get("available"):
        for k, c in enumerate(cam["per_shot"]):
            sid = c["shot"]
            if c.get("status") not in ("measured", "measured_translation_only"):
                P["camera"].append(_unk(f"cam_{sid}", f"global camera for shot {sid} not measurable ({c.get('status')}: {c.get('note', '')})"))
                continue
            stmt = (("(translation only) " if c["status"] != "measured" else "") + f"shot {sid}: global camera {c['classification']} - pan {c['pan_total_pct_w']}% of width, tilt {c['tilt_total_pct_h']}% "
                    f"of height, zoom x{c['zoom_factor_total']}, roll {c['roll_total_deg']} deg over the shot; residual after camera "
                    f"{c.get('mean_residual_after_camera', 'n/a')} vs raw {c['mean_raw_diff']} (mean abs luma diff)")
            P["camera"].append(_meas(f"cam_{sid}", stmt, {k2: c.get(k2) for k2 in ("classification", "pan_total_pct_w", "tilt_total_pct_h",
                                     "zoom_factor_total", "roll_total_deg", "mean_raw_diff", "mean_residual_after_camera",
                                     "camera_explained_fraction", "fit_coverage", "status")}, cam["method"][:300], "m_camera", f"/per_shot/{k}",
                                     extra=[{"kind": "shot", "ref": sid}],
                                     conf=round(min(0.9, c.get("phasecorr_coverage") or c["fit_coverage"]) * (0.7 if c["status"] != "measured" else 1), 2)))
            moving = any(v for v in c["moving"].values())
            if moving:
                ef = c.get("camera_explained_fraction")
                if c["status"] != "measured":
                    ef = None
                reqs.append({"id": f"req_camera_{sid}", "statement": f"shot {sid} needs a camera move ({c['classification']}); a static frame does not reproduce it",
                             "mandatory": True, "evidence_level": "inferred", "scope": "shot", "reference_shots": [sid],
                             "required_capabilities": ["camera_motion"], "confidence": 0.8, "by": "analyzer",
                             "sources": [{"kind": "measurement", "ref": "m_camera", "pointer": f"/per_shot/{k}"}, {"kind": "shot", "ref": sid}]})
                if ef is not None and ef < 0.75 and (c.get("mean_residual_after_camera") or 0) > 1.0:
                    reqs.append({"id": f"req_depth_{sid}", "statement": f"shot {sid}: motion is not explained by a flat 2D camera "
                                 f"(camera explains {ef:.0%}); parallax or moving objects suggest a 3D scene", "mandatory": False,
                                 "evidence_level": "inferred", "scope": "shot", "reference_shots": [sid], "required_capabilities": ["webgl3d"],
                                 "confidence": 0.5, "by": "analyzer",
                                 "sources": [{"kind": "measurement", "ref": "m_camera", "pointer": f"/per_shot/{k}"}]})
        for j, q in enumerate(cam["residual_motion_sequences"]):
            src = [{"kind": "measurement", "ref": "m_camera", "pointer": f"/residual_motion_sequences/{j}"},
                   {"kind": "time_range", "ref": q["shot"], "t_start_s": q["t_s"][0], "t_end_s": min(q["t_s"][1], round(n / fps, 4))}]
            P["motion_articulation"].append(_meas(f"motion_{j + 1:02d}", f"non-camera (residual) motion in {q['shot']} frames {q['frames'][0]}-{q['frames'][1]} "
                                                  f"(peak changed area {q['peak_changed_area']:.2%}"
                                                  + ("" if q["camera_compensated"] else ", camera not compensated") + "); what moves is not classified",
                                                  {k2: q[k2] for k2 in ("frames", "peak_changed_area", "mean_changed_area", "camera_compensated")},
                                                  "changed-area fraction after compensating the fitted similarity camera, above the shot's threshold",
                                                  "m_camera", f"/residual_motion_sequences/{j}", extra=src[1:]))
        P["motion_articulation"].append(_unk("articulation_slots", "articulation, deformation and interactions inside the residual-motion "
                                             "sequences are not classified; selected sequences have frame strips for review"))
        unknowns.append({"item": "parallax vs object motion", "kind": "unsupported",
                         "reason": "a per-pair similarity model puts both into the residual; no depth or segmentation model is used"})
    else:
        P["camera"].append(_unk("cam_all", "global camera motion not measured: " + ((cam or {}).get("reason") or "camera stage missing")))
        P["motion_articulation"].append(_unk("motion_all", "residual/object motion not measured (needs the OpenCV camera stage)"))
        unknowns.append({"item": "camera motion", "kind": "unknown", "reason": (cam or {}).get("reason", "not run")})
    for j, (name, b) in enumerate(sorted((tg or {}).get("artifacts", {}).items())):
        if name.startswith("seq_"):
            P["motion_articulation"].append(_inf(f"seqstrip_{j:02d}", f"frame strip {name} selected for detailed review (largest residual motion)",
                                                 [{"kind": "artifact", "ref": name}], 0.9))
    P["physics_interactions"].append(_unk("physics", "physical behaviour (contact, gravity, collisions) is not measured"))
    # ---- lighting / materials / composition
    for k, L in enumerate(look["per_shot"]):
        sid = L["shot"]
        P["lighting_materials"].append(_meas(f"light_{sid}", f"shot {sid}: mean luma {L['mean_luma']}, p5-p95 {L['p5_luma']}-{L['p95_luma']}, "
                                             f"highlight clip {L['highlight_clip_pct']}%, crush {L['shadow_crush_pct']}%, saturation {L['mean_saturation']}, "
                                             f"warm-cool {L['warm_minus_cool']}, palette {[p['rgb_bin_centre'] for p in L['palette_top5']]}",
                                             {k2: L[k2] for k2 in ("mean_luma", "p5_luma", "p95_luma", "contrast_p95_p5", "highlight_clip_pct",
                                              "shadow_crush_pct", "mean_saturation", "warm_minus_cool", "palette_top5")},
                                             "per-frame statistics averaged over the shot (see m_look.method)", "m_look", f"/per_shot/{k}"))
        cm = L["composition_mid_frame"]
        P["geometry_composition"].append(_meas(f"comp_{sid}", f"shot {sid} mid frame {cm['frame']}: luma centroid {cm['luma_centroid']}, "
                                               f"letterbox rows {cm['letterbox_rows_pct']}%, left-right asymmetry {cm['lr_asymmetry']}",
                                               cm, "3x3 edge energy, luma centroid, dark border rows on a thumbnail", "m_look",
                                               f"/per_shot/{k}/composition_mid_frame"))
        r = L.get("sharpness_centre_over_border")
        if r is not None and (r > 3 or r < 0.33):
            P["geometry_composition"].append(_inf(f"focus_{sid}", f"shot {sid}: sharpness centre/border ratio {r} suggests "
                                                  + ("a shallow depth of field or a centre subject on a soft background" if r > 3 else "a soft centre against detailed edges"),
                                                  [{"kind": "measurement", "ref": "m_look", "pointer": f"/per_shot/{k}/sharpness_centre_over_border"}], 0.4, r))
    unknowns.append({"item": "materials (roughness, metalness, translucency)", "kind": "unsupported", "reason": "no material estimation; palette and luma only"})
    # ---- typography
    tr = (tg or {}).get("text_regions") or {}
    if tr:
        for sid, t in sorted(tr.items()):
            P["typography_design"].append(_meas(f"text_{sid}", f"shot {sid} frame {t['frame']}: {t['text_like_regions']} text-like regions",
                                                t, "morphological gradient text-region heuristic (no OCR)", "m_targeted", f"/text_regions/{sid}"))
        withtext = [s for s, t in tr.items() if t["text_like_regions"] >= 2]
        if withtext:
            reqs.append({"id": "req_text", "statement": f"on-screen text-like regions in {sorted(withtext)}; text rendering may be needed",
                         "mandatory": False, "evidence_level": "inferred", "scope": "shot", "reference_shots": sorted(withtext),
                         "required_capabilities": ["text_render"], "confidence": 0.3, "by": "analyzer",
                         "sources": [{"kind": "measurement", "ref": "m_targeted", "pointer": "/text_regions"}]})
        unknowns.append({"item": "text content, fonts and rotated/small text", "kind": "unsupported",
                         "reason": "no OCR; the region heuristic misses rotated and very small text and can fire on texture"})
    else:
        P["typography_design"].append(_unk("text_all", "typography not measured (needs the OpenCV path)"))
    # ---- sound
    if aud and aud.get("available"):
        P["narration_sound_music"].append(_meas("loudness", f"integrated {aud['loudness']['integrated_lufs']} LUFS, LRA {aud['loudness']['lra_lu']} LU, "
                                                f"true peak {aud['loudness']['true_peak_dbfs']} dBFS", aud["loudness"], "ffmpeg ebur128 peak=true", "m_audio", "/loudness"))
        P["narration_sound_music"].append(_meas("silence", f"{len(aud['silences_s'])} silences (< -45 dB, >= 0.25 s): {aud['silences_s']}",
                                                aud["silences_s"], "ffmpeg silencedetect", "m_audio", "/silences_s", "s"))
        P["narration_sound_music"].append(_meas("onsets", f"{len(aud['onsets_s'])} energy onsets ({aud['onset_rate_per_s']}/s)", aud["onsets_s"],
                                                "20 ms RMS envelope rise rule", "m_audio", "/onsets_s", "s"))
        sp = aud.get("spectral")
        if sp:
            doms = [d for d in sp["dominant_hz_per_0_5s"] if d]
            mod = sp.get("envelope_modulation_2_8hz_fraction")
            P["narration_sound_music"].append(_meas("spectrum", f"spectral flatness {sp['mean_spectral_flatness']}, envelope 2-8 Hz modulation fraction {mod}, "
                                                    f"dominant frequency median {sorted(doms)[len(doms) // 2] if doms else None} Hz", sp, sp["method"], "m_audio", "/spectral"))
            if sp["mean_spectral_flatness"] is not None and sp["mean_spectral_flatness"] < 0.05 and len(set(round(d / 10) for d in doms)) <= 2:
                P["narration_sound_music"].append(_inf("tonal", "a steady pure tone dominates (very low flatness, one dominant frequency)",
                                                       [{"kind": "measurement", "ref": "m_audio", "pointer": "/spectral"}], 0.7))
            elif mod is not None and mod > 0.35:
                P["narration_sound_music"].append(_inf("speechlike", "syllable-rate loudness modulation suggests speech (narration) is present; "
                                                       "music may be mixed under it", [{"kind": "measurement", "ref": "m_audio", "pointer": "/spectral"}], 0.35))
        unknowns.append({"item": "speech words, voice identity, music identity", "kind": "unsupported",
                         "reason": "no transcription or music recognition; only loudness, silence, onsets and a coarse spectrum"})
        active = (aud["rms_envelope_db_20ms_summary"] or {}).get("p90", -99) > -45
        if active:
            reqs.append({"id": "req_soundtrack", "statement": "the reference has an audible soundtrack; the project needs its own required audio track "
                         "(the reference audio itself is not licensed for reuse)", "mandatory": True, "evidence_level": "inferred", "scope": "project",
                         "required_capabilities": [], "project_constraints": [{"kind": "audio_track"}], "confidence": 0.8, "by": "analyzer",
                         "sources": [{"kind": "measurement", "ref": "m_audio", "pointer": "/rms_envelope_db_20ms_summary"}]})
    else:
        P["narration_sound_music"].append(_unk("audio", "no audio stream in the source"))
    # ---- project-level format requirements
    reqs.append({"id": "req_format", "statement": f"deliver at {round(fps, 3)} fps and aspect {probe['width']}:{probe['height']}", "mandatory": True,
                 "evidence_level": "measured", "value": {"fps": round(fps, 4), "aspect": round(probe["width"] / probe["height"], 4)},
                 "method": "ffprobe", "scope": "project", "required_capabilities": [], "by": "analyzer",
                 "project_constraints": [{"kind": "output_fps", "value": round(fps, 4), "tolerance": 0.01},
                                         {"kind": "output_aspect", "value": round(probe["width"] / probe["height"], 4), "tolerance": 0.01}],
                 "sources": [{"kind": "measurement", "ref": "m_probe", "pointer": "/fps"}]})
    # ---- annotations (semantic judgements by a person/agent, with frame pointers)
    if annotations:
        by = annotations.get("by", "agent")
        for sec, items in annotations.get("sections", {}).items():
            for o in items:
                P[sec].append({**o, "by": o.get("by", by)})
        sh_by_id = {s["id"]: s for s in shots}
        for sid, items in annotations.get("shots", {}).items():
            if sid in sh_by_id:
                sh_by_id[sid]["observations"] += [{**o, "by": o.get("by", by)} for o in items]
            else:
                raise ValueError(f"annotation names unknown shot {sid}")
        reqs += [{**r, "by": r.get("by", by)} for r in annotations.get("requirements", [])]
    # ---- candidate mechanisms / tools from the capability registry
    for r in reqs:
        caps = r.get("required_capabilities", [])
        if not caps:
            continue
        unknown = [c for c in caps if c not in registry.caps]
        if unknown:
            unknowns.append({"item": f"capability {unknown} for {r['id']}", "kind": "unsupported",
                             "reason": "not in any capability registry", "blocks": [r["id"]] if r.get("mandatory") else []})
            continue
        found = {}
        for e in registry.evidence:
            if e["capability"] in caps and e.get("evidence_level") in ("measured", "observed"):
                found.setdefault((e["adapter"], e["adapter_version"], e["scene_or_recipe"]), {}).setdefault(e["capability"], set()).add(e["test_id"])
        full = {k: v for k, v in found.items() if set(v) >= set(caps)}
        if not full:
            unknowns.append({"item": f"no demonstrated engine for {caps} ({r['id']})", "kind": "unsupported",
                             "reason": "capability registered but without evidence", "blocks": [r["id"]] if r.get("mandatory") else []})
        for (ad, ver, rec), v in sorted(full.items()):
            cands.append({"technique": f"{ad} {ver} recipe {rec}", "tool": ad, "addresses": [r["id"]], "capability_ids": caps, "demonstrated": True,
                          "evidence_level": "measured", "rationale": "capability registry evidence: " + ", ".join(f"{c} {sorted(t)}" for c, t in sorted(v.items()))})
    kept = (tg or {}).get("kept_frames", {})
    keyframes = [{"t_s": round(f / fps, 4), "frame": f, "source": {"kind": "frame", "ref": f"frame_{f:05d}", "frame": f},
                  "note": "middle frame of a contact sheet or sequence strip"} for f in sorted(kept.values()) if f"frame_{f:05d}" in art_ids]
    seg = probe["segment"]
    meas_secs = sum(1 for s in SECTIONS for o in P[s] if o["evidence_level"] == "measured")
    total = sum(len(P[s]) for s in SECTIONS)
    prof = {"schema": "uc.reference_profile/1.1", "profile_id": profile_id, "niche_id": niche_id, "version": version, "created": now_iso(),
            "supersedes": None if version == 1 else f"{profile_id}@v{version - 1}", "synthetic": bool(synthetic),
            "disclaimer": "profile documents a reference; it does not prove reproduction",
            "source": {"kind": source_kind, "label": label, "duration_s": round(n / fps, 4), "fps": round(fps, 4), "width": probe["width"],
                       "height": probe["height"], "frame_count": n, "start_s": seg["start_s"], "probe_method": probe["method"]},
            "frame_shot_evidence": {"shots": shots, "keyframes": keyframes},
            **P, "mandatory_production_requirements": reqs,
            "confidence": {"overall": round(0.75 if run.get("numpy_opencv") else 0.45, 2),
                           "basis": f"{meas_secs}/{total} section items measured by deterministic methods; semantic content is unknown "
                                    "unless annotated; thresholds are heuristics (see analyzer capability records)",
                           "per_section": {s: round(sum(o["evidence_level"] == "measured" for o in P[s]) / max(1, len(P[s])), 2) for s in SECTIONS}},
            "candidate_techniques_tools": cands, "unknowns_unsupported": unknowns, "artifacts": arts,
            "analyzer": {"version": ANALYZER_VERSION, "worker": run["worker"], "numpy_opencv": run["numpy_opencv"],
                         "opencv": run.get("opencv_version"), "stages": run["stages"], "wall_s": run["wall_s"], "peak_rss_mb": run["peak_rss_mb"],
                         "analysis_size": probe["analysis_size"]}}
    if source_sha:
        prof["source"]["sha256"] = source_sha
    if rights_note:
        prof["source"]["rights_note"] = rights_note
    return prof
