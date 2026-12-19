"""PRODUCTION render on GitHub Actions (v0.4.1). Runs only with the user's written authorization (--authorized).

  prepare  copy the code tree + ONE production project (manifest, original scene code/assets, authorized execution
           plan) into OUT/repo/core/examples/<project>/ (core code itself is NEVER uploaded from here), scan the upload set (private markers, tokens, media other than declared
           original assets), balance the plan's render tasks over <= 20 batches (by a per-task cost estimate) and
           write OUT/dispatch.json.
  start    push (adds/updates only core/examples/, core/registry_local/ and core/uc.config.render.json), dispatch the
           repository's own uc_render.yml. The repository's core/ and workflows are never written from here.
  finish   poll the run, record per-job timings (queue/setup/ffmpeg/npm/browser/gate/render/upload), download every
           batch artifact, verify chunk sha256 + decode, and `uc collect` them into the local store.

  python tools/gh_render_run.py prepare --config CFG --project MANIFEST --plan XP.json --out OUT [--cost COST.json]
         [--asset NAME ...] [--forbid TEXT ...]
  python tools/gh_render_run.py start  --out OUT --repo OWNER/NAME --branch main --authorized "..."
  python tools/gh_render_run.py finish --out OUT --repo OWNER/NAME --config CFG --project MANIFEST [--timeout-min 30]
Token: the Authorization header is supplied for the API host only (UC_GITHUB_TOKEN / gateway); artifact blob URLs
(302 to another host) are fetched without it."""
import argparse, hashlib, io, json, os, re, secrets, shutil, subprocess, sys, time, urllib.parse, urllib.request, zipfile
from pathlib import Path

UC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UC / "tools"))
from github_compat_run import API, CompatError, push, _ts  # noqa: E402

