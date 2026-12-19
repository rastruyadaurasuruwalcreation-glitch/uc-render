"""uc - Universal Creator OS command line. Every command is non-interactive (no prompts,
no agent calls), so prepared projects re-render with zero agent turns."""
import argparse, json, os, shutil, sys, time, platform
from fractions import Fraction
from pathlib import Path
from . import __version__
from .config import Config
from .manifest import Manifest
from . import plan as P
from .store import Store
from .backends import REGISTRY as BACKENDS
from . import finish
from .util import atomic_write_text, new_id, now_iso, read_json
from .store import OK_STATES
from .lock import ProjectLock, ProjectLocked
from . import knowledge as K
from . import production as PR
from .approvals import Approvals, ApprovalError
from . import execplan as XP


def _load(a):
    cfg = Config(a.config)
    m = Manifest(a.manifest, cfg)
    return cfg, m, Store(cfg, m.project_id)


def _lock(cfg, st, cmd):
    return ProjectLock(st.root / "project.lock", cfg.raw.get("limits", {}).get("lock_stale_after_s", 24 * 3600), cmd).acquire()


def _context(cfg, m):
    """Scope binding (Phase B): the project's one niche + declared profile must load, or nothing runs."""
    return K.load_context(cfg, m)


def cmd_validate(a):
    cfg, m, _ = _load(a)
    ctx = _context(cfg, m)
    rep = PR.check(m, cfg, ctx, a.tier)
    if rep.get("enforced") and rep["blocking"]:
        print(json.dumps({"ok": False, "project": m.project_id, "mode": m.mode, "requirements": rep}))
        print("ProductionRequirementError: blocking reference requirements: " + "; ".join(rep["blocking"][:12]), file=sys.stderr)
        return 1
    pl = P.build(m, cfg, a.tier)
    out = {"ok": True, "project": m.project_id, "render_tasks": len(pl["render"]),
           "engines": sorted({t["engine"] for t in pl["render"]}),
           "niche": ctx.niche_id, "reference_profiles": sorted(ctx.allowed), "mode": m.mode}
    if a.requirements or rep.get("enforced"):
        out["requirements"] = rep
    else:
        out["requirements_enforced"] = False
    print(json.dumps(out))


def cmd_plan(a):
    cfg, m, st = _load(a)
    _context(cfg, m)
    pl = P.build(m, cfg, a.tier)
    rows = [{**P.public(t), "frames": [t["frames"][0], t["frames"][-1], len(t["frames"])],
             "state": st.state(t["task_id"])} for t in pl["render"]]
    out = {"tier": pl["tier"], "render": rows,
           "visual": {"task_id": pl["visual"]["task_id"], "state": st.state(pl["visual"]["task_id"])},
           "master": {"task_id": pl["master"]["task_id"], "state": st.state(pl["master"]["task_id"])}}
    print(json.dumps(out, indent=1))


def cmd_status(a):
    cfg, m, st = _load(a)
    pl = P.build(m, cfg, a.tier)
    allt = pl["render"] + [pl["visual"], pl["master"]]
    lk = None
    try:
        lk = _lock(cfg, st, "status")
    except ProjectLocked:
        if a.repair:
            raise
        st.restore_enabled = False          # another process works on this project: report only
    try:
        return _status(a, cfg, m, st, pl, allt)
    finally:
        if lk: lk.release()


def _status(a, cfg, m, st, pl, allt):
    states = {t["task_id"]: st.state(t["task_id"], deep=a.deep) for t in allt}
    counts = {}
    for s in states.values():
        counts[s] = counts.get(s, 0) + 1
    flags = {t["task_id"]: st.flags(t["task_id"]) for t in allt if st.flags(t["task_id"])}
    if a.repair:
        for tid, s in states.items():
            if s in ("corrupt", "unverified"):
                q = st.quarantine(tid, f"status --repair found {s}")
                print(f"quarantined {tid} -> {q}")
    restored = {e["task_id"]: f"durable/{e['event']}" for e in st.events if e["event"] in ("restored", "restorable")}
    print(json.dumps({"project": m.project_id, "tier": a.tier, "counts": counts, "investigate": flags,
                      "restored": restored, "archive_quarantined": [e["task_id"] for e in st.events if e["event"] == "archive_quarantined"],
                      "tasks": states if a.verbose else None}, indent=1))
    return 0 if (not flags and set(states.values()) <= set(OK_STATES)) else 3


