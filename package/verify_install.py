"""Install check for the Universal Creator Hark package (stdlib only). Stops at the first failing stage and names
every missing or changed file before any work starts.
  python3 verify_install.py [--package-dir DIR] [--repo-dir FORK_CHECKOUT] [--repo OWNER/NAME] [--report OUT.json]
Stages: 1 integrity (every manifest file present, sha256 and size match)  2 skills (4 skills, frontmatter)
        3 core (REQUIRED: the fork's executable core = every pinned core/ file and workflow, sha256 match, and no extra
          core files; project data paths excluded)
        4 niche template (instantiates in a temp folder, niche.json validates against the PINNED core schema)
        5 github (REQUIRED for readiness, --repo: the request must be authenticated (GET /user 200; in Hark run the
          command with the operator's GitHub connection as shell credentials - no token is read or written here), push
          permission on the repo, Actions enabled, the 3 pinned workflows present on its default branch)
Result: package_ok = stages 1-4 pass; ready = package_ok and stage 5 pass. A skipped stage is never a pass.
Exit 0 = ready (or package_ok with --package-only); 3 = package ok but NOT ready; 2 = a stage failed (names files)."""
import argparse, hashlib, json, re, shutil, subprocess, sys, tempfile, urllib.error, urllib.request
from pathlib import Path


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def stage_integrity(pkg, man):
    missing, changed = [], []
    for f in man["files"]:
        p = pkg / f["path"]
        if not p.is_file():
            missing.append(f["path"])
        elif p.stat().st_size != f["size"] or sha(p) != f["sha256"]:
            changed.append({"path": f["path"], "expected_sha256": f["sha256"], "got_sha256": sha(p)})
    listed = {f["path"] for f in man["files"]} | {"PACKAGE_MANIFEST.json"}
    extra = sorted(p.relative_to(pkg).as_posix() for p in pkg.rglob("*") if p.is_file() and p.relative_to(pkg).as_posix() not in listed)
    return {"ok": not missing and not changed, "missing": missing, "changed": changed, "unlisted_extra": extra,
            "checked": len(man["files"])}


def stage_skills(pkg, man):
    found, bad = [], []
    for s in man["skills"]:
        p = pkg / "skills" / s / "SKILL.md"; t = p.read_text(encoding="utf-8")
        m = re.match(r"^---\nname: ([a-z0-9-]+)\ndescription: (.+?)\n---\n", t, re.S)
        (found if m and m.group(1) == s else bad).append(s)
    return {"ok": not bad and len(found) == len(man["skills"]), "skills": found, "bad": bad}


def stage_core(repo, man):
    pin = man["core"]
    if repo is None:
        return {"ok": False, "missing": ["--repo-dir (checkout of the operator's fork) not given"], "changed": []}
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    missing = [r["path"] for r in pin["files"] if not (repo / r["path"]).is_file()]
    changed = [r["path"] for r in pin["files"] if (repo / r["path"]).is_file() and sha(repo / r["path"]) != r["sha256"]]
    pinned = {r["path"] for r in pin["files"]}; skip = set(pin.get("skip_dirs", [])); data = tuple(pin.get("project_data_excluded", []))
    present = [p.relative_to(repo).as_posix() for p in sorted((repo / "core").rglob("*")) if p.is_file() and not (skip & set(p.relative_to(repo).parts))]
    present += [p.relative_to(repo).as_posix() for p in sorted((repo / ".github" / "workflows").glob("*.yml"))]
    added = [p for p in present if p not in pinned and not p.startswith(data)]
    return {"ok": not missing and not changed and not added, "repo_head": head or None, "pinned_commit": pin["commit"],
            "head_is_pinned_commit": head == pin["commit"], "missing": missing, "changed": changed, "added": added,
            "checked": len(pin["files"])}


def stage_niche(pkg, repo):
    tmp = Path(tempfile.mkdtemp(prefix="uc_niche_")) / "test-niche"
    shutil.copytree(pkg / "niche_template", tmp)
    for p in tmp.rglob("*"):
        if p.is_file():
            p.write_text(p.read_text(encoding="utf-8").replace("<niche_id>", "test-niche").replace("<YYYY-MM-DD>", "2026-01-01"), encoding="utf-8")
    leftovers = sorted(p.name for p in tmp.rglob("*") if p.is_file() and "<niche_id>" in p.read_text(encoding="utf-8"))
    res = {"files": sorted(p.name for p in tmp.iterdir()), "placeholders_left": leftovers}
    if repo is not None:
        sys.path.insert(0, str(repo / "core"))
        from uc.jsonschema_lite import check
        errs = check(json.loads((tmp / "niche.json").read_text()), "niche.v1.schema.json")
        res["niche_json_vs_pinned_schema"] = errs or "valid"
        res["ok"] = not errs and not leftovers
    else:
        res["ok"] = not leftovers
    shutil.rmtree(tmp.parent)
    return res


