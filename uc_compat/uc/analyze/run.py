"""`uc analyze`: bounded reference segment -> immutable reference profile version.

Pipeline: measurement worker (subprocess, interpreter from config `analyzer.python`, default this one) ->
profile builder (stdlib) -> knowledge.write_profile (B3 validation, artifacts copied + sha-checked, read-only).
Bounds: segment <= 120 s unless --allow-long; analysis width <= 640; no full-resolution decode is kept."""
import json, os, resource, shutil, subprocess, sys, time
from pathlib import Path
from ..knowledge import KnowledgeBase, KnowledgeError
from ..capabilities import Registry
from ..util import sha256_file, new_id
from .build import build_profile

UC = Path(__file__).resolve().parents[2]
MAX_SEGMENT_S = 120.0


def analyzer_python(cfg):
    py = (cfg.raw.get("analyzer") or {}).get("python")
    return str(cfg.p(py)) if py else sys.executable


def analyze(cfg, a):
    t0 = time.time()
    if a.duration <= 0 or (a.duration > MAX_SEGMENT_S and not a.allow_long):
        raise KnowledgeError(f"segment duration must be in (0, {MAX_SEGMENT_S}] s (use --allow-long deliberately)")
    if not (64 <= a.width <= 640):
        raise KnowledgeError("--width must be within 64..640 (analysis is done at reduced resolution)")
    src = Path(a.src).resolve()
    if not src.is_file():
        raise KnowledgeError(f"source not found: {src}")
    kb = KnowledgeBase.from_config(cfg).init()
    kb.load_niche(a.niche)
    ver = (max(kb.versions(a.niche, a.profile)) + 1) if kb.versions(a.niche, a.profile) else 1
    # B2: --keep-staging never deletes anything it did not create. An existing NON-EMPTY directory is refused;
    # an existing empty one is used; the default staging dir is a fresh unique directory owned by this run.
    st = Path(a.keep_staging) if a.keep_staging else cfg.data_root / "_analyze" / new_id()
    if st.exists():
        if not st.is_dir() or any(st.iterdir()):
            raise KnowledgeError(f"--keep-staging {st}: exists and is not an empty directory (refused; nothing was deleted)")
    else:
        st.mkdir(parents=True)
    try:
        cmd = [analyzer_python(cfg), "-m", "uc.analyze.worker", "--src", str(src), "--out", str(st), "--start", str(a.start),
               "--duration", str(a.duration), "--width", str(a.width)] + (["--no-cv"] if a.no_cv else [])
        tw = time.time()
        r = subprocess.run(cmd, cwd=str(UC), capture_output=True, text=True, timeout=1800,
                           env={**os.environ, "PYTHONPATH": str(UC)})
        if r.returncode:
            raise KnowledgeError(f"analyzer worker failed: {r.stderr[-1500:]}")
        worker_wall = time.time() - tw
        ann = None
        if a.annotations:
            (st / "annotations").mkdir(exist_ok=True)
            shutil.copyfile(a.annotations, st / "annotations" / "annotations.json")
            ann = json.loads(Path(a.annotations).read_text())
        tb = time.time()
        prof = build_profile(st, a.niche, a.profile, ver, a.label, Registry(cfg),
                             source_sha=None if a.no_source_sha else sha256_file(src),
                             source_kind="video", synthetic=a.synthetic, rights_note=a.rights_note, annotations=ann)
        build_s = time.time() - tb
        tv = time.time()
        if a.dry_run:
            from ..knowledge import validate_profile
            errs = validate_profile(prof, artifact_root=st)
            if errs:
                raise KnowledgeError(f"profile invalid: {errs[:8]}")
            d = None
        else:
            d = kb.write_profile(prof, artifacts_dir=st, media=None)
        write_s = time.time() - tv
        run = json.loads((st / "run.json").read_text())
    finally:
        if not a.keep_staging:
            shutil.rmtree(st, ignore_errors=True)
    cams = {o["id"][4:]: o["value"]["classification"] for o in prof["camera"] if o["evidence_level"] == "measured"}
    return {"profile": f"{a.profile}@v{ver}", "niche": a.niche, "written_to": str(d) if d else None,
            "shots": len(prof["frame_shot_evidence"]["shots"]),
            "cuts": next((o["value"] for o in prof["timing_transitions_pacing"] if o["id"] == "cuts"), None),
            "camera": cams, "mandatory_requirements": [r["id"] for r in prof["mandatory_production_requirements"] if r["mandatory"]],
            "advisory_requirements": [r["id"] for r in prof["mandatory_production_requirements"] if not r["mandatory"]],
            "unknowns_unsupported": len(prof["unknowns_unsupported"]), "artifacts": len(prof["artifacts"]),
            "timing_s": {"worker_stages": {k: v["wall_s"] for k, v in run["stages"].items()}, "worker_total": round(worker_wall, 3),
                         "profile_build": round(build_s, 3), "validate_write": round(write_s, 3), "total": round(time.time() - t0, 3)},
            "peak_rss_mb": {**run["peak_rss_mb"], "uc_process": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)},
            "numpy_opencv": run["numpy_opencv"]}