def _run_log(st, rid, data):
    atomic_write_text(st.root / "runs" / f"{rid}.json", json.dumps(data, indent=1))


def cmd_run(a):
    cfg, m, st = _load(a)
    lk = _lock(cfg, st, "run")
    try:
        return _run(a, cfg, m, st)
    finally:
        lk.release()


def _run(a, cfg, m, st):
    rid = new_id(); t0 = time.time()
    ctx = _context(cfg, m)
    PR.enforce(m, cfg, ctx, a.tier)        # production mode: blocking requirements stop the run before any render
    xp, xinfo = XP.require(m, cfg, st, a.tier, getattr(a, "plan", None), ctx=ctx)   # B2: authorized + validated plan
    pl = P.build(m, cfg, a.tier)
    plan_s = time.time() - t0
    be = BACKENDS["local"](cfg, m, st)
    st.gc_scratch()                       # safe: this process holds the project lock
    r = be.submit(pl["render"], pl["tier"], workers=a.workers, retries=a.retries, force=a.force, verify=not a.no_verify)
    t1 = time.time()
    rstates = [st.state(t["task_id"], deep=not a.no_verify) for t in pl["render"]]
    render_ok = all(s in OK_STATES for s in rstates)
    vis = mas = None; errors = []
    if render_ok and not a.no_assemble:
        try:
            vis = finish.assemble_visual(m, st, pl)
            if not a.no_master and vis.get("outcome") != "flagged":
                mas = finish.master(m, st, pl)
        except (finish.OutputValidationError, finish.AudioPolicyError, RuntimeError) as e:
            errors.append(f"{e.__class__.__name__}: {e}")
            print(f"{e.__class__.__name__}: {e}", file=sys.stderr)
    t2 = time.time()
    # complete only when every render chunk, the visual master and the delivery master are verified
    # (probed against the authorized spec) and none is flagged
    required = pl["render"] + ([] if a.no_assemble else [pl["visual"]] + ([] if a.no_master else [pl["master"]]))
    final_states = {t["task_id"]: st.state(t["task_id"], deep=False) for t in required}
    done = (render_ok and not a.no_assemble and not a.no_master and not errors
            and all(s in OK_STATES for s in final_states.values()))
    arch = []
    if a.archive and done:
        arch = archive(cfg, m, st, pl)
    log = {"run_id": rid, "project": m.project_id, "tier": a.tier, "workers": a.workers,
           "host": platform.node(), "started": now_iso(), "agent_turns": 0, "interactive": False,
           "plan_s": round(plan_s, 2), "render_phase_s": round(t1 - t0 - plan_s, 2),
           "assemble_master_s": round(t2 - t1, 2), "wall_s": round(time.time() - t0, 2),
           "render": r, "complete": done, "errors": errors, "execution_plan": xinfo,
           "not_ok": {k: v for k, v in final_states.items() if v not in OK_STATES},
           "visual": vis and vis.get("outcome", "cached"),
           "master": mas and mas.get("outcome", "cached"), "archived": arch, "events": st.events}
    _run_log(st, rid, log)
    print(json.dumps({k: log[k] for k in ("run_id", "complete", "wall_s", "render_phase_s", "assemble_master_s", "visual", "master", "errors")}
                     | {"rendered": r.get("rendered"), "failed": r.get("failed"), "flagged": r.get("flagged", []),
                        "not_ok": log["not_ok"], "events": st.events}))
    return 0 if done else 2