PREFIX, WF = "core", "uc_render.yml"
# one truth: the core is never copied from this machine. Only these repo paths may be added/updated by a render push;
# if the local core differs from the repo, nothing it would need is uploaded and the remote run uses the repo core.
OWN = (f"{PREFIX}/examples/", f"{PREFIX}/registry_local/", f"{PREFIX}/uc.config.render.json")
FORBID = [b"uc_os_local", b"552a0027", b"/workspace", b"ghp_", b"github_pat_", b"gho_", b"ghs_", b"ref-segment-a/v", b"REQUIREMENTS_AND_HARDEST", b"hardest-scene"]
MEDIA = {".mp4", ".mkv", ".mov", ".webm", ".png", ".jpg", ".jpeg", ".gif", ".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".webp", ".exr", ".hdr"}


def prepare(a):
    out = Path(a.out).resolve(); repo = out / "repo"; root = repo / PREFIX
    if repo.exists():
        raise CompatError(f"{repo} exists (refused)")
    root.mkdir(parents=True)
    proj = Path(a.project).resolve(); pd = proj.parent
    m = json.loads(proj.read_text()); name = m["project_id"]
    if not re.fullmatch(r"[a-z0-9_-]+", name):     # the workflow's input regex would reject it after dispatch (run 48991912171)
        raise CompatError(f"project_id {name!r} must match [a-z0-9_-]+ for the render workflow")
    dst = root / "examples" / name; dst.mkdir(parents=True)
    keep = ["project.json"]
    for e in m["engines"].values():          # the whole scene folder: it is all fingerprinted (threejs >= 1.2.0)
        if "scene" in e and not e["scene"].startswith("root:"):
            sd = (pd / e["scene"]).parent
            links = [p.relative_to(pd).as_posix() for p in sorted(sd.rglob("*")) if p.is_symlink()]
            if links:                        # a link could pull a private file into the public upload (and rglob skips linked dirs)
                raise CompatError(f"symbolic link in scene folder (refused): {', '.join(links)}")
            keep += [p.relative_to(pd).as_posix() for p in sorted(sd.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]
    for s in m["shots"]:
        keep += [v for k, v in s.get("data", {}).items() if k in ("timeline", "params")]
    used = {a for sh in m["shots"] for a in sh.get("assets", [])}      # render workers get only render inputs:
    keep += [x["path"] for x in m.get("assets", []) if x["id"] in used]   # no audio/narration or unused assets are uploaded
    for rel in dict.fromkeys(keep):
        if rel.startswith("root:") or Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise CompatError(f"project file {rel} is not project-relative (refused)")
        src = pd / rel                       # no link anywhere on the path, and the real file stays inside the project
        if any((pd / Path(*Path(rel).parts[:i + 1])).is_symlink() for i in range(len(Path(rel).parts))) or \
                pd.resolve() not in src.resolve().parents:
            raise CompatError(f"project file {rel} is a symbolic link or resolves outside the project (refused)")
        (dst / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(src, dst / rel, follow_symlinks=False)
    shutil.copy2(a.plan, dst / "execution_plan.json")
    cfg = json.loads((UC / "uc.config.github.json").read_text())
    regs = []
    for r in a.registry or []:
        (root / "registry_local").mkdir(exist_ok=True); shutil.copy2(r, root / "registry_local" / Path(r).name)
        regs.append(f"registry_local/{Path(r).name}")
    cfg["capability_registries"] = regs
    (root / "uc.config.render.json").write_text(json.dumps(cfg, indent=1))
    # upload-set scan
    allowed_media = {str(dst / x["path"]) for x in m.get("assets", []) if x["id"] in used}
    files = sorted(p for p in repo.rglob("*") if p.is_file())
    bad = []
    for p in files:
        b = p.read_bytes()
        hits = [f.decode() for f in FORBID + [x.encode() for x in (a.forbid or [])] if f in b]
        if hits:
            bad.append((str(p.relative_to(repo)), hits))
        if p.suffix.lower() in MEDIA and str(p) not in allowed_media:
            bad.append((str(p.relative_to(repo)), ["media file not declared as an original asset"]))
    if bad:
        raise CompatError(f"upload set refused: {bad[:8]}")
    # batches: balance render tasks by cost
    xp = json.loads(Path(a.plan).read_text())
    ids = xp["render_task_ids"]
    if a.config:   # reuse: never dispatch a task the local store already holds
        r = subprocess.run([sys.executable, "-m", "uc", "--config", a.config, "plan", a.project, "--tier", xp["tier"]], cwd=str(UC), capture_output=True, text=True)
        done = {t["task_id"] for t in json.loads(r.stdout)["render"] if t["state"] in ("rendered", "published", "done")}
        ids = [t for t in ids if t not in done]
        if not ids:
            raise CompatError("every render task is already in the local store; nothing to dispatch")
    cost = json.loads(Path(a.cost).read_text()) if a.cost else {}
    nb = min(20, len(ids)); loads = [[0.0, []] for _ in range(nb)]
    for tid in sorted(ids, key=lambda t: -cost.get(t, 1.0)):
        b = min(loads, key=lambda x: x[0]); b[0] += cost.get(tid, 1.0); b[1].append(tid)
    order = {t: i for i, t in enumerate(ids)}
    matrix = {"include": [{"batch": i, "task_ids": ",".join(sorted(b[1], key=order.get))} for i, b in enumerate(loads)]}
    disp = {"project": f"examples/{name}/project.json", "plan": f"examples/{name}/execution_plan.json", "matrix": matrix, "tier": xp["tier"],
            "batch_cost": [round(b[0], 1) for b in loads], "plan_id": xp["plan_id"],
            "upload_files": len(files), "upload_bytes": sum(p.stat().st_size for p in files),
            "upload_manifest": {str(p.relative_to(repo)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    (out / "dispatch.json").write_text(json.dumps(disp, indent=1))
    print(json.dumps({k: disp[k] for k in ("project", "matrix", "batch_cost", "upload_files", "upload_bytes")}, indent=1))


def start(a):
    out = Path(a.out).resolve(); d = json.loads((out / "dispatch.json").read_text())
    if not (a.authorized and len(a.authorized) >= 10):
        raise CompatError("refused: --authorized is required")
    if (out / "run_state.json").exists():
        raise CompatError("a run was already started from this directory")
    log = []; api = API(a.api, os.environ.get("UC_GITHUB_TOKEN", "gateway"), log)
    tag = secrets.token_hex(8); t0 = time.time()
    p = push(api, a.repo, a.branch, out / "repo", "public", own=OWN)
    td = time.time()
    for i in range(12):
        try:
            api.call("POST", f"/repos/{a.repo}/actions/workflows/{WF}/dispatches", {"ref": a.branch, "inputs": {
                "matrix": json.dumps(d["matrix"]), "run_tag": tag, "project": d["project"], "plan": d["plan"]}}); break
        except CompatError as e:
            if i == 11 or not any(c in str(e) for c in ("HTTP 404", "HTTP 422")):
                raise
            time.sleep(5)
    st = {"run_tag": tag, "t0": t0, "t_dispatch": td, "push": {k: p[k] for k in ("commit", "added", "skipped_identical", "parent")},
          "push_wall_s": round(td - t0, 1), "authorization": a.authorized}
    (out / "run_state.json").write_text(json.dumps(st, indent=1))
    print(json.dumps({"started": True, "run_tag": tag, "commit": p["commit"], "added": p["added"]}))


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url), timeout=300) as r:
        return r.read()


def finish(a):
    out = Path(a.out).resolve(); st = json.loads((out / "run_state.json").read_text()); d = json.loads((out / "dispatch.json").read_text())
    log = []; api = API(a.api, os.environ.get("UC_GITHUB_TOKEN", "gateway"), log)
    deadline = time.time() + a.timeout_min * 60; run = None
    while time.time() < deadline:
        rs = api.call("GET", f"/repos/{a.repo}/actions/workflows/{WF}/runs?event=workflow_dispatch&per_page=20")
        c = [r for r in rs.get("workflow_runs", []) if st["run_tag"] in (r.get("display_title") or "")]
        run = c[0] if c else None
        if run and run.get("status") == "completed":
            break
        time.sleep(a.poll_s)
    jobs = api.call("GET", f"/repos/{a.repo}/actions/runs/{run['id']}/jobs?per_page=50").get("jobs", []) if run else []
    jt = []
    for j in jobs:
        s = {x["name"]: (_ts(x.get("started_at")), _ts(x.get("completed_at"))) for x in j.get("steps", [])}
        span = lambda *n: round(sum(s[k][1] - s[k][0] for k in n if k in s and s[k][0] and s[k][1]), 1)
        jt.append({"name": j["name"], "status": j.get("status"), "conclusion": j.get("conclusion"),
                   "queue_s": round(_ts(j["started_at"]) - _ts(run["created_at"]), 1) if j.get("started_at") else None,
                   "setup_s": span("Set up job", "Run actions/checkout@v4", "Run actions/setup-node@v4", "Cache pinned ffmpeg", "Cache Playwright browsers"),
                   "ffmpeg_s": span("Install ffmpeg"), "npm_ci_s": span("npm ci"), "browser_s": span("Install headless Chromium"),
                   "gate_s": span("Task-id gate (production; fails closed before rendering)"), "render_s": span("Render"),
                   "upload_s": span(*[k for k in s if "upload-artifact" in k]),
                   "job_total_s": round(_ts(j["completed_at"]) - _ts(j["started_at"]), 1) if j.get("completed_at") else None})
    res = {"run": {"id": run["id"], "html_url": run["html_url"], "status": run["status"], "conclusion": run.get("conclusion")} if run else None,
           "jobs": jt, "wall_dispatch_to_complete_s": round(_ts(run["updated_at"]) - st["t_dispatch"], 1) if run else None}
    if run and run["status"] == "completed":
        arts = api.call("GET", f"/repos/{a.repo}/actions/runs/{run['id']}/artifacts?per_page=50").get("artifacts", [])
        coll = out / "chunks"; coll.mkdir(exist_ok=True); res["artifacts"] = []
        for art in sorted(arts, key=lambda x: x["name"]):
            t0 = time.time()
            req = urllib.request.Request(f"{a.api}/repos/{a.repo}/actions/artifacts/{art['id']}/zip", method="GET")
            loc = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{redirect_url}", "-H", "Accept: application/vnd.github+json",
                                  f"{a.api}/repos/{a.repo}/actions/artifacts/{art['id']}/zip"], capture_output=True, text=True).stdout.strip()
            z = _get(loc)
            ad = out / "artifacts" / art["name"]; ad.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(io.BytesIO(z)) as zz:
                for n in zz.namelist():
                    if n.startswith("/") or ".." in Path(n).parts:
                        raise CompatError(f"unsafe path in artifact: {n}")
                zz.extractall(ad)
            chk = []
            for c in sorted((ad / "chunks").iterdir()) if (ad / "chunks").exists() else []:
                rec = json.loads((c / "record.json").read_text()); sha = hashlib.sha256((c / "chunk.mkv").read_bytes()).hexdigest()
                dec = subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(c / "chunk.mkv"), "-f", "null", "-"], capture_output=True, text=True)
                chk.append({"task_id": c.name, "sha_ok": sha == rec.get("sha256"), "decode_ok": dec.returncode == 0 and not dec.stderr.strip(),
                            "frames": rec.get("frames")})
                if not (coll / c.name).exists():
                    shutil.copytree(c, coll / c.name)
            res["artifacts"].append({"name": art["name"], "bytes": len(z), "download_s": round(time.time() - t0, 1), "chunks": chk,
                                     "timings": json.loads((ad / "timings.json").read_text()) if (ad / "timings.json").exists() else None,
                                     "gate": json.loads((ad / "task_ids.json").read_text()) if (ad / "task_ids.json").exists() else None})
        r = subprocess.run([sys.executable, "-m", "uc", "--config", a.config, "collect", a.project, "--from", str(coll), "--tier", json.loads((out / "dispatch.json").read_text()).get("tier", "final")], cwd=str(UC), capture_output=True, text=True)
        res["collect"] = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {"error": r.stderr[-600:]}
    (out / "render_result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({"run": res["run"], "jobs": jt, "collect": res.get("collect", {}).get("imported") if isinstance(res.get("collect"), dict) else None}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--project", required=True); p.add_argument("--plan", required=True)
    p.add_argument("--out", required=True); p.add_argument("--cost"); p.add_argument("--registry", action="append")
    p.add_argument("--config", help="local config: skip tasks already rendered in the local store")
    p.add_argument("--forbid", action="append"); p.set_defaults(fn=prepare)
    s = sub.add_parser("start"); s.add_argument("--out", required=True); s.add_argument("--repo", required=True)
    s.add_argument("--branch", default="main"); s.add_argument("--authorized"); s.add_argument("--api", default="https://api.github.com"); s.set_defaults(fn=start)
    f = sub.add_parser("finish"); f.add_argument("--out", required=True); f.add_argument("--repo", required=True)
    f.add_argument("--config", required=True); f.add_argument("--project", required=True); f.add_argument("--api", default="https://api.github.com")
    f.add_argument("--timeout-min", type=float, default=1.5); f.add_argument("--poll-s", type=float, default=15); f.set_defaults(fn=finish)
    a = ap.parse_args()
    try:
        a.fn(a)
    except CompatError as e:
        print(f"CompatError: {e}", file=sys.stderr); sys.exit(2)
