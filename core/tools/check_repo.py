"""Repository checks run by CI before the test suite (stdlib only). Exit 1 on any problem, listing each one.
  - every JSON file in the repository parses
  - capability registries validate against schemas/capability_registry.v1.schema.json
  - implementation-version guard (tests/impl_versions.py) is clean
  - no credentials or private-reference markers, and no media outside the synthetic example
  python3 tools/check_repo.py"""
import json, re, sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]; REPO = CORE.parent
sys.path.insert(0, str(CORE)); sys.path.insert(0, str(CORE / "tests"))
from uc.jsonschema_lite import check   # noqa: E402
import impl_versions                   # noqa: E402

SKIP = {".git", "node_modules", "ms-playwright", "locallibs", "__pycache__"}
SECRET = re.compile(rb"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|gh[ousr]_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY)")
PRIVATE = [b"uc_os_local/private", b"ref-segment-a@", b"brainmaze", b"varicose"]
MEDIA = {".mp4", ".mkv", ".mov", ".webm", ".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
MEDIA_OK = CORE / "knowledge" / "niches" / "synthetic-example"     # synthetic analyzer example only


def files():
    for p in sorted(REPO.rglob("*")):
        if p.is_file() and not (SKIP & set(p.relative_to(REPO).parts)):
            yield p


def main():
    problems, n = [], 0
    for p in files():
        n += 1; rel = p.relative_to(REPO).as_posix(); b = p.read_bytes()
        if p.suffix == ".json":
            try:
                json.loads(b)
            except ValueError as e:
                problems.append(f"{rel}: invalid JSON ({e})")
        if SECRET.search(b):
            problems.append(f"{rel}: credential-like string")
        if rel != "core/tools/check_repo.py" and any(m in b for m in PRIVATE):
            problems.append(f"{rel}: private-reference marker")
        if p.suffix.lower() in MEDIA and MEDIA_OK not in p.parents:
            problems.append(f"{rel}: media file outside the synthetic example")
    for reg in (CORE / "registry").glob("capability_registry*.json"):
        errs = check(json.loads(reg.read_text()), "capability_registry.v1.schema.json")
        problems += [f"{reg.relative_to(REPO)}: {e}" for e in errs]
    problems += [f"impl_versions: {x}" for x in impl_versions.check()]
    print(json.dumps({"files_checked": n, "problems": problems}, indent=1))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