def archive(cfg, m, st, pl):
    """Durable copies by recomputation cost: masters and visual masters always; render chunks
    only when expensive to recompute (render_s over the configured threshold)."""
    thr = cfg.storage.get("keep_if_render_seconds_over", 120)
    out = []
    for t in pl["render"] + [pl["visual"], pl["master"]]:
        tid = t["task_id"]
        if st.state(tid, deep=True) != "rendered":
            continue
        keep = t["stage"] in ("visual", "master")
        if not keep:
            v = read_json(st.tdir(tid) / "verified.json")
            att = st.tdir(tid) / "attempts" / f"{v['attempt_id']}.json"
            keep = att.exists() and (read_json(att).get("render_s") or 0) > thr
        if keep:
            st.archive_task(tid); out.append(tid)
    return out


def cmd_archive(a):
    cfg, m, st = _load(a)
    with ProjectLock(st.root / "project.lock", command="archive"):
        print(json.dumps({"archived": archive(cfg, m, st, P.build(m, cfg, a.tier))}))


def cmd_run_tasks(a):
    """Render a subset of tasks (used by remote backends) and optionally export them for collection.
    Unknown ids refuse the whole request; exit is non-zero unless every requested task is verified.
    Remote workers never need the knowledge scopes (no creative/reference data leaves the machine)."""
    cfg, m, st = _load(a)
    pl = P.build(m, cfg, a.tier)
    want = [x for x in (a.task_ids or "").split(",") if x.strip()]
    known = {t["task_id"]: t for t in pl["render"]}
    unknown = sorted(set(want) - set(known))
    if not want or unknown:
        print(json.dumps({"complete": False, "unknown": unknown, "requested": len(want)}))
        print(f"unknown or empty requested task IDs: {unknown or '(none given)'}", file=sys.stderr)
        return 2
    tasks = [known[x] for x in dict.fromkeys(want)]
    # B2: production projects dispatch only tasks of an authorized, validated execution plan. With the knowledge
    # scopes available (the authorizing machine) the plan's validation is re-run and its approval checked; a remote
    # worker gets only the manifest + plan (no reference data) and checks integrity + manifest hash + task ids.
    ctx = None
    if m.mode == "production":
        try:
            ctx = _context(cfg, m)
        except Exception:
            ctx = None
    XP.require(m, cfg, st, a.tier, a.plan, ctx=ctx, requested=[t["task_id"] for t in tasks], remote=ctx is None)
    with ProjectLock(st.root / "project.lock", command="run-tasks"):
        r = BACKENDS["local"](cfg, m, st).submit(tasks, pl["tier"], workers=a.workers, retries=a.retries)
        states = {t["task_id"]: st.state(t["task_id"], deep=True) for t in tasks}
        exported = []
        if a.export:
            for t in tasks:
                tid = t["task_id"]
                if states[tid] in OK_STATES:
                    d = Path(a.export) / tid; d.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(st.output_path(tid), d / "chunk.mkv")
                    v = read_json(st.tdir(tid) / "verified.json")
                    shutil.copy2(st.tdir(tid) / "attempts" / f"{v['attempt_id']}.json", d / "record.json")
                    exported.append(tid)
    complete = all(s in OK_STATES for s in states.values()) and (not a.export or len(exported) == len(tasks))
    print(json.dumps({**r, "complete": complete, "states": states, "exported": len(exported)}))
    return 0 if complete else 2


def cmd_github_prepare(a):
    cfg, m, st = _load(a)
    xp = None
    if m.mode == "production":       # B2: remote planning needs the authorized plan (checked fully here)
        xp, _ = XP.require(m, cfg, st, a.tier, a.plan, ctx=_context(cfg, m))
    pl = P.build(m, cfg, a.tier)
    rep = BACKENDS["github"](cfg, m, st).submit(pl["render"], pl["tier"], workers=a.workers)
    if xp:
        f = Path(rep["prepared"]) / "execution_plan.json"
        f.write_text(json.dumps(xp, indent=1, sort_keys=True)); rep["execution_plan"] = xp["plan_id"]
    print(json.dumps(rep))


