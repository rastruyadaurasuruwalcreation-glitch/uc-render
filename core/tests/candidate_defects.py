"""Reproducible checks of defects found in the ChatGPT A.1 candidate (read-only use of its tree).
Each check plans the SAME ffcard project twice under a controlled environment difference that must
not change task ids, once with the candidate code and once with this tree.
Usage: python tests/candidate_defects.py [/path/to/candidate/uc_os]
Expected: candidate FAIL (defect reproduced), hark PASS. Exit 0 iff every defect reproduces on the
candidate and not on this tree."""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HARK = Path(__file__).resolve().parents[1]
CAND = Path(sys.argv[1] if len(sys.argv) > 1 else "/workspace/uc_os_candidate/uc_os")

M = {"project_id": "cdef", "output": {"width": 96, "height": 64, "fps": 30}, "engines": {"card": {"adapter": "ffcard"}},
     "tiers": {"final": {"scale": 1, "frame_step": 1}}, "chunking": {"frames": 30},
     "shots": [{"id": "s1", "engine": "auto", "frames": [0, 59], "requires": ["title_card"]}]}

PLAN = ("import json,sys; sys.path.insert(0,sys.argv[1]); from uc.config import Config; from uc.manifest import Manifest; "
        "from uc import plan as P; c=Config(sys.argv[2]); m=Manifest(sys.argv[3],c); pl=P.build(m,c); "
        "print(json.dumps([t['task_id'] for t in pl['render']]+[pl['visual']['task_id'],pl['master']['task_id']]))")


def project(tmp, tree):
    tmp.mkdir(parents=True, exist_ok=True)
    m = dict(M)
    if tree == "hark":
        sys.path.insert(0, str(HARK / "fixtures" / "knowledge")); import synthetic as SY
        SY.install(tmp / "knowledge")
        m = {"schema": "uc.manifest/1.1", "niche_id": "synthetic-test", "reference_profile": "synthetic-ref@v1", **m}
    else:
        m = {"schema": "uc.manifest/1", **m}
    (tmp / "project.json").write_text(json.dumps(m))
    (tmp / "config.json").write_text(json.dumps({"data_root": "data", "archive_root": "archive", "knowledge_root": "knowledge"}))
    return tmp / "config.json", tmp / "project.json"


def ids(code_root, cfg, mp, env=None):
    r = subprocess.run([sys.executable, "-c", PLAN, str(code_root), str(cfg), str(mp)], capture_output=True, text=True,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}, cwd=str(mp.parent))
    if r.returncode:
        raise RuntimeError(r.stderr[-800:])
    return json.loads(r.stdout)


def shim_ffmpeg(d):
    """An ffmpeg wrapper: same binary and version, different build-configuration line in the banner
    (what a GitHub ubuntu-latest apt ffmpeg vs a Debian/Windows build looks like)."""
    d.mkdir(parents=True, exist_ok=True)
    real = shutil.which("ffmpeg")
    f = d / "ffmpeg"
    f.write_text(f"""#!/bin/sh
if [ "$1" = "-version" ]; then "{real}" -version | sed 's#^configuration:.*#configuration: --prefix=/home/runner/other --enable-gpl#'; exit 0; fi
exec "{real}" "$@"
""")
    f.chmod(0o755)
    return {"PATH": f"{d}{os.pathsep}{os.environ['PATH']}"}


def crlf_tree(src, dst):
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    for p in list((dst / "uc").rglob("*.py")):
        p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))       # git core.autocrlf=true checkout on Windows
    return dst


def check(name, tree, root, fn):
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        try:
            ok, detail = fn(t, root, tree)
        except Exception as e:
            ok, detail = False, f"error: {e}"[:300]
    print(f"{name:<44} {tree:<9} {'PASS' if ok else 'FAIL'}  {detail}")
    return ok


def d1(t, root, tree):
    cfg, mp = project(t / "p", tree)
    a = ids(root, cfg, mp); b = ids(root, cfg, mp, shim_ffmpeg(t / "bin"))
    return a == b, f"{sum(x != y for x, y in zip(a, b))}/{len(a)} task ids changed with ffmpeg build banner"


def d2(t, root, tree):
    cfg, mp = project(t / "p", tree)
    a = ids(root, cfg, mp)
    b = ids(crlf_tree(root, t / "crlf"), cfg, mp)
    return a == b, f"{sum(x != y for x, y in zip(a, b))}/{len(a)} task ids changed by CRLF checkout of the code"


if __name__ == "__main__":
    results = {}
    for name, fn in (("D1_ffmpeg_build_banner_in_task_keys", d1), ("D2_source_file_bytes_in_task_keys", d2)):
        c = check(name, "candidate", CAND, fn)
        h = check(name, "hark", HARK, fn)
        results[name] = {"candidate_defect_reproduced": not c, "hark_ok": h}
    print(json.dumps(results, indent=1))
    sys.exit(0 if all(v["candidate_defect_reproduced"] and v["hark_ok"] for v in results.values()) else 1)
