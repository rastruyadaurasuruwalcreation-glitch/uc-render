"""Tamper test for the install check (run by package.yml and by hand): copy a package, delete one listed file and change
another, run verify_install.py, and require that it stops at 'integrity' naming exactly those two files.
Then, with --repo-dir, the same for the executable core: copy the fork, change core/uc/plan.py and add core/uc/extra.py;
the check must stop at 'core' naming both.
  python3 package/tamper_test.py PACKAGE_DIR [--repo-dir FORK_CHECKOUT] [--report OUT.json]"""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path

src = Path(sys.argv[1]).resolve()
DELETE, CHANGE = "skills/uc-learning/SKILL.md", "settings/uc.settings.example.json"
work = Path(tempfile.mkdtemp(prefix="uc_tamper_")) / src.name
shutil.copytree(src, work)
(work / DELETE).unlink()
(work / CHANGE).write_text((work / CHANGE).read_text().replace('"free_only": true', '"free_only": false'))
r = subprocess.run([sys.executable, str(work / "verify_install.py"), "--package-dir", str(work)], capture_output=True, text=True)
rep = json.loads(r.stdout); st = rep["stages"].get("integrity", {})
named = {"missing": st.get("missing"), "changed": [c["path"] for c in st.get("changed", [])]}
ok = (r.returncode == 2 and rep.get("stopped_at") == "integrity" and not rep["package_ok"] and not rep["ready"]
      and named == {"missing": [DELETE], "changed": [CHANGE]}
      and list(rep["stages"]) == ["integrity"])
res = {"tamper_test": "pass" if ok else "FAIL", "deleted": DELETE, "changed": CHANGE, "verify_exit_code": r.returncode,
       "stopped_at": rep.get("stopped_at"), "named_by_check": named, "stages_run": list(rep["stages"]),
       "stderr_line": r.stderr.strip().splitlines()[-1] if r.stderr.strip() else None}
if "--repo-dir" in sys.argv:
    fork = Path(tempfile.mkdtemp(prefix="uc_fork_")) / "fork"
    shutil.copytree(Path(sys.argv[sys.argv.index("--repo-dir") + 1]), fork, ignore=shutil.ignore_patterns(".git", "node_modules", "ms-playwright", "locallibs", "__pycache__"))
    (fork / "core/uc/plan.py").write_text((fork / "core/uc/plan.py").read_text() + "\n# tampered\n")
    (fork / "core/uc/extra.py").write_text("x = 1\n")
    r2 = subprocess.run([sys.executable, str(src / "verify_install.py"), "--package-dir", str(src), "--repo-dir", str(fork)], capture_output=True, text=True)
    rep2 = json.loads(r2.stdout); st2 = rep2["stages"].get("core", {})
    named2 = {"changed": st2.get("changed"), "added": st2.get("added"), "missing": st2.get("missing")}
    ok2 = r2.returncode == 2 and rep2.get("stopped_at") == "core" and named2 == {"changed": ["core/uc/plan.py"], "added": ["core/uc/extra.py"], "missing": []}
    res["core_tamper"] = {"result": "pass" if ok2 else "FAIL", "changed": "core/uc/plan.py", "added": "core/uc/extra.py",
                          "verify_exit_code": r2.returncode, "stopped_at": rep2.get("stopped_at"), "named_by_check": named2,
                          "stderr_line": r2.stderr.strip().splitlines()[-1] if r2.stderr.strip() else None}
    ok = ok and ok2
    res["tamper_test"] = "pass" if ok else "FAIL"
out = json.dumps(res, indent=1); print(out)
if "--report" in sys.argv:
    Path(sys.argv[sys.argv.index("--report") + 1]).write_text(out + "\n")
sys.exit(0 if ok else 1)
