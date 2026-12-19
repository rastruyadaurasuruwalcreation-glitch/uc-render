"""Implementation-version guard (T37). Task keys carry explicit implementation versions instead of
raw source hashes (raw hashes re-key on comments/CRLF; see tests/candidate_defects.py D2). To keep that
safe, this check fails when a pixel-affecting source changed but its version string did not.
Usage: python tests/impl_versions.py [--update]"""
import json, sys
from pathlib import Path
UC = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(UC))
from uc.util import sha256_text
from uc.adapters.threejs import ThreeJSAdapter
from uc.adapters.ffcard import FFCardAdapter
from uc.adapters.hyperframes import HyperFramesAdapter
from uc import encoders
sys.path.insert(0, str(UC / "stages" / "asset_blender"))
import stage as asset_stage

CURRENT = {"adapter:threejs": ThreeJSAdapter.version, "adapter:ffcard": FFCardAdapter.version, "adapter:hyperframes": HyperFramesAdapter.version,
           "chunk_encode": encoders.CHUNK_IMPL, "finish_visual+master": encoders.FINISH_IMPL + "|" + encoders.MASTER_IMPL,
           "asset:blender": asset_stage.IMPL}
REG = UC / "registry" / "impl_versions.json"


def check():
    reg = json.loads(REG.read_text()); problems = []
    for g, rec in reg["groups"].items():
        changed = [f for f, h in rec["sha256"].items() if sha256_text(UC / f) != h]
        if changed and CURRENT[g] == rec["version"]:
            problems.append(f"{g}: {changed} changed but version {rec['version']} was not bumped")
        if not changed and CURRENT[g] != rec["version"]:
            problems.append(f"{g}: version changed without regenerating registry (run --update)")
    return problems


if __name__ == "__main__":
    if "--update" in sys.argv:
        reg = json.loads(REG.read_text())
        for g, rec in reg["groups"].items():
            rec["version"] = CURRENT[g]; rec["sha256"] = {f: sha256_text(UC / f) for f in rec["sha256"]}
        REG.write_text(json.dumps(reg, indent=1)); print("updated")
    else:
        p = check(); print(json.dumps({"ok": not p, "problems": p})); sys.exit(1 if p else 0)
