"""Build the Hark export package from a clean checkout (run by .github/workflows/package.yml). Stdlib only.
  python3 package/build_package.py --commit SHA [--run-id ID] --out dist
Writes dist/uc-hark-package-v<VERSION>/ and dist/uc-hark-package-v<VERSION>.zip.
Core schemas/registries are NOT copied: PACKAGE_MANIFEST.json pins them by path + sha256 at the core commit."""
import argparse, hashlib, json, shutil, sys, time, zipfile
from pathlib import Path

PKG = Path(__file__).resolve().parent; REPO = PKG.parent; CORE = REPO / "core"
SHIP = ["VERSION", "verify_install.py", "settings", "skills", "niche_template"]   # build_package.py itself is not shipped
DOCS = [("SETUP.md", REPO / "docs" / "SETUP.md"), ("THIRD_PARTY.md", REPO / "docs" / "THIRD_PARTY.md")]
SKILLS = ["universal-creator", "uc-learning", "uc-production", "uc-coding"]
OPTIONAL = {"recipes_index.json"}          # informational; everything else is required


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def recipes_index():
    sys.path.insert(0, str(CORE))
    from uc import adapters as A, __version__
    reg = json.loads((CORE / "registry" / "capability_registry.json").read_text())
    return {"core_version": __version__,
            "adapters": {n: k.version for n, k in A.REGISTRY.items()},
            "recipes": sorted({e["scene_or_recipe"] for e in reg["evidence"]}),
            "capabilities": sorted(reg["capabilities"]),
            "kit": sorted(p.relative_to(CORE).as_posix() for p in (CORE / "kit").iterdir() if p.is_file())}


def main():
    a = argparse.ArgumentParser(); a.add_argument("--commit", required=True); a.add_argument("--run-id", default=None)
    a.add_argument("--out", default="dist"); a = a.parse_args()
    ver = (PKG / "VERSION").read_text().strip(); name = f"uc-hark-package-v{ver}"
    out = Path(a.out).resolve(); d = out / name
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    for rel in SHIP:
        s = PKG / rel
        (shutil.copytree(s, d / rel) if s.is_dir() else shutil.copy2(s, d / rel))
    for dst, src in DOCS:
        shutil.copy2(src, d / dst)
    (d / "recipes_index.json").write_text(json.dumps(recipes_index(), indent=1) + "\n")
    core_refs = sorted([p for p in (CORE / "schemas").iterdir() if p.is_file()] +
                       [CORE / "registry" / f for f in ("capability_registry.json", "impl_versions.json", "analyzer_capabilities.json")])
    files = sorted(p for p in d.rglob("*") if p.is_file())
    man = {"schema": "uc.package_manifest/1", "name": "uc-hark-package", "version": ver,
           "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "built_from": {"repository": "rastruyadaurasuruwalcreation-glitch/uc-render", "commit": a.commit, "actions_run_id": a.run_id},
           "skills": SKILLS,
           "core": {"commit": a.commit, "note": "referenced, not copied: verify_install.py checks these files in the operator's fork",
                    "files": [{"path": p.relative_to(REPO).as_posix(), "sha256": sha(p), "size": p.stat().st_size} for p in core_refs]},
           "files": [{"path": p.relative_to(d).as_posix(), "sha256": sha(p), "size": p.stat().st_size,
                      "required": p.relative_to(d).as_posix() not in OPTIONAL} for p in files]}
    missing = [s for s in SKILLS if not (d / "skills" / s / "SKILL.md").is_file()]
    if missing:
        sys.exit(f"skills missing: {missing}")
    (d / "PACKAGE_MANIFEST.json").write_text(json.dumps(man, indent=1) + "\n")
    z = out / f"{name}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(x for x in d.rglob("*") if x.is_file()):
            zf.write(p, f"{name}/{p.relative_to(d).as_posix()}")
    print(json.dumps({"package": name, "zip": z.name, "zip_bytes": z.stat().st_size, "files": len(man["files"]) + 1,
                      "core_refs": len(man["core"]["files"]), "commit": a.commit}))


if __name__ == "__main__":
    main()