def cmd_collect(a):
    cfg, m, st = _load(a)
    pl = P.build(m, cfg, a.tier)
    with ProjectLock(st.root / "project.lock", command="collect"):
        rep = BACKENDS["github"](cfg, m, st).collect(a.from_dir, tasks=pl["render"], tier=pl["tier"])
    print(json.dumps(rep))
    return 0 if rep["imported"] and not rep["rejected"] else 2


def cmd_resolve(a):
    cfg, m, st = _load(a)
    with ProjectLock(st.root / "project.lock", command="resolve"):
        print(json.dumps(st.resolve(a.task_id, a.decision, a.note or "")))


def cmd_context(a):
    cfg, m, _ = _load(a)
    ctx = _context(cfg, m)
    print(json.dumps({"niche": ctx.niche_id, "profiles": sorted(ctx.allowed), "combination": bool(ctx.combination),
                      "creative_dir": str(ctx.creative_dir)}))


def cmd_promote(a):
    from .evidence import EvidenceVerifier
    cfg = Config(a.config)
    kb = K.KnowledgeBase.from_config(cfg)
    rec = json.loads(Path(a.record).read_text())
    results = list(a.test_results or []) + [str(cfg.p(x)) for x in cfg.raw.get("test_results", [])]
    v = EvidenceVerifier(cfg, results)
    print(json.dumps({"promoted": str(kb.promote(rec, a.evidence_root, verifier=v))}))


def _creative_acceptance(a, cfg, m, ctx):
    """B2: creative acceptance binds to a VERIFIED final master of an authorized production plan + an inspection record.
    Returns (context dict) or raises ApprovalError."""
    from . import media
    from .util import sha256_file
    if m.purpose != "production" or m.mode != "production":
        raise ApprovalError(f"creative acceptance needs purpose 'production' (this project: {m.purpose}, mode {m.mode})")
    if a.tier != "final":
        raise ApprovalError("creative acceptance is given only to the final tier (proxy outputs never qualify)")
    rep = PR.check(m, cfg, ctx, "final")
    if rep["blocking"]:
        raise ApprovalError("creative acceptance refused: blocking reference requirements: " + "; ".join(rep["blocking"][:6]))
    st = Store(cfg, m.project_id)
    try:
        xp, xinfo = XP.require(m, cfg, st, "final", getattr(a, "plan", None), ctx=ctx)
    except XP.PlanError as e:
        raise ApprovalError(f"creative acceptance refused: {e}")
    pl = P.build(m, cfg, "final")
    mt = pl["master"]
    state = st.state(mt["task_id"], deep=True)
    if state not in OK_STATES:
        raise ApprovalError(f"creative acceptance refused: no verified final master (master task {mt['task_id']} is {state})")
    out = st.output_path(mt["task_id"]); v = read_json(st.tdir(mt["task_id"]) / "verified.json")
    sha = sha256_file(out)
    if sha != v["sha256"]:
        raise ApprovalError("creative acceptance refused: master sha256 differs from the store record")
    try:
        probe = media.verify(out, mt["expect"])            # final-tier spec: scale 1, every frame
    except ValueError as e:
        raise ApprovalError(f"creative acceptance refused: final master does not probe as the authorized spec: {e}")
    if not a.inspection:
        raise ApprovalError("creative acceptance refused: --inspection <inspection.json> is required (uc inspect, then a written inspection)")
    ins_p = Path(a.inspection).resolve()
    ins = read_json(ins_p)
    probs = []
    if ins.get("schema") != "uc.inspection/1":
        probs.append("inspection record is not uc.inspection/1")
    if ins.get("project_id") != m.project_id:
        probs.append("inspection is for another project")
    if ins.get("master_sha256") != sha:
        probs.append("inspection was made on a different master (sha256 differs)")
    if ins.get("manifest_hash") != XP.manifest_hash(m):
        probs.append("inspection was made for another project revision (manifest hash differs)")
    arts = ins.get("artifacts") or []
    if not any(x.get("kind") in ("frame", "contact_sheet") for x in arts):
        probs.append("inspection has no frame or contact-sheet artifacts")
    for x in arts:
        f = (ins_p.parent / x.get("path", "")).resolve()
        if not f.is_file() or ins_p.parent not in f.parents:
            probs.append(f"inspection artifact missing or outside the inspection folder: {x.get('path')}")
        elif sha256_file(f) != x.get("sha256"):
            probs.append(f"inspection artifact {x.get('path')} sha256 mismatch")
    wi = ins.get("written_inspection") or ""
    if not isinstance(wi, str) or len(wi.strip()) < 40:
        probs.append("written_inspection is missing (>= 40 characters of what was inspected and found)")
    if not ins.get("inspected_by"):
        probs.append("inspected_by is missing")
    if probs:
        raise ApprovalError("creative acceptance refused: " + "; ".join(probs))
    from .manifest import parse_profile_ref
    pid, ver = parse_profile_ref(ctx.primary_ref)
    return {"requirements": {b["requirement"]: b["status"] for b in rep["bindings"]},
            "project_revision": {"manifest_hash": XP.manifest_hash(m), "execution_plan": xp["plan_id"]},
            "reference_profile": {"id": pid, "version": ver, "niche_id": ctx.niche_id},
            "quality_tier": "final",
            "master": {"task_id": mt["task_id"], "sha256": sha, "probe": {k: probe.get(k) for k in ("width", "height", "fps", "frames", "duration", "streams", "codec")}},
            "inspection": {"record_sha256": sha256_file(ins_p), "inspected_by": ins["inspected_by"],
                           "artifacts": [{"kind": x["kind"], "path": x["path"], "sha256": x["sha256"]} for x in arts],
                           "written_inspection": wi.strip()[:4000]}}


