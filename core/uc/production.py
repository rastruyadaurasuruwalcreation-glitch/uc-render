"""Production mode: mandatory reference requirements constrain the project (Phase B, B1).

Manifest `mode`:
  fixture (default)  infrastructure scenes. Reference requirements are reported, not enforced (Phase A behaviour).
  production         every MANDATORY requirement of each bound profile must be bound in `requirement_bindings`:
      {"requirement": "<id>" (or "<profile ref>#<id>" with several profiles), "scope": "shots"|"project",
       "shots": [...], "recipe": optional, "waived_by_approval": optional ap_... id}
    scope "shots"   only the listed shots carry it (not every shot must carry every requirement). Each listed shot
                    must list the requirement's capabilities in its `requires`, and the engine the planner selects
                    for it must have them DEMONSTRATED (capability registry evidence for adapter + version + recipe).
                    With `recipe`, the selected engine profile must use that recipe.
    scope "project" every shot carries the capabilities, and the requirement's project_constraints
                    (audio_track, output_fps, output_aspect, min_duration_s, shot_count_min) must hold.
    A requirement whose capability is in no registry, or has no evidence for any adapter, is unsatisfiable.
    `waived_by_approval` must name a requirement_waiver approval for that requirement and project
    (written by `uc approve --user-decision`). Phase B2: the waiver is bound to the sha256 of the canonical
    requirement content + niche + profile id + profile version + project id (`waiver_binding`); any mismatch
    (e.g. the requirement changed in a new profile version) invalidates it.
    Phase B2: a demonstrated capability counts in production only when a passing recorded test result
    (config `test_results`, uc.test_results/1) for the evidence record's test id NAMES the same capability,
    adapter, adapter version and recipe in its `demonstrates` list (uc/evidence.py confirmed()).
  Unmapped or unsatisfiable mandatory requirements are BLOCKING: `uc validate` and `uc run` exit non-zero and
  `uc approve --kind creative_acceptance` refuses."""
from .manifest import ManifestError, parse_profile_ref
from . import plan as P
from .approvals import Approvals, ApprovalError
from .util import hash_obj


class ProductionRequirementError(Exception):
    pass


def _constraint(c, m):
    k, v, tol = c["kind"], c.get("value"), c.get("tolerance", 0)
    out = m.output
    if k == "audio_track":
        a = m.m.get("audio")
        return (isinstance(a, dict) and a.get("required", True)), "manifest needs a required audio track"
    if k == "output_fps":
        return abs(out["fps"] - v) <= (tol or 1e-6), f"output.fps must be {v}"
    if k == "output_aspect":
        return abs(out["width"] / out["height"] - v) <= (tol or 0.01), f"output aspect must be {v:.4f}"
    if k == "min_duration_s":
        return m.expected_frames() / out["fps"] >= v - (tol or 1e-6), f"timeline must last at least {v}s"
    if k == "shot_count_min":
        return len(m.shots) >= v, f"at least {v} shots"
    return False, f"unknown project constraint {k}"


def requirement_binding(ctx, manifest, rid):
    """What a requirement_waiver is bound to: canonical requirement content + niche + profile id/version + project."""
    profiles = ctx.profiles()
    multi = len(profiles) > 1
    for ref, prof in profiles.items():
        for r in prof["mandatory_production_requirements"]:
            if r.get("mandatory") and (f"{ref}#{r['id']}" if multi else r["id"]) == rid:
                pid, ver = parse_profile_ref(ref)
                return {"requirement_id": rid, "requirement_sha256": hash_obj(r), "niche_id": ctx.niche_id,
                        "profile_id": pid, "profile_version": ver, "project_id": manifest.project_id}
    return None


def _results_docs(cfg):
    from .evidence import load_results
    return load_results([cfg.p(x) for x in cfg.raw.get("test_results", [])])


