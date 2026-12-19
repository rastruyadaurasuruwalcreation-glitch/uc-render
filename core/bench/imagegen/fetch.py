"""Download one pinned model set from models.json into DEST, verify every sha256, write a JSON report.
  python3 fetch.py <set: A|B|B2|C|sdcpp> <dest_dir> <report.json>
Files already present with the right sha256 (e.g. restored from actions/cache) are not downloaded again.
Stdlib + curl only. No model file is ever written inside the repository."""
import hashlib, json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sha256(p, bs=1 << 22):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(bs)
            if not b:
                return h.hexdigest()
            h.update(b)


def one(f, dest):
    p = Path(dest) / f["dest"]
    p.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    if p.is_file() and p.stat().st_size == f["size"] and sha256(p) == f["sha256"]:
        return {"dest": f["dest"], "bytes": f["size"], "downloaded": False, "verify_s": round(time.time() - t0, 2), "ok": True}
    t0 = time.time()
    r = subprocess.run(["curl", "-fsSL", "--retry", "5", "--retry-delay", "5", "--connect-timeout", "30", "-o", str(p), f["url"]])
    dl = time.time() - t0
    ok = r.returncode == 0 and p.is_file() and sha256(p) == f["sha256"]
    return {"dest": f["dest"], "bytes": p.stat().st_size if p.is_file() else 0, "downloaded": True, "download_s": round(dl, 2),
            "verify_s": round(time.time() - t0 - dl, 2), "ok": ok, "sha256": f["sha256"], "url": f["url"]}


def main():
    which, dest, rep = sys.argv[1], sys.argv[2], sys.argv[3]
    m = json.loads((HERE / "models.json").read_text())
    files = [dict(m["sdcpp"], dest=m["sdcpp"]["asset"])] if which == "sdcpp" else m["sets"][which]["files"]
    t0 = time.time()
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda f: one(f, dest), files))
    out = {"set": which, "files": res, "wall_s": round(time.time() - t0, 2),
           "downloaded_bytes": sum(r["bytes"] for r in res if r["downloaded"]),
           "total_bytes": sum(r["bytes"] for r in res), "all_ok": all(r["ok"] for r in res)}
    Path(rep).write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "files"}))
    bad = [r["dest"] for r in res if not r["ok"]]
    if bad:
        sys.exit(f"sha256/download failure: {bad}")


if __name__ == "__main__":
    main()
