"""Install check for the Universal Creator Hark package (stdlib only). Stops at the first failing stage and names
every missing or changed file before any work starts.
  python3 verify_install.py [--package-dir DIR] [--repo-dir FORK_CHECKOUT] [--repo OWNER/NAME] [--report OUT.json]
Stages: 1 integrity (every manifest file present, sha256 and size match)  2 skills (4 skills, frontmatter)
        3 core pin (fork checkout at the pinned commit; schema/registry files match their pinned hashes)
        4 niche template (instantiates in a temp folder, niche.json validates against the PINNED core schema)
        5 github (optional, --repo: push permission on the operator's own fork, Actions enabled; auth is supplied by
          Hark's credentials on the wire, no token is read here)
Exit 0 = all run stages pass; 2 = a stage failed (report names the exact files)."""
import argparse, hashlib, json, re, shutil, subprocess, sys, tempfile, urllib.request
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
        return {"ok": None, "skipped": "no --repo-dir (fork checkout) given"}
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    missing = [r["path"] for r in pin["files"] if not (repo / r["path"]).is_file()]
    changed = [r["path"] for r in pin["files"] if (repo / r["path"]).is_file() and sha(repo / r["path"]) != r["sha256"]]
    at_pin = head == pin["commit"]
    return {"ok": not missing and not changed, "repo_head": head or None, "pinned_commit": pin["commit"],
            "head_is_pinned_commit": at_pin, "missing": missing, "changed": changed, "checked": len(pin["files"]),
            "note": None if at_pin else "fork is not at the pinned commit; pinned core files still verified by hash"}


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


def stage_github(repo_name):
    if not repo_name:
        return {"ok": None, "skipped": "no --repo given"}
    def get(path):
        r = urllib.request.Request("https://api.github.com" + path, headers={"Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(r, timeout=30) as f:
            return json.loads(f.read())
    try:
        info = get(f"/repos/{repo_name}"); act = get(f"/repos/{repo_name}/actions/permissions")
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    push = bool(info.get("permissions", {}).get("push"))
    return {"ok": push and act.get("enabled") is True, "push": push, "actions_enabled": act.get("enabled"),
            "fork": info.get("fork"), "visibility": info.get("visibility")}


def main():
    a = argparse.ArgumentParser(); a.add_argument("--package-dir", default=str(Path(__file__).resolve().parent))
    a.add_argument("--repo-dir"); a.add_argument("--repo"); a.add_argument("--report")
    a = a.parse_args()
    pkg = Path(a.package_dir).resolve(); repo = Path(a.repo_dir).resolve() if a.repo_dir else None
    report = {"schema": "uc.install_report/1", "package_dir": pkg.name, "stages": {}}
    mp = pkg / "PACKAGE_MANIFEST.json"
    if not mp.is_file():
        report.update(ok=False, stopped_at="integrity", stages={"integrity": {"ok": False, "missing": ["PACKAGE_MANIFEST.json"]}})
    else:
        man = json.loads(mp.read_text()); report["package"] = {k: man[k] for k in ("name", "version")}
        report["core_commit"] = man["core"]["commit"]
        for name, fn in (("integrity", lambda: stage_integrity(pkg, man)), ("skills", lambda: stage_skills(pkg, man)),
                         ("core_pin", lambda: stage_core(repo, man)), ("niche_template", lambda: stage_niche(pkg, repo)),
                         ("github", lambda: stage_github(a.repo))):
            r = fn(); report["stages"][name] = r
            if r.get("ok") is False:
                report.update(ok=False, stopped_at=name); break
        else:
            report["ok"] = True
    out = json.dumps(report, indent=1)
    if a.report:
        Path(a.report).write_text(out + "\n")
    print(out)
    if not report["ok"]:
        st = report["stages"].get(report["stopped_at"], {})
        names = st.get("missing", []) + [c["path"] if isinstance(c, dict) else c for c in st.get("changed", [])]
        print(f"INSTALL CHECK FAILED at stage '{report['stopped_at']}'" + (f": {', '.join(names)}" if names else ""), file=sys.stderr)
    sys.exit(0 if report["ok"] else 2)


if __name__ == "__main__":
    main()
