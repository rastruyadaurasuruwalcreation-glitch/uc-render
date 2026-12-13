"""Tamper test for the install check (run by package.yml and by hand): copy a package, delete one listed file and change
another, run verify_install.py, and require that it stops at 'integrity' naming exactly those two files.
  python3 package/tamper_test.py PACKAGE_DIR [--report OUT.json]"""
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
ok = (r.returncode == 2 and rep.get("stopped_at") == "integrity" and named == {"missing": [DELETE], "changed": [CHANGE]}
      and list(rep["stages"]) == ["integrity"])
res = {"tamper_test": "pass" if ok else "FAIL", "deleted": DELETE, "changed": CHANGE, "verify_exit_code": r.returncode,
       "stopped_at": rep.get("stopped_at"), "named_by_check": named, "stages_run": list(rep["stages"]),
       "stderr_line": r.stderr.strip().splitlines()[-1] if r.stderr.strip() else None}
out = json.dumps(res, indent=1); print(out)
if "--report" in sys.argv:
    Path(sys.argv[sys.argv.index("--report") + 1]).write_text(out + "\n")
sys.exit(0 if ok else 1)
