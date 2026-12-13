"""GitHub compatibility test RUNNER - ready to execute ONLY after the user's written authorization.

What it does (one job, one render task of the ORIGINAL orbit fixture; no reference material, no knowledge data):
  prepare  (offline) build the minimal repo tree in DIR/repo: uc/, engine_env/ (package.json + lockfile),
           fixtures/orbit + the tiny compat project (examples/gh-compat/project), registry/, schemas/, templates/,
           uc.config.github.json and .github/workflows/uc-compat.yml; plus DIR/compat_plan.json (task id, expected
           frames) from tools/github_compat_plan.py and, with --local-reference, a local render's content hash.
  run      push the tree as ONE commit to an EXISTING branch of the user's OWN repository (Git Data API),
           trigger the workflow by workflow_dispatch, poll until the run completes, download the artifact,
           verify it (record sha256 == chunk sha256, ffprobe decoded frame count/size/fps == plan, uc collect
           integrity checks, content hash vs the local reference) and record timings:
             queue (run created -> job started), setup (job start -> checkout/node done), ffmpeg install, npm ci,
             browser install, render, upload (from the job's own step timestamps and the in-job timings.json).
           Writes DIR/compat_result.json.

Credentials: a token from env GITHUB_TOKEN / UC_GITHUB_TOKEN or --token-file (fine-grained, this repo only:
contents read/write, actions read/write). The token is sent only in the Authorization header to the API host,
never printed, never written, stripped on redirects to other hosts, and redacted from every error message.
Refuses to run without --authorized "<the user's own words>". Nothing here was ever run against GitHub.

  python tools/github_compat_run.py prepare --config CFG --out DIR [--frames 10] [--local-reference]
  python tools/github_compat_run.py run --config CFG --out DIR --repo OWNER/NAME --branch main --authorized "..."
         [--api https://api.github.com] [--timeout-min 40] [--dry-run]"""
import argparse, base64, hashlib, io, json, os, secrets, shutil, subprocess, sys, time, urllib.error, urllib.parse, urllib.request, zipfile
from datetime import datetime
from pathlib import Path

UC = Path(__file__).resolve().parents[1]
WF_NAME = "uc_compat.yml"
PREFIX = "uc_compat"            # all code goes under this directory; the repository's other content is never touched
TREE = ["uc", "engine_env/package.json", "engine_env/package-lock.json", "engine_env/ffmpeg_pin.json", "fixtures/orbit",
        "registry", "schemas", "uc.config.github.json", "tools.lock.json", "tools/gh_gate.py", "tools/gh_setup_ffmpeg.sh"]


FORBID = [b"example-private", b"uc_os_local", b"552a0027", b"ghp_", b"github_pat_", b"gho_", b"ghs_", b"/workspace/"]       # + machine-specific markers via --forbid (e.g. private project ids)


class CompatError(Exception):
    pass