def check(manifest, cfg, ctx, tier="final"):
    m = manifest
    mode = m.m.get("mode", "fixture")
    profiles = ctx.profiles()
    multi = len(profiles) > 1
    reqs = {}
    for ref, prof in profiles.items():
        for r in prof["mandatory_production_requirements"]:
            if r.get("mandatory"):
                reqs[f"{ref}#{r['id']}" if multi else r["id"]] = r
    rep = {"mode": mode, "mandatory_requirements": sorted(reqs), "bindings": [], "blocking": []}
    if mode != "production":
        rep["enforced"] = False
        rep["note"] = "fixture mode: reference requirements are not enforced (infrastructure scenes only)"
        return rep
    rep["enforced"] = True
    reg = P.registry(cfg)
    tier_s = P.tier_settings(m, tier)
    shots = {s["id"]: s for s in m.shots}
    bindings = {}
    for b in m.m.get("requirement_bindings", []):
        rid = b["requirement"]
        if rid in bindings:
            rep["blocking"].append(f"{rid}: bound twice")
        if rid not in reqs:
            rep["blocking"].append(f"binding names {rid!r}, which is not a mandatory requirement of the bound profile(s)")
        bindings[rid] = b
    sel_cache = {}
    docs, doc_errors = _results_docs(cfg)
    from .evidence import confirmed as _confirmed
    for rid, r in sorted(reqs.items()):
        row = {"requirement": rid, "statement": r["statement"], "capabilities": r.get("required_capabilities", []),
               "constraints": r.get("project_constraints", []), "status": "unmapped"}
        rep["bindings"].append(row)
        b = bindings.get(rid)
        if b is None:
            rep["blocking"].append(f"{rid}: mandatory requirement is not mapped to shots or the project")
            continue
        row["scope"] = b["scope"]
        if b.get("waived_by_approval"):
            try:
                rec = Approvals.from_config(cfg).load(b["waived_by_approval"], kind="requirement_waiver", subject=rid, project_id=m.project_id)
                want = requirement_binding(ctx, m, rid)
                got = (rec.get("context") or {}).get("waiver_binding")
                if got != want:
                    diff = sorted(k for k in (want or {}) if (got or {}).get(k) != want.get(k)) if got else ["no waiver_binding (pre-B2 waiver)"]
                    raise ApprovalError(f"waiver is bound to different requirement content/profile/project ({', '.join(diff)})")
                row["status"] = "waived"; row["approval"] = b["waived_by_approval"]
            except ApprovalError as e:
                rep["blocking"].append(f"{rid}: waiver not valid: {e}"); row["status"] = "blocking"
            continue
        problems = []
        caps = list(r.get("required_capabilities", []))
        for c in caps:
            if c not in reg.caps:
                problems.append(f"unsatisfiable: capability {c!r} is in no capability registry")
            elif not any(e["capability"] == c and e.get("evidence_level") in ("measured", "observed") for e in reg.evidence):
                problems.append(f"unsatisfiable: capability {c!r} has no demonstrated evidence for any adapter")
        if r.get("scope") == "project" and b["scope"] != "project":
            problems.append("the profile scopes this requirement to the whole project; bind it with scope 'project'")
        if b["scope"] == "project":
            for c in r.get("project_constraints", []):
                ok, why = _constraint(c, m)
                if not ok:
                    problems.append(f"project constraint {c['kind']} not met: {why}")
            targets = list(shots)
        else:
            targets = b.get("shots") or []
            if not targets:
                problems.append("scope 'shots' needs a non-empty shots list")
            if r.get("project_constraints"):
                problems.append("requirement has project constraints; bind it with scope 'project'")
        unknown = [s for s in targets if s not in shots]
        if unknown:
            problems.append(f"binding names unknown shots {unknown}")
        engines = {}
        if caps:
            for sid in [s for s in targets if s in shots]:
                miss = [c for c in caps if c not in shots[sid].get("requires", [])]
                if miss:
                    problems.append(f"shot {sid} does not carry {miss} in its requires")
                    continue
                if sid not in sel_cache:
                    try:
                        n, prof, ad = P.select_engine(m, shots[sid], tier_s, cfg)
                        demo = reg.demonstrated(ad, prof, m, shots[sid])
                        sel_cache[sid] = {"engine": n, "adapter": ad.name, "adapter_version": ad.version,
                                          "recipe": reg.recipe_of(ad, prof), "demo": demo}
                    except ManifestError as e:
                        sel_cache[sid] = {"error": str(e)}
                sel = sel_cache[sid]
                if "error" in sel:
                    problems.append(f"shot {sid}: no engine with demonstrated {caps}: {sel['error'][:300]}")
                    continue
                if b.get("recipe") and sel["recipe"] != b["recipe"]:
                    problems.append(f"shot {sid}: selected recipe {sel['recipe']} is not the bound recipe {b['recipe']}")
                    continue
                unconf = [c for c in caps if not any(_confirmed(docs, e) for e in sel["demo"].get(c, []))]
                if unconf:
                    problems.append(f"shot {sid}: evidence for {unconf} ({sel['adapter']} {sel['adapter_version']} {sel['recipe']}) is not confirmed "
                                    f"by a passing recorded test result that names it (config test_results{'; ' + doc_errors[0] if doc_errors else ''})")
                    continue
                engines[sid] = {"engine": sel["engine"], "adapter": f"{sel['adapter']} {sel['adapter_version']}", "recipe": sel["recipe"],
                                "evidence": {c: sorted({e["test_id"] for e in sel["demo"].get(c, [])}) for c in caps}}
        row["shots"] = targets; row["engines"] = engines
        if problems:
            row["status"] = "blocking"; row["problems"] = problems
            rep["blocking"] += [f"{rid}: {p}" for p in problems]
        else:
            row["status"] = "satisfied"
    rep["ok"] = not rep["blocking"]
    return rep


def enforce(manifest, cfg, ctx, tier="final"):
    rep = check(manifest, cfg, ctx, tier)
    if rep.get("enforced") and rep["blocking"]:
        raise ProductionRequirementError("production mode: blocking reference requirements: " + "; ".join(rep["blocking"][:12]))
    return rep
