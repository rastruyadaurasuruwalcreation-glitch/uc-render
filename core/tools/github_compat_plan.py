"""Bounded GitHub compatibility test: PLAN AND OFFLINE COMPARE ONLY. This script never contacts GitHub,
creates repositories, requests tokens or triggers workflows. Running the remote half needs the user's
separate written authorization and the prerequisites in docs/GITHUB_READINESS.md.

Scope (deliberately tiny): the original orbit fixture (fixtures/orbit, no reference material), shot S1 cut to
FRAMES frames, final tier, ONE render task, ONE job. Expected artifact: one FFV1 chunk of ~10 frames at 640x360
(estimate < 15 MB) plus its record, kept 1 day. Far below the 500 MB Free-plan artifact allowance, so no live
collector is needed for this run (a collector loop matters only when accrued artifacts approach the limit).

  python tools/github_compat_plan.py plan    --config CFG --out DIR [--frames 10] [--local-reference]
      writes DIR/project/ (tiny manifest + timeline), DIR/compat_plan.json (task id, task-key sha, engine
      fingerprint sha, expected frames, budget, the exact workflow_dispatch inputs) and, with
      --local-reference, renders the single task locally and records its content hash.
  python tools/github_compat_plan.py compare --config CFG --out DIR --artifacts DOWNLOADED_DIR
      offline: `uc collect` the downloaded artifact into the plan's data root; reports
      id match / fingerprint match / content-hash identity (identical -> cross-machine determinism shown for
      this fixture; mismatch -> the collector flags duplicate_mismatch, never a silent replacement)."""
import argparse, json, subprocess, sys
from pathlib import Path

UC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UC))


def _uc(cfg, *a, check=True):
    r = subprocess.run([sys.executable, "-m", "uc", "--config", str(cfg), *a], cwd=str(UC), capture_output=True, text=True)
    if check and r.returncode:
        raise SystemExit(f"uc {' '.join(a)} failed: {r.stderr[-800:]}")
    return r


def plan(a):
    out = Path(a.out).resolve(); proj = out / "project"; proj.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(UC / "fixtures/orbit/make_fixture.py"), str(proj), "a"], check=True)
    m = json.loads((UC / "fixtures/projects/fixture_a.project.json").read_text())
    m.update(project_id="gh-compat-orbit", captions=None)
    m["shots"] = [dict(m["shots"][0], frames=[0, a.frames - 1])]
    m["chunking"] = {"mode": "fixed", "frames": a.frames}
    (proj / "project.json").write_text(json.dumps(m, indent=1))
    from uc.config import Config
    from uc.manifest import Manifest
    from uc import plan as P
    from uc.util import hash_obj
    cfg = Config(a.config); man = Manifest(proj / "project.json", cfg)
    pl = P.build(man, cfg, "final")
    assert len(pl["render"]) == 1, "compat plan must be a single render task"
    t = pl["render"][0]
    est = a.frames * 1.5e6
    doc = {"schema": "uc.github_compat_plan/1", "fixture": "fixtures/orbit (original, no reference material)", "tier": "final",
           "jobs": 1, "render_tasks": 1, "task_id": t["task_id"], "task_key_sha": hash_obj(t["_key"]), "engine_fp_sha": t["engine_fp_sha"],
           "adapter": f"{t['adapter']} {t['adapter_version']}", "frames": len(t["frames"]),
           "budget": {"artifact_bytes_estimate": int(est), "artifact_retention_days": 1, "free_plan_artifact_allowance_bytes": 500 * 1024 ** 2,
                      "collector_needed": est > 0.5 * 500 * 1024 ** 2, "runner_minutes_estimate": 10},
           "workflow_dispatch_inputs": {"project": "examples/gh-compat/project.json", "tier": "final",
                                        "matrix": json.dumps({"include": [{"batch": 0, "task_ids": t["task_id"]}]})},
           "remote_preconditions": ["user's written authorization for this single run", "user's own repository",
                                    "token via Hark secure form, least privilege, never in chat", "fail-closed step removed only in that repo"],
           "executed_remotely": False}
    if a.local_reference:
        r = _uc(a.config, "run-tasks", str(proj / "project.json"), "--task-ids", t["task_id"])
        from uc.store import Store
        from uc.util import read_json
        st = Store(cfg, man.project_id)
        doc["local_reference"] = {"content_hash": read_json(st.tdir(t["task_id"]) / "verified.json")["content_hash"],
                                  "result": json.loads(r.stdout.strip().splitlines()[-1])}
    (out / "compat_plan.json").write_text(json.dumps(doc, indent=1))
    print(json.dumps({k: doc[k] for k in ("task_id", "frames", "budget", "executed_remotely")}, indent=1))


def compare(a):
    out = Path(a.out).resolve(); doc = json.loads((out / "compat_plan.json").read_text())
    r = _uc(a.config, "collect", str(out / "project" / "project.json"), "--from", a.artifacts, check=False)
    rep = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    print(json.dumps({"task_id": doc["task_id"], "collect": rep, "local_reference": doc.get("local_reference", {}).get("content_hash")}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("--config", required=True); p.add_argument("--out", required=True)
    p.add_argument("--frames", type=int, default=10); p.add_argument("--local-reference", action="store_true"); p.set_defaults(fn=plan)
    c = sub.add_parser("compare"); c.add_argument("--config", required=True); c.add_argument("--out", required=True)
    c.add_argument("--artifacts", required=True); c.set_defaults(fn=compare)
    a = ap.parse_args(); a.fn(a)
