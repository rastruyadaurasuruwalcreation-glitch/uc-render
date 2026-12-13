"""Build the Hark export package from a clean checkout (run by .github/workflows/package.yml). Stdlib only.
  python3 package/build_package.py --commit SHA [--run-id ID] --out dist
Writes dist/uc-hark-package-v<VERSION>/ and dist/uc-hark-package-v<VERSION>.zip.
The core is NOT copied: PACKAGE_MANIFEST.json pins every core file (code, schemas, registries, kit, tools, tests,
dependency locks) and the authoritative workflows by path + sha256 at the core commit. Project data paths are excluded."""
import argparse, hashlib, json, shutil, sys, time, zipfile
from pathlib import Path

PKG = Path(__file__).resolve().parent; REPO = PKG.parent; CORE = REPO / "core"
SHIP = ["VERSION", "verify_install.py", "settings", "skills", "niche_template"]   # build_package.py itself is not shipped
DOCS = [("SETUP.md", REPO / "docs" / "SETUP.md"), ("THIRD_PARTY.md", REPO / "docs" / "THIRD_PARTY.md")]
SKILLS = ["universal-creator", "uc-learning", "uc-production", "uc-coding"]
OPTIONAL = {"recipes_index.json"}          # informational; everything else is required
# operator project data: may differ between installs and is not part of the pinned core
PROJECT_DATA = ("core/examples/", "core/registry_local/", "core/uc.config.render.json", "core/uc_data/", "core/uc_archive/", "core/out/")
SKIP = {"__pycache__", "node_modules", "ms-playwright", "locallibs"}


def core_files():
    fs = [p for p in sorted(CORE.rglob("*")) if p.is_file() and not (SKIP & set(p.relative_to(REPO).parts))
          and not p.relative_to(REPO).as_posix().startswith(PROJECT_DATA)]
    return fs + sorted((REPO / ".github" / "workflows").glob("*.yml"))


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
    core_refs = core_files()
    files = sorted(p for p in d.rglob("*") if p.is_file())
    man = {"schema": "uc.package_manifest/1", "name": "uc-hark-package", "version": ver,
           "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "built_from": {"repository": "rastruyadaurasuruwalcreation-glitch/uc-render", "commit": a.commit, "actions_run_id": a.run_id},
           "skills": SKILLS,
           "core": {"commit": a.commit, "project_data_excluded": list(PROJECT_DATA), "skip_dirs": sorted(SKIP),
                    "note": "referenced, not copied: verify_install.py requires exactly these files (no more, no fewer) in the operator's fork",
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