def cmd_approve(a):
    """Write a user-decision record. Run only when the user has decided, in their own words (quote them)."""
    cfg = Config(a.config)
    ap = Approvals.from_config(cfg)
    ctxinfo, pid, nid, ref, subject = {}, None, None, None, a.subject
    if a.kind in ("creative_acceptance", "requirement_waiver", "execution_plan"):
        if not a.project:
            print("ApprovalError: --project <manifest> is required for this kind", file=sys.stderr); return 2
        m = Manifest(a.project, cfg); ctx = _context(cfg, m)
        pid, nid, ref = m.project_id, ctx.niche_id, ctx.primary_ref
        if a.kind == "execution_plan":
            if a.user_decision is not True:
                print("ApprovalError: refused: an approval needs the explicit --user-decision flag (the user's own decision)", file=sys.stderr); return 2
            try:
                rec, f, new = XP.authorize(m, cfg, Store(cfg, m.project_id), ctx, a.tier, a.statement, True)
            except (XP.PlanError, ApprovalError) as e:
                print(json.dumps({"approved": False, "error": str(e)}))
                print(f"ApprovalError: {e}", file=sys.stderr); return 2
            print(json.dumps({"approved": True, "kind": "execution_plan", "plan_id": rec["plan_id"], "approval_id": rec["approval_id"],
                              "plan_file": str(f), "new": new, "render_tasks": len(rec["render_task_ids"])}))
            return 0
        if a.kind == "creative_acceptance":
            try:
                if a.user_decision is not True:
                    raise ApprovalError("refused: an approval needs the explicit --user-decision flag (the user's own decision)")
                ctxinfo = _creative_acceptance(a, cfg, m, ctx)
            except ApprovalError as e:
                print(json.dumps({"approved": False, "error": str(e)[:2000]}))
                print(f"ApprovalError: {e}", file=sys.stderr); return 2
            subject = subject or m.project_id
        else:
            if not subject:
                print("ApprovalError: --subject <requirement id> is required", file=sys.stderr); return 2
            b = PR.requirement_binding(ctx, m, subject)
            if b is None:
                print(f"ApprovalError: {subject!r} is not a mandatory requirement of {sorted(ctx.profiles())}", file=sys.stderr); return 2
            ctxinfo = {"waiver_binding": b}
    if not subject:
        print("ApprovalError: --subject is required", file=sys.stderr); return 2
    try:
        rec = ap.write(a.kind, subject, a.statement, a.user_decision, pid, nid, ref, ctxinfo)
    except ApprovalError as e:
        print(f"ApprovalError: {e}", file=sys.stderr); return 2
    print(json.dumps({"approved": True, "approval_id": rec["approval_id"], "kind": rec["kind"], "subject": rec["subject"]}))


