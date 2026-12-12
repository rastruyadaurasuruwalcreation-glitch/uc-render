"""Authorized execution plans (Phase B2, review defect 2).

A production-mode project renders only through an AUTHORIZED, VALIDATED execution plan:

    uc approve --kind execution_plan --project MANIFEST --tier final --statement "<user's words>" --user-decision

validates the project (production requirements must not block), builds the plan and writes
  <data_root>/<project>/execution_plans/<plan_id>.json   (write-once, read-only)
plus an approval record (kind execution_plan, subject plan_id) in the hash-chained approval log.

The plan binds:  manifest_hash (canonical manifest content)  +  validation_hash (the production requirement
report)  +  tier  +  every task id (render, visual, master).  plan_id = hash of that body, so any edit of
the plan file is detected.

Dispatch (`uc run`, `uc run-tasks`, `uc github-prepare`) of a production-mode project calls require():
  local (knowledge available): plan integrity + manifest hash + tier + task ids + a fresh validation whose
        hash equals the plan's validation_hash + the approval record.
  remote worker (no knowledge root; it never receives private reference data): plan integrity + manifest
        hash + tier + requested task ids within the plan. The approval/validation cannot be re-checked there;
        that is a documented limit (a hand-forged plan file is detectable only on the authorizing machine).
Fixture-mode projects (infrastructure) are unchanged and need no plan."""
import json, os
from pathlib import Path
from .util import hash_obj, now_iso, read_json
from .approvals import Approvals, ApprovalError

SCHEMA = "uc.execution_plan/1"


class PlanError(Exception):
    pass


def manifest_hash(m):
    return hash_obj(m.m)


def validation_hash(rep):
    return hash_obj({k: rep.get(k) for k in ("mode", "mandatory_requirements", "bindings", "blocking", "enforced")})


def _body(m, pl, rep, ctx, purpose):
    return {"schema": SCHEMA, "project_id": m.project_id, "tier": pl["tier"]["name"], "purpose": purpose,
            "manifest_hash": manifest_hash(m), "validation_hash": validation_hash(rep), "validation_ok": not rep["blocking"],
            "niche_id": ctx.niche_id, "reference_profile": ctx.primary_ref,
            "render_task_ids": [t["task_id"] for t in pl["render"]],
            "visual_task_id": pl["visual"]["task_id"], "master_task_id": pl["master"]["task_id"]}


def plan_id_of(body):
    return "xp_" + hash_obj({k: body[k] for k in body if k not in ("plan_id", "approval_id", "created")})[:24]


def plans_dir(store):
    return store.root / "execution_plans"


def authorize(m, cfg, store, ctx, tier, statement, user_decision):
    from . import production as PR, plan as P
    if m.mode != "production":
        raise PlanError("execution plans are for production-mode projects (fixture projects render without one)")
    rep = PR.check(m, cfg, ctx, tier)
    if rep["blocking"]:
        raise PlanError("plan not authorized: blocking reference requirements: " + "; ".join(rep["blocking"][:8]))
    pl = P.build(m, cfg, tier)
    body = _body(m, pl, rep, ctx, m.purpose)
    pid = plan_id_of(body)
    d = plans_dir(store); d.mkdir(parents=True, exist_ok=True)
    f = d / f"{pid}.json"
    if f.exists():
        rec = read_json(f)
        verify_record(rec)
        return rec, f, False
    ap = Approvals.from_config(cfg).write("execution_plan", pid, statement, user_decision, m.project_id, ctx.niche_id,
                                          ctx.primary_ref, {"manifest_hash": body["manifest_hash"],
                                                            "validation_hash": body["validation_hash"], "tier": body["tier"]})
    rec = {**body, "plan_id": pid, "approval_id": ap["approval_id"], "created": now_iso()}
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(rec, indent=1, sort_keys=True))
    return rec, f, True


def verify_record(rec):
    if not isinstance(rec, dict) or rec.get("schema") != SCHEMA:
        raise PlanError("not a uc.execution_plan/1 record")
    if rec.get("plan_id") != plan_id_of(rec):
        raise PlanError("execution plan was modified after authorization (plan_id does not match its content)")
    if rec.get("validation_ok") is not True:
        raise PlanError("execution plan is not validated")
    return rec


def find(m, store, tier):
    """Newest authorized plan of this project for this manifest content and tier."""
    d = plans_dir(store)
    mh = manifest_hash(m)
    hits = []
    for f in sorted(d.glob("xp_*.json")) if d.exists() else []:
        try:
            r = read_json(f)
        except Exception:
            continue
        if r.get("manifest_hash") == mh and r.get("tier") == tier and r.get("project_id") == m.project_id:
            hits.append((r.get("created", ""), f, r))
    return (sorted(hits)[-1][1:] if hits else (None, None))


def require(m, cfg, store, tier, plan_path=None, ctx=None, requested=None, remote=False):
    """Returns (plan record, report) or raises PlanError. Fixture-mode projects return (None, None)."""
    from . import production as PR, plan as P
    if m.mode != "production":
        return None, None
    if plan_path:
        f = Path(plan_path)
        if not f.is_file():
            raise PlanError(f"execution plan not found: {plan_path}")
        rec = read_json(f)
    else:
        f, rec = find(m, store, tier)
        if rec is None:
            raise PlanError("production project has no authorized execution plan for this manifest content and tier "
                            "(run: uc approve --kind execution_plan --project MANIFEST --tier TIER --user-decision ...)")
    verify_record(rec)
    probs = []
    if rec["project_id"] != m.project_id:
        probs.append(f"plan is for project {rec['project_id']}")
    if rec["manifest_hash"] != manifest_hash(m):
        probs.append("manifest changed since the plan was authorized (manifest hash differs)")
    if rec["tier"] != tier:
        probs.append(f"plan is for tier {rec['tier']}, not {tier}")
    pl = P.build(m, cfg, tier)
    render_only = bool(cfg.raw.get("render_only_worker"))     # workers without audio/captions check render ids only
    if [t["task_id"] for t in pl["render"]] != rec["render_task_ids"] or (not render_only and (pl["master"]["task_id"] != rec["master_task_id"]
            or pl["visual"]["task_id"] != rec["visual_task_id"])):
        probs.append("task ids differ from the authorized plan (inputs changed)")
    if requested:
        extra = sorted(set(requested) - set(rec["render_task_ids"]))
        if extra:
            probs.append(f"requested tasks are not in the authorized plan: {extra}")
    info = {"plan_id": rec["plan_id"], "approval_verified": False, "validation_rechecked": False}
    if ctx is not None:
        rep = PR.check(m, cfg, ctx, tier)
        if rep["blocking"]:
            probs.append("validation now blocks: " + "; ".join(rep["blocking"][:5]))
        elif validation_hash(rep) != rec["validation_hash"]:
            probs.append("validation result changed since the plan was authorized (profile, registry, waivers or evidence differ)")
        info["validation_rechecked"] = True
    ap = Approvals.from_config(cfg)
    if ap.log.exists() or not remote:
        try:
            a = ap.load(rec.get("approval_id", ""), kind="execution_plan", subject=rec["plan_id"], project_id=m.project_id)
            if a["context"].get("manifest_hash") != rec["manifest_hash"] or a["context"].get("validation_hash") != rec["validation_hash"]:
                probs.append("approval context does not match the plan")
            info["approval_verified"] = True
        except ApprovalError as e:
            probs.append(f"plan authorization: {e}")
    if probs:
        raise PlanError("execution plan refused: " + "; ".join(probs))
    info["plan_file"] = str(f) if f else None
    return rec, info
