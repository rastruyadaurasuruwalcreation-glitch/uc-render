"""Remote task-id gate (v0.4.1). Runs on a GitHub runner BEFORE any rendering.

Builds the plan from the checked-out repository (pinned ffmpeg, installed engine env) and compares the render task
ids the dispatcher computed locally with the ids this machine computes:

  production  every dispatched id must be a render task of the remote plan (and, with --plan, of the authorized
              execution plan). Any mismatch -> writes out/task_ids.json with match=false and EXITS 3 (fail closed:
              nothing renders).
  compat      test mode only: records the comparison and continues; prints the ids to render (the dispatched ids
              when they match, otherwise the remote plan's own ids, labelled in task_ids.json).

  python tools/gh_gate.py --config CFG --project MANIFEST --tier final --dispatched r_..,r_.. --mode production
         [--plan EXECUTION_PLAN.json] [--out out/task_ids.json]
stdout (last line): the comma-separated ids the caller must render."""
import argparse, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TID = re.compile(r"^r_[0-9a-f]{24}$")


def gate(cfg_path, project, tier, dispatched, mode, plan_file=None):
    from uc.config import Config
    from uc.manifest import Manifest
    from uc import plan as P
    from uc.util import ffmpeg_version
    if mode not in ("production", "compat"):
        raise SystemExit("mode must be production or compat")
    want = [x for x in dispatched.split(",") if x]
    if not want or not all(TID.match(x) for x in want):
        return {"match": False, "reason": "malformed dispatched ids", "mode": mode}, None
    cfg = Config(cfg_path)
    m = Manifest(project, cfg)
    pl = P.build(m, cfg, tier)
    remote = [t["task_id"] for t in pl["render"]]
    rec = {"mode": mode, "dispatched": want, "remote_render_ids": remote, "ffmpeg": ffmpeg_version(),
           "engine_fp_sha": sorted({t["engine_fp_sha"] for t in pl["render"]})}
    missing = sorted(set(want) - set(remote))
    probs = [f"dispatched ids not in the remote plan: {missing}"] if missing else []
    if plan_file:
        xp = json.loads(Path(plan_file).read_text())
        if xp.get("render_task_ids") != remote:
            probs.append("remote plan ids differ from the authorized execution plan")
        rec["execution_plan"] = xp.get("plan_id")
    rec["match"] = not probs
    rec["problems"] = probs
    if rec["match"]:
        return rec, want
    if mode == "compat":
        # test mode: render the remote plan's own tasks covering the same frames, clearly labelled
        rec["rendering"] = "remote_plan_ids (MISMATCH, compat mode only)"
        return rec, remote if len(want) == len(remote) else None
    return rec, None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True); ap.add_argument("--project", required=True)
    ap.add_argument("--tier", default="final"); ap.add_argument("--dispatched", required=True)
    ap.add_argument("--mode", required=True, choices=["production", "compat"]); ap.add_argument("--plan")
    ap.add_argument("--out", default="out/task_ids.json")
    a = ap.parse_args(argv)
    rec, ids = gate(a.config, a.project, a.tier, a.dispatched, a.mode, a.plan)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(rec, indent=1))
    print(json.dumps(rec), file=sys.stderr)
    if ids is None:
        print("GATE: task id mismatch -> refusing to render (fail closed)", file=sys.stderr)
        return 3
    print(",".join(ids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