def cmd_inspect(a):
    """Extract inspection artifacts (evenly spaced frames + a contact sheet) from the VERIFIED final master and write an
    inspection record skeleton. A person/agent must look at the images and write `written_inspection` before
    `uc approve --kind creative_acceptance --inspection <file>` accepts it."""
    from .util import sha256_file, run as _run
    cfg, m, st = _load(a)
    pl = P.build(m, cfg, "final"); mt = pl["master"]
    if st.state(mt["task_id"], deep=True) not in OK_STATES:
        print(f"InspectError: no verified final master ({mt['task_id']})", file=sys.stderr); return 2
    src = st.output_path(mt["task_id"]); out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        print(f"InspectError: {out} exists and is not empty (refusing to mix inspections)", file=sys.stderr); return 2
    out.mkdir(parents=True, exist_ok=True)
    n = max(1, min(a.frames, 24)); total = mt["expect"]["frames"]; fps = float(Fraction(str(mt["expect"]["fps"])))
    arts = []
    for k in range(n):
        f = int((k + 0.5) * total / n); t = f / fps
        p = out / f"frame_{f:06d}.png"
        _run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.4f}", "-i", str(src), "-frames:v", "1", str(p)])
        arts.append({"kind": "frame", "path": p.name, "frame": f, "t_s": round(t, 3), "sha256": sha256_file(p)})
    cols = min(n, 4); rows = (n + cols - 1) // cols
    _run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf",
          f"select='not(mod(n\\,{max(1, total // n)}))',scale=320:-2,tile={cols}x{rows}", "-frames:v", "1", str(out / "contact_sheet.jpg")])
    arts.append({"kind": "contact_sheet", "path": "contact_sheet.jpg", "sha256": sha256_file(out / "contact_sheet.jpg")})
    from .util import read_json as _rj
    rec = {"schema": "uc.inspection/1", "project_id": m.project_id, "manifest_hash": XP.manifest_hash(m),
           "master_task_id": mt["task_id"], "master_sha256": _rj(st.tdir(mt["task_id"]) / "verified.json")["sha256"],
           "artifacts": arts, "inspected_by": "", "written_inspection": ""}
    (out / "inspection.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps({"inspection": str(out / "inspection.json"), "artifacts": len(arts),
                      "todo": "view the images, then fill inspected_by and written_inspection"}))


def cmd_niche_init(a):
    cfg = Config(a.config)
    kb = K.KnowledgeBase.from_config(cfg).init()
    n = {"schema": "uc.niche/1", "niche_id": a.niche_id, "title": a.title, "created": now_iso()[:10],
         "synthetic": bool(a.synthetic), "description": a.description or a.title, "creative_knowledge": {}}
    print(json.dumps({"niche": str(kb.create_niche(n))}))


def cmd_analyze(a):
    from .analyze import run as AR
    cfg = Config(a.config)
    print(json.dumps(AR.analyze(cfg, a), indent=1))


def cmd_analyze_segments(a):
    from .analyze import segments as SG
    cfg = Config(a.config)
    print(json.dumps(SG.cli(cfg, a), indent=1))


def cmd_semantic(a):
    from .analyze import semantic as SM
    cfg = Config(a.config)
    r = SM.cli(cfg, a)
    print(json.dumps(r, indent=1))
    return 0 if r.get("valid", True) else 1