def stage_github(repo_name, man):
    if not repo_name:
        return {"ok": None, "skipped": "no --repo given: operational readiness NOT established"}
    def get(path):
        r = urllib.request.Request("https://api.github.com" + path, headers={"Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(r, timeout=30) as f:
            return json.loads(f.read())
    try:
        user = get("/user")                 # 401 unless the request carries the operator's authorised connection
    except urllib.error.HTTPError as e:
        return {"ok": False, "authenticated": False, "error": f"GET /user HTTP {e.code}: run with the operator's GitHub connection"}
    except Exception as e:
        return {"ok": False, "authenticated": False, "error": f"{type(e).__name__}: {e}"}
    try:
        info = get(f"/repos/{repo_name}")
        wf = {w["path"] for w in get(f"/repos/{repo_name}/actions/workflows")["workflows"] if w.get("state") == "active"}
    except Exception as e:
        return {"ok": False, "authenticated": True, "error": f"{type(e).__name__}: {e}"}
    try:                                    # needs Administration:read; a minimal fine-grained token gets 403
        enabled, how = get(f"/repos/{repo_name}/actions/permissions").get("enabled") is True, "actions/permissions"
    except urllib.error.HTTPError as e:
        enabled, how = None, f"actions/permissions HTTP {e.code}; Actions treated as enabled only if every pinned workflow is active"
    need = sorted(r["path"] for r in man["core"]["files"] if r["path"].startswith(".github/workflows/"))
    push = bool(info.get("permissions", {}).get("push")); miss = [w for w in need if w not in wf]
    actions_ok = enabled if enabled is not None else (bool(need) and not miss)
    return {"ok": push and actions_ok and not miss, "authenticated": True, "account": user.get("login"),
            "push": push, "actions_enabled": actions_ok, "actions_evidence": how, "workflows_active": sorted(wf & set(need)),
            "workflows_missing": miss, "fork": info.get("fork"), "visibility": info.get("visibility")}


def main():
    a = argparse.ArgumentParser(); a.add_argument("--package-dir", default=str(Path(__file__).resolve().parent))
    a.add_argument("--repo-dir"); a.add_argument("--repo"); a.add_argument("--report")
    a.add_argument("--package-only", action="store_true", help="exit 0 when the package is ok even if readiness is not established")
    a = a.parse_args()
    pkg = Path(a.package_dir).resolve(); repo = Path(a.repo_dir).resolve() if a.repo_dir else None
    report = {"schema": "uc.install_report/1", "package_dir": pkg.name, "stages": {}}
    mp = pkg / "PACKAGE_MANIFEST.json"
    if not mp.is_file():
        report.update(package_ok=False, ready=False, stopped_at="integrity", stages={"integrity": {"ok": False, "missing": ["PACKAGE_MANIFEST.json"]}})
    else:
        man = json.loads(mp.read_text()); report["package"] = {k: man[k] for k in ("name", "version")}
        report["core_commit"] = man["core"]["commit"]
        report.update(package_ok=False, ready=False, stopped_at=None)
        for name, fn in (("integrity", lambda: stage_integrity(pkg, man)), ("skills", lambda: stage_skills(pkg, man)),
                         ("core", lambda: stage_core(repo, man)), ("niche_template", lambda: stage_niche(pkg, repo))):
            r = fn(); report["stages"][name] = r
            if r.get("ok") is not True:
                report["stopped_at"] = name; break
        else:
            report["package_ok"] = True
            g = report["stages"]["github"] = stage_github(a.repo, man)
            report["ready"] = g.get("ok") is True
            if not report["ready"]:
                report["not_ready_because"] = g.get("skipped") or g.get("error") or {k: g[k] for k in ("push", "actions_enabled", "workflows_missing") if k in g}
    out = json.dumps(report, indent=1)
    if a.report:
        Path(a.report).write_text(out + "\n")
    print(out)
    if not report["package_ok"]:
        st = report["stages"].get(report["stopped_at"], {})
        names = st.get("missing", []) + [c["path"] if isinstance(c, dict) else c for c in st.get("changed", [])] + st.get("added", [])
        print(f"INSTALL CHECK FAILED at stage '{report['stopped_at']}'" + (f": {', '.join(names)}" if names else ""), file=sys.stderr)
        sys.exit(2)
    if not report["ready"]:
        print(f"PACKAGE OK, NOT READY: {report['not_ready_because']}", file=sys.stderr)
        sys.exit(0 if a.package_only else 3)
    sys.exit(0)


if __name__ == "__main__":
    main()
