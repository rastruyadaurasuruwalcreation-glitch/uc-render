"""v0.4.1 tests: remote task-id gate (production fails closed BEFORE rendering; compat records and continues) and the
pinned-ffmpeg version check. Synthetic flat-card fixture only (ffcard adapter, no browser).
    python3 tests/gh_gate_tests.py"""
import json, subprocess, sys, tempfile
from pathlib import Path
UC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UC))
GATE = UC / "tools" / "gh_gate.py"


def setup(tmp, extra=None):
    subprocess.run([sys.executable, str(UC / "fixtures/knowledge/synthetic.py"), str(tmp / "knowledge")], check=True, capture_output=True)
    cfg = {"data_root": str(tmp / "data"), "archive_root": str(tmp / "archive"), "knowledge_root": str(tmp / "knowledge"),
           "roots": {"uc": str(UC)}, **(extra or {})}
    (tmp / "uc.config.json").write_text(json.dumps(cfg))
    d = tmp / "proj"; d.mkdir()
    m = json.loads((UC / "fixtures/projects/fixture_card.project.json").read_text()); m["captions"] = None
    (d / "project.json").write_text(json.dumps(m))
    return tmp / "uc.config.json", d / "project.json"


def gate(cfg, proj, ids, mode, out):
    return subprocess.run([sys.executable, str(GATE), "--config", str(cfg), "--project", str(proj), "--dispatched", ids,
                           "--mode", mode, "--out", str(out)], capture_output=True, text=True)


def remote_ids(cfg, proj):
    from uc.config import Config; from uc.manifest import Manifest; from uc import plan as P
    c = Config(str(cfg)); return [t["task_id"] for t in P.build(Manifest(proj, c), c)["render"]]


def main():
    res = {}
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t); cfg, proj = setup(tmp)
        good = ",".join(remote_ids(cfg, proj)); bad = "r_" + "0" * 24
        r = gate(cfg, proj, good, "production", tmp / "a.json")
        res["G1_production_match_passes"] = r.returncode == 0 and r.stdout.strip() == good and json.loads((tmp / "a.json").read_text())["match"]
        r = gate(cfg, proj, bad, "production", tmp / "b.json")
        res["G2_production_mismatch_fails_closed"] = r.returncode == 3 and r.stdout.strip() == "" and json.loads((tmp / "b.json").read_text())["match"] is False
        r = gate(cfg, proj, ",".join([bad] * len(good.split(","))), "compat", tmp / "c.json")
        rec = json.loads((tmp / "c.json").read_text())
        res["G3_compat_mismatch_records_and_continues"] = r.returncode == 0 and r.stdout.strip() == good and rec["match"] is False and "MISMATCH" in rec["rendering"]
        r = gate(cfg, proj, "r_xyz", "production", tmp / "d.json")
        res["G4_malformed_ids_refused"] = r.returncode == 3
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t); cfg, proj = setup(tmp, {"ffmpeg_required": "0.0.1"})
        r = gate(cfg, proj, "r_" + "0" * 24, "compat", tmp / "e.json")
        res["G5_wrong_ffmpeg_version_refuses_to_plan"] = r.returncode != 0 and "config requires 0.0.1" in r.stderr
    print(json.dumps(res, indent=1))
    return 0 if all(res.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