def cmd_gc(a):
    cfg, m, st = _load(a)
    with ProjectLock(st.root / "project.lock", command="gc"):
        print(json.dumps({"scratch_removed": st.gc_scratch(), "usage_gb": round(st.usage_bytes() / 1024 ** 3, 3)}))


def cmd_calibrate(a):
    """Time sample frames (first, middle, last) of each shot; chunk sizes derive from these."""
    from . import adapters as A
    cfg, m, st = _load(a)
    tier = P.tier_settings(m, a.tier)
    out = {"measured": now_iso(), "tier": a.tier, "shots": {}}
    sessions = {}
    for shot in m.shots:
        ename, prof, ad = P.select_engine(m, shot, tier, cfg)
        f0, f1 = shot["frames"]
        sample = sorted({f0, (f0 + f1) // 2, f1})
        if ename not in sessions:
            s0 = time.time(); sessions[ename] = (ad, ad.open_session(prof, m, tier)); out.setdefault("engine_start_s", {})[ename] = round(time.time() - s0, 2)
        ad, sess = sessions[ename]
        sc = st.scratch("cal_" + new_id())
        task = {"task_id": "cal", "frames": sample, "_shot": shot}
        ad.prepare(task, sc / "data", m)
        stats = sess.render(task, sc / "data", sc / "frames")
        fw = stats["frame_wall_s"]
        out["shots"][shot["id"]] = {"sample_frames": sample, "s_per_frame": fw, "max_s_per_frame": max(fw),
                                    "setup_s": stats.get("setup_s")}
        shutil.rmtree(sc, ignore_errors=True)
    for ad, s in sessions.values():
        s.close()
    vals = [v["max_s_per_frame"] for v in out["shots"].values()]
    out["default_s_per_frame"] = max(vals) if vals else 1.0
    atomic_write_text(st.root / "calibration.json", json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="uc", description=f"Universal Creator OS {__version__}")
    ap.add_argument("--config", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    def add(name, fn, **extra):
        p = sub.add_parser(name); p.add_argument("manifest"); p.add_argument("--tier", default="final")
        p.set_defaults(fn=fn); return p
    p = add("validate", cmd_validate); p.add_argument("--requirements", action="store_true", help="always print the requirement report")
    add("plan", cmd_plan)
    p = add("status", cmd_status); p.add_argument("--deep", action="store_true"); p.add_argument("--repair", action="store_true"); p.add_argument("-v", "--verbose", action="store_true")
    p = add("run", cmd_run); p.add_argument("--workers", type=int, default=1); p.add_argument("--retries", type=int, default=1)
    p.add_argument("--force", action="store_true"); p.add_argument("--archive", action="store_true")
    p.add_argument("--no-verify", action="store_true", help="skip sha256 re-check of existing outputs")
    p.add_argument("--no-assemble", action="store_true"); p.add_argument("--no-master", action="store_true")
    p.add_argument("--plan", help="production: authorized execution plan file (default: newest matching plan in the store)")
    p = add("run-tasks", cmd_run_tasks); p.add_argument("--task-ids", required=True); p.add_argument("--export"); p.add_argument("--workers", type=int, default=1)
    p.add_argument("--plan", help="production: authorized execution plan file (required on remote workers)")
    p.add_argument("--retries", type=int, default=1)
    p = add("resolve", cmd_resolve); p.add_argument("--task-id", required=True)
    p.add_argument("--decision", required=True, choices=["keep_verified", "quarantine"]); p.add_argument("--note")
    add("context", cmd_context)
    pp = sub.add_parser("promote"); pp.add_argument("record"); pp.add_argument("--evidence-root", required=True)
    pp.add_argument("--test-results", action="append", help="uc.test_results/1 file (repeatable; also config test_results)")
    pp.set_defaults(fn=cmd_promote)
    pa = sub.add_parser("approve", help="record a USER decision (needs --user-decision)")
    pa.add_argument("--kind", required=True, choices=["promotion", "creative_acceptance", "requirement_waiver", "execution_plan"])
    pa.add_argument("--inspection", help="creative_acceptance: uc.inspection/1 record (from `uc inspect`, filled in)")
    pa.add_argument("--plan", help="execution plan file (default: the project's newest matching plan)")
    pa.add_argument("--subject"); pa.add_argument("--statement", required=True); pa.add_argument("--project")
    pa.add_argument("--tier", default="final")
    pa.add_argument("--user-decision", action="store_true", help="explicit: the user made this decision")
    pa.set_defaults(fn=cmd_approve)
    pn = sub.add_parser("niche-init"); pn.add_argument("niche_id"); pn.add_argument("--title", required=True)
    pn.add_argument("--description"); pn.add_argument("--synthetic", action="store_true"); pn.set_defaults(fn=cmd_niche_init)
    pz = sub.add_parser("analyze", help="analyse a bounded reference segment into an immutable profile version")
    pz.add_argument("src"); pz.add_argument("--niche", required=True); pz.add_argument("--profile", required=True)
    pz.add_argument("--label", required=True); pz.add_argument("--start", type=float, default=0.0)
    pz.add_argument("--duration", type=float, default=30.0); pz.add_argument("--width", type=int, default=320)
    pz.add_argument("--annotations"); pz.add_argument("--no-cv", action="store_true"); pz.add_argument("--synthetic", action="store_true")
    pz.add_argument("--rights-note"); pz.add_argument("--keep-staging"); pz.add_argument("--allow-long", action="store_true")
    pz.add_argument("--no-source-sha", action="store_true"); pz.add_argument("--dry-run", action="store_true", help="measure and validate, write nothing")
    pz.set_defaults(fn=cmd_analyze)
    ps = sub.add_parser("analyze-segments", help="long reference: cached, resumable time-segment analysis merged globally")
    ps.add_argument("src"); ps.add_argument("--cache", required=True); ps.add_argument("--segment-s", type=float, default=60.0)
    ps.add_argument("--width", type=int, default=320); ps.add_argument("--no-cv", action="store_true"); ps.add_argument("--out")
    ps.add_argument("--stop-after", type=int, help="testing: stop after N computed segments (simulated interruption)")
    ps.set_defaults(fn=cmd_analyze_segments)
    pm = sub.add_parser("semantic", help="semantic observations: select frames/sheets to inspect, write a slot file, validate it")
    pm.add_argument("action", choices=["select", "validate"])
    pm.add_argument("--profile-dir", help="select: an analyzed profile version directory (or a staging dir)")
    pm.add_argument("--out", help="select: output directory for the selection + slot file")
    pm.add_argument("--file", help="validate: a filled uc.semantic_observations/1 file")
    pm.add_argument("--max-strips", type=int, default=8); pm.add_argument("--src", help="select: the analysed source (sha must match)")
    pm.set_defaults(fn=cmd_semantic)
    add("archive", cmd_archive); add("gc", cmd_gc); add("calibrate", cmd_calibrate)
    p = add("github-prepare", cmd_github_prepare); p.add_argument("--workers", type=int, default=20); p.add_argument("--plan")
    p = add("inspect", cmd_inspect); p.add_argument("--out", required=True); p.add_argument("--frames", type=int, default=6)
    p = add("collect", cmd_collect); p.add_argument("--from", dest="from_dir", required=True)
    a = ap.parse_args(argv)
    import signal
    try:   # SIGTERM -> normal exit path, so locks are released and engine process trees are killed
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    except (ValueError, OSError):
        pass
    try:
        return a.fn(a) or 0
    except ProjectLocked as e:
        print(f"ProjectLocked: {e}", file=sys.stderr); return 4
    except XP.PlanError as e:
        print(f"PlanError: {e}", file=sys.stderr); return 5
    except Exception as e:
        print(f"{e.__class__.__name__}: {e}", file=sys.stderr)
        if os.environ.get("UC_DEBUG"):
            raise
        return 1