# ------------------------------------------------------------------ token handling
def _token(a):
    t = os.environ.get("UC_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not t and a.token_file:
        t = Path(a.token_file).read_text().strip()
    if not t:
        raise CompatError("no token: set UC_GITHUB_TOKEN/GITHUB_TOKEN or --token-file (never paste it into chat)")
    return t


class _StripAuth(urllib.request.HTTPRedirectHandler):
    """Artifact downloads redirect to a signed blob URL on another host: never forward the token there."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            for h in ("Authorization", "authorization"):
                new.headers.pop(h, None); new.unredirected_hdrs.pop(h, None)
        return new


class API:
    def __init__(self, base, token, log):
        self.base, self._t, self.log = base.rstrip("/"), token, log
        self.op = urllib.request.build_opener(_StripAuth())

    def _redact(self, s):
        return str(s).replace(self._t, "***") if self._t else str(s)

    def call(self, method, path, body=None, raw=False, ok=(200, 201, 204)):
        url = path if path.startswith("http") else self.base + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if urllib.parse.urlsplit(url).netloc == urllib.parse.urlsplit(self.base).netloc:
            req.add_header("Authorization", f"Bearer {self._t}")
        req.add_header("Accept", "application/vnd.github+json"); req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        self.log.append({"t": round(time.time(), 3), "method": method, "path": urllib.parse.urlsplit(url).path})
        try:
            with self.op.open(req, timeout=120) as r:
                b = r.read()
                if r.status not in ok:
                    raise CompatError(f"{method} {urllib.parse.urlsplit(url).path}: HTTP {r.status}")
                return b if raw else (json.loads(b) if b else {})
        except urllib.error.HTTPError as e:
            raise CompatError(self._redact(f"{method} {urllib.parse.urlsplit(url).path}: HTTP {e.code} {e.read()[:300]!r}"))
        except urllib.error.URLError as e:
            raise CompatError(self._redact(f"{method} {url}: {e.reason}"))


# ------------------------------------------------------------------ prepare (offline)
def prepare(a):
    out = Path(a.out).resolve(); repo = out / "repo"
    if repo.exists() and any(repo.iterdir()):
        raise CompatError(f"{repo} is not empty (refused; nothing deleted)")
    cmd = [sys.executable, str(UC / "tools" / "github_compat_plan.py"), "plan", "--config", a.config, "--out", str(out),
           "--frames", str(a.frames)] + (["--local-reference"] if a.local_reference else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise CompatError(f"compat plan failed: {r.stderr[-800:]}")
    repo.mkdir(parents=True, exist_ok=True); root = repo
    repo = root / PREFIX
    for rel in TREE:
        s = UC / rel
        if s.is_dir():
            shutil.copytree(s, repo / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        elif s.exists():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(s, repo / rel)
    (repo / "fixtures" / "knowledge").mkdir(parents=True, exist_ok=True)
    shutil.copy2(UC / "fixtures" / "knowledge" / "synthetic.py", repo / "fixtures" / "knowledge" / "synthetic.py")
    shutil.copytree(out / "project", repo / "examples" / "gh-compat" / "project")
    (root / ".github" / "workflows").mkdir(parents=True)
    shutil.copy2(UC / "templates" / "github_compat_workflow.yml", root / ".github" / "workflows" / WF_NAME)
    # the compat project is fixture mode bound to the synthetic niche: the runner needs the synthetic knowledge root
    subprocess.run([sys.executable, str(UC / "fixtures" / "knowledge" / "synthetic.py"), str(repo / "knowledge")], check=True)
    repo = root
    files = sorted(p for p in repo.rglob("*") if p.is_file())
    bad = [str(p.relative_to(repo)) for p in files if p.suffix.lower() in (".mp4", ".mkv", ".mov", ".webm")
           or any(x in p.read_bytes() for x in FORBID + [f.encode() for f in (a.forbid or [])])]
    if bad:
        raise CompatError(f"repo tree contains forbidden files/content: {bad[:5]}")
    man = {str(p.relative_to(repo)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (out / "repo_manifest.json").write_text(json.dumps(man, indent=1))
    plan = json.loads((out / "compat_plan.json").read_text())
    print(json.dumps({"repo_files": len(man), "repo_bytes": sum(p.stat().st_size for p in files), "task_id": plan["task_id"],
                      "frames": plan["frames"], "local_reference": bool(plan.get("local_reference"))}, indent=1))


# ------------------------------------------------------------------ run (remote; needs authorization)
def _ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def _git_blob_sha(b):
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()


def push(api, repo, branch, tree_dir, require_visibility=None, own=()):
    """ADD the prepared files as one commit ON TOP of the branch's current tree (base_tree): existing paths that are not
    part of the upload are kept untouched; an upload path that already exists with identical content is skipped; one
    that exists with DIFFERENT content stops the push (nothing is overwritten)."""
    info = api.call("GET", f"/repos/{repo}")
    if require_visibility and info.get("visibility") != require_visibility:
        raise CompatError(f"repository visibility is {info.get('visibility')!r}, required {require_visibility!r} (nothing pushed)")
    ref = api.call("GET", f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(branch)}")
    parent = ref["object"]["sha"]
    base_tree = api.call("GET", f"/repos/{repo}/git/commits/{parent}")["tree"]["sha"]
    existing_tree = api.call("GET", f"/repos/{repo}/git/trees/{base_tree}?recursive=1")
    if existing_tree.get("truncated"):
        raise CompatError("existing tree listing truncated; refusing to guess what exists (nothing pushed)")
    existing = {e["path"]: e for e in existing_tree.get("tree", [])}
    files = sorted(x for x in tree_dir.rglob("*") if x.is_file())
    entries, skipped, conflicts = [], [], []
    for p in files:
        rel = str(p.relative_to(tree_dir)).replace(os.sep, "/")
        e = existing.get(rel)
        if e is not None:
            if e.get("type") == "blob" and e.get("sha") == _git_blob_sha(p.read_bytes()):
                skipped.append(rel); continue
            if not (e.get("type") == "blob" and any(rel == o or rel.startswith(o.rstrip("/") + "/") for o in own)):
                conflicts.append(rel)        # v0.4.1: only paths this tool owns (--own) may be updated
        parts = rel.split("/")
        for k in range(1, len(parts)):              # a parent path that exists as a FILE would be replaced too
            if existing.get("/".join(parts[:k]), {}).get("type") == "blob":
                conflicts.append("/".join(parts[:k]))
    if conflicts:
        raise CompatError(f"paths already exist with different content (nothing pushed): {sorted(set(conflicts))[:10]}")
    for p in files:
        rel = str(p.relative_to(tree_dir)).replace(os.sep, "/")
        if rel in skipped:
            continue
        b = api.call("POST", f"/repos/{repo}/git/blobs", {"content": base64.b64encode(p.read_bytes()).decode(), "encoding": "base64"})
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": b["sha"]})
    res = {"parent": parent, "base_tree": base_tree, "visibility": info.get("visibility"), "existing_paths": sorted(existing),
           "added": len(entries), "skipped_identical": skipped, "files": len(entries)}
    if not entries:
        res["commit"] = parent; return res
    tree = api.call("POST", f"/repos/{repo}/git/trees", {"base_tree": base_tree, "tree": entries})   # ADD on top
    commit = api.call("POST", f"/repos/{repo}/git/commits", {"message": "uc compat test (original orbit fixture), added under uc_compat/", "tree": tree["sha"], "parents": [parent]})
    api.call("PATCH", f"/repos/{repo}/git/refs/heads/{urllib.parse.quote(branch)}", {"sha": commit["sha"], "force": False})
    res["commit"] = commit["sha"]; res["tree"] = tree["sha"]
    return res


def verify_artifact(zbytes, plan, work):
    d = work / "artifact"
    if d.exists():
        raise CompatError(f"{d} exists (refused)")
    d.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(zbytes)) as z:
        for n in z.namelist():
            if n.startswith("/") or ".." in Path(n).parts:
                raise CompatError(f"unsafe path in artifact zip: {n}")
        z.extractall(d)
    cs = [x for x in (d / "chunks").iterdir() if x.is_dir()] if (d / "chunks").is_dir() else []
    if len(cs) != 1:
        raise CompatError(f"artifact holds {len(cs)} chunk dirs, expected 1")
    c = cs[0]; tid = c.name
    rec = json.loads((c / "record.json").read_text())
    sha = hashlib.sha256((c / "chunk.mkv").read_bytes()).hexdigest()
    pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                                    "stream=width,height,avg_frame_rate,nb_read_frames", "-of", "json", str(c / "chunk.mkv")],
                                   capture_output=True, text=True).stdout)["streams"][0]
    checks = {"record_sha256_matches_chunk": rec.get("sha256") == sha, "task_id": rec.get("task_id") == tid, "task_id_equals_local_plan": tid == plan["task_id"],
              "decoded_frames": int(pr.get("nb_read_frames", -1)) == plan["frames"],
              "size": [pr.get("width"), pr.get("height")], "fps": pr.get("avg_frame_rate")}
    return d, rec, checks, (json.loads((d / "timings.json").read_text()) if (d / "timings.json").exists() else None)


def _framehashes(path):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "framehash", "-hash", "sha256", "-"],
                       capture_output=True, text=True, check=True)
    return [ln.split(",")[-1].strip() for ln in r.stdout.splitlines() if ln and not ln.startswith("#")]


def pixel_compare(local_chunk, remote_chunk):
    """Decoded-frame identity (per-frame sha256 of the decoded picture), plus max/mean absolute RGB difference and PSNR."""
    lh, rh = _framehashes(local_chunk), _framehashes(remote_chunk)
    dec = lambda p: subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                   capture_output=True, check=True).stdout
    a, b = dec(local_chunk), dec(remote_chunk)
    res = {"frames_local": len(lh), "frames_remote": len(rh), "per_frame_identical": [x == y for x, y in zip(lh, rh)],
           "local_frame_sha256": lh, "remote_frame_sha256": rh, "raw_bytes_equal": a == b}
    if len(a) == len(b) and a:
        mx, tot, nz = 0, 0, 0
        for x, y in zip(a, b):
            d = x - y if x >= y else y - x
            if d:
                nz += 1; tot += d
                if d > mx: mx = d
        res.update({"max_abs_diff": mx, "mean_abs_diff": round(tot / len(a), 6), "differing_samples": nz, "samples": len(a)})
        r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(local_chunk), "-i", str(remote_chunk), "-lavfi", "[0:v][1:v]psnr", "-f", "null", "-"],
                           capture_output=True, text=True)
        res["psnr_line"] = next((ln.split("] ", 1)[-1] for ln in r.stderr.splitlines() if "PSNR" in ln and "average" in ln), None)
    res["identical"] = bool(res["raw_bytes_equal"] and len(lh) == len(rh) and all(res["per_frame_identical"]))
    return res


def run(a):
    if not (a.authorized and len(a.authorized.strip()) >= 10):
        raise CompatError('refused: --authorized "<the user\'s own words authorizing this single run>" is required')
    out = Path(a.out).resolve(); plan = json.loads((out / "compat_plan.json").read_text()); repo_dir = out / "repo"
    if not repo_dir.is_dir():
        raise CompatError("run `prepare` first")
    tag = secrets.token_hex(8)
    steps = ["GET ref", "POST blobs x N", "POST tree", "POST commit", "PATCH ref", f"POST workflows/{WF_NAME}/dispatches",
             "GET runs (poll)", "GET jobs", "GET artifacts", "GET artifact zip"]
    if a.dry_run:
        print(json.dumps({"dry_run": True, "repo": a.repo, "branch": a.branch, "api": a.api, "planned_calls": steps,
                          "task_id": plan["task_id"], "run_tag": tag, "token_present": bool(os.environ.get("UC_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or a.token_file)}, indent=1))
        return
    log = []; api = API(a.api, _token(a), log)
    state_f = out / "run_state.json"
    if a.stage in ("all", "start"):
        if a.stage == "start" and state_f.exists():
            raise CompatError(f"{state_f} exists: a run was already started from this directory (use --stage finish)")
        res = {"schema": "uc.github_compat_result/1", "repo": a.repo, "branch": a.branch,
               "task_id": plan["task_id"], "run_tag": tag, "authorization": a.authorized}
        t0 = time.time()
        res["push"] = push(api, a.repo, a.branch, repo_dir, a.require_visibility, own=tuple(a.own or ())); res["push"]["wall_s"] = round(time.time() - t0, 2)
        t_dispatch = time.time()
        for i in range(12):            # a just-pushed workflow can take a few seconds to become dispatchable
            try:
                api.call("POST", f"/repos/{a.repo}/actions/workflows/{WF_NAME}/dispatches",
                         {"ref": a.branch, "inputs": {"task_ids": plan["task_id"], "run_tag": tag}}); break
            except CompatError as e:
                if i == 11 or not any(c in str(e) for c in ("HTTP 404", "HTTP 422")):
                    raise
                time.sleep(5)
        res["t0"], res["t_dispatch"] = t0, t_dispatch
        state_f.write_text(json.dumps(res, indent=1))
        if a.stage == "start":
            res["api_calls"] = log; state_f.write_text(json.dumps(res, indent=1))
            print(json.dumps({"started": True, "run_tag": tag, "commit": res["push"]["commit"], "added": res["push"]["added"]})); return
    else:
        res = json.loads(state_f.read_text()); log = res.pop("api_calls", []) + log; api.log = log
        tag, t0, t_dispatch = res["run_tag"], res["t0"], res["t_dispatch"]
    run_ = None; deadline = time.time() + a.timeout_min * 60
    while time.time() < deadline:
        rs = api.call("GET", f"/repos/{a.repo}/actions/workflows/{WF_NAME}/runs?event=workflow_dispatch&branch={urllib.parse.quote(a.branch)}&per_page=20")
        cand = [r for r in rs.get("workflow_runs", []) if tag in (r.get("display_title") or r.get("name") or "")]
        if cand:
            run_ = cand[0]
            if run_.get("status") == "completed":
                break
        time.sleep(a.poll_s)
    if a.stage == "finish" and (not run_ or run_.get("status") != "completed"):
        res["api_calls"] = log; state_f.write_text(json.dumps(res, indent=1))
        print(json.dumps({"completed": False, "status": (run_ or {}).get("status"), "run_id": (run_ or {}).get("id"),
                          "html_url": (run_ or {}).get("html_url")})); sys.exit(3)
    if not run_ or run_.get("status") != "completed":
        res["error"] = "run not completed before the timeout"; _save(out, res, log); raise CompatError(res["error"])
    res["run"] = {"id": run_["id"], "conclusion": run_.get("conclusion"), "html_url": run_.get("html_url")}
    jobs = api.call("GET", f"/repos/{a.repo}/actions/runs/{run_['id']}/jobs").get("jobs", [])
    job = jobs[0] if jobs else {}
    st = {s["name"]: (_ts(s.get("started_at")), _ts(s.get("completed_at"))) for s in job.get("steps", [])}
    def span(*names):
        v = [st[n] for n in names if n in st and st[n][0] and st[n][1]]
        return round(max(x[1] for x in v) - min(x[0] for x in v), 1) if v else None
    up = next((n for n in st if "upload-artifact" in n.lower() or n.lower().startswith("run actions/upload")), None)
    res["timings_s"] = {"dispatch_to_run_created": round(_ts(run_.get("created_at")) - t_dispatch, 1) if run_.get("created_at") else None,
                        "queue": round(_ts(job.get("started_at")) - _ts(run_.get("created_at")), 1) if job.get("started_at") else None,
                        "setup": span("Set up job", "Run actions/checkout@v4", "Run actions/setup-node@v4"),
                        "ffmpeg_install": span("Install ffmpeg"), "npm_ci": span("npm ci"), "browser_install": span("Install headless Chromium"),
                        "render": span("Render"), "upload": span(up) if up else None,
                        "job_total": round(_ts(job.get("completed_at")) - _ts(job.get("started_at")), 1) if job.get("completed_at") else None,
                        "wall_total": round(time.time() - t0, 1)}
    arts = api.call("GET", f"/repos/{a.repo}/actions/runs/{run_['id']}/artifacts").get("artifacts", [])
    art = next((x for x in arts if x["name"] == f"uc-compat-{tag}"), None)
    if not art:
        res["error"] = "artifact not found"; _save(out, res, log); raise CompatError(res["error"])
    z = api.call("GET", art["archive_download_url"], raw=True)
    res["artifact"] = {"bytes": len(z), "zip_sha256": hashlib.sha256(z).hexdigest()}
    d, rec, checks, in_job = verify_artifact(z, plan, out)
    res["verify"] = checks; res["in_job_timings"] = in_job
    if in_job:
        g = lambda k1, k2: round(in_job[k2] - in_job[k1], 1) if k1 in in_job and k2 in in_job else None
        res["in_job_timings_s"] = {"ffmpeg_install": g("ffmpeg_start", "ffmpeg_end"), "npm_ci": g("npm_ci_start", "npm_ci_end"),
                                   "browser_install": g("browser_start", "browser_end"), "render": g("render_start", "render_end")}
    r = subprocess.run([sys.executable, "-m", "uc", "--config", a.config, "collect", str(out / "project" / "project.json"),
                        "--from", str(d / "chunks")], cwd=str(UC), capture_output=True, text=True)
    res["collect"] = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {"error": r.stderr[-400:]}
    lc = Path(a.local_chunk) if a.local_chunk else None
    if lc and lc.exists():
        try:
            res["pixels"] = pixel_compare(lc, d / "chunks" / rec["task_id"] / "chunk.mkv")
        except Exception as e:
            res["pixels"] = {"error": str(e)[:300]}
    lr = (plan.get("local_reference") or {}).get("content_hash")
    res["determinism"] = None if not lr else ("identical" if rec.get("content_hash") == lr else "differs")
    res["passed"] = bool(res["run"]["conclusion"] == "success" and checks["record_sha256_matches_chunk"] and checks["task_id"] and checks["task_id_equals_local_plan"]
                         and checks["decoded_frames"] and res["collect"].get("imported"))
    _save(out, res, log)
    print(json.dumps({k: res.get(k) for k in ("passed", "run", "timings_s", "verify", "determinism")}, indent=1))


def _save(out, res, log):
    res["api_calls"] = log
    (out / "compat_result.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--config", required=True); p.add_argument("--out", required=True)
    p.add_argument("--frames", type=int, default=10); p.add_argument("--local-reference", action="store_true")
    p.add_argument("--forbid", action="append", help="extra byte strings that must not appear in the pushed tree (private ids)"); p.set_defaults(fn=prepare)
    r = sub.add_parser("run"); r.add_argument("--config", required=True); r.add_argument("--out", required=True)
    r.add_argument("--repo", required=True); r.add_argument("--branch", default="main"); r.add_argument("--authorized")
    r.add_argument("--api", default="https://api.github.com"); r.add_argument("--token-file"); r.add_argument("--timeout-min", type=float, default=40)
    r.add_argument("--poll-s", type=float, default=15); r.add_argument("--require-visibility", choices=["public", "private"]); r.add_argument("--stage", choices=["all", "start", "finish"], default="all", help="start = push + dispatch; finish = poll (bounded by --timeout-min) + collect"); r.add_argument("--local-chunk", help="local reference chunk for a decoded-pixel comparison"); r.add_argument("--dry-run", action="store_true")
    r.add_argument("--own", action="append", help="repo path prefix this tool owns and may UPDATE (e.g. uc_compat/, .github/workflows/uc_compat.yml)"); r.set_defaults(fn=run)
    a = ap.parse_args()
    try:
        a.fn(a)
    except CompatError as e:
        print(f"CompatError: {e}", file=sys.stderr); sys.exit(2)
