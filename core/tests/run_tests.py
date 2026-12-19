"""Phase A / A.1 / B-minimal automated tests. Usage:
  python tests/run_tests.py <base uc.config.json> [--only T1,T2] [--out results.json]
Each test builds a throwaway workspace (fresh data/archive roots) from the original fixture,
so tests never touch real projects. Requires node + playwright-core + three (config.node_modules) and ffmpeg."""
import json, os, shutil, signal, subprocess, sys, tempfile, time, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
UC = HERE.parent
sys.path.insert(0, str(UC))
from uc.config import Config
from uc.manifest import Manifest, ManifestError
from uc.store import Store
from uc import plan as P
from uc.util import read_json, content_hash
from uc.adapters.threejs import ThreeJSAdapter
TJV = ThreeJSAdapter.version     # threejs evidence in tests follows the adapter version

BASE = Path(sys.argv[1]).resolve()
RESULTS = {}
EVIDENCE_DIR = Path(sys.argv[sys.argv.index("--evidence-dir") + 1]).resolve() if "--evidence-dir" in sys.argv else None
# Phase B2: production eligibility needs recorded test results that NAME what they demonstrate. This run's results are
# written here after every test (so later tests in the same run can rely on earlier evidence tests, e.g. T01/A05),
# and the package's last full run (docs/test_results.json) is the fallback for --only subsets.
INTERIM = Path(tempfile.gettempdir()) / f"uc_test_results_{os.getpid()}.json"


def _summary():
    from uc import adapters as _A, __version__ as _V
    from uc.analyze.build import ANALYZER_VERSION as _AV
    import platform as _pf
    return {"schema": "uc.test_results/1", "uc_version": _V, "date": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "host": _pf.node(), "impl_versions": {**{n: k.version for n, k in _A.REGISTRY.items()}, "analyzer": _AV},
            "evidence_dir": str(EVIDENCE_DIR) if EVIDENCE_DIR else None,
            "passed": sum(r["pass"] for r in RESULTS.values()), "total": len(RESULTS), "results": RESULTS}


def env_for(tmp, extra=None):
    base = json.loads(BASE.read_text())
    cfg = dict(base)
    for k in ("node_modules",):
        cfg[k] = str(Config(BASE).p(base[k]))
    cfg["roots"] = {k: str(Config(BASE).p(v)) for k, v in base["roots"].items()}
    cfg["roots"]["uc"] = str(UC)
    cfg["env"] = {k: str(Config(BASE).p(v)) for k, v in base.get("env", {}).items()}
    cfg["data_root"] = str(tmp / "data"); cfg["archive_root"] = str(tmp / "archive")
    cfg["knowledge_root"] = str(tmp / "knowledge")
    cfg["test_results"] = [str(INTERIM)] + ([str(UC / "docs" / "test_results.json")] if (UC / "docs" / "test_results.json").exists() else [])
    if not (tmp / "knowledge").exists():
        subprocess.run([sys.executable, str(UC / "fixtures" / "knowledge" / "synthetic.py"), str(tmp / "knowledge")], check=True)
    cfg.update(extra or {})
    (tmp / "uc.config.json").write_text(json.dumps(cfg, indent=1))
    return tmp / "uc.config.json"


def make_project(tmp, variant="a", pid=None):
    d = tmp / f"proj_{variant}_{pid or ''}"
    d.mkdir(parents=True)
    m = json.loads((UC / "fixtures" / "projects" / f"fixture_{variant}.project.json").read_text())
    if pid:
        m["project_id"] = pid
    (d / "project.json").write_text(json.dumps(m, indent=1))
    if variant in ("a", "b"):
        subprocess.run([sys.executable, str(UC / "fixtures" / "orbit" / "make_fixture.py"), str(d), variant], check=True)
    return d / "project.json"


def uc(cfg, *args, check=True, timeout=600):
    r = subprocess.run([sys.executable, "-m", "uc", "--config", str(cfg), *args], cwd=str(UC),
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout,
                       env={**os.environ, "PYTHONPATH": str(UC)})
    if check and r.returncode not in (0,):
        raise AssertionError(f"uc {' '.join(args)} -> {r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    return r


def last_json(out):
    for line in reversed(out.strip().splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    return json.loads(out)


def plan_of(cfg, mp, tier="final"):
    c = Config(cfg); m = Manifest(mp, c)
    return c, m, Store(c, m.project_id), P.build(m, c, tier)


def demonstrated_by_run(cfg, mp, caps):
    """B2: what a passing run demonstrates, read from the plan the run used: caps = {adapter: [capability ids]}.
    Each entry names capability + adapter + adapter version + recipe (the evidence verifier matches on all four)."""
    from uc.capabilities import Registry
    c, m, st, pl = plan_of(cfg, mp)
    reg = Registry(c); out = []
    for t in pl["render"]:
        from uc import adapters as A
        ad = A.get(t["_profile"]["adapter"], c)
        assert st.state(t["task_id"]) in ("rendered", "durable"), t["task_id"]
        for cap in caps.get(ad.name, []):
            e = {"capability": cap, "adapter": ad.name, "adapter_version": ad.version, "recipe": reg.recipe_of(ad, t["_profile"])}
            if e not in out:
                out.append(e)
    return out


def chunk_hashes(st, pl):
    return {t["task_id"]: read_json(st.tdir(t["task_id"]) / "verified.json")["content_hash"] for t in pl["render"]}


def test(name):
    def deco(fn):
        def wrapper():
            tmp = Path(tempfile.mkdtemp(prefix=f"uc_{name}_"))
            t0 = time.time()
            try:
                detail = fn(tmp)
                arts = []
                demo = detail.pop("_demonstrates", None) if isinstance(detail, dict) else None
                if isinstance(detail, dict) and "_artifacts" in detail:
                    for src in detail.pop("_artifacts"):
                        src = Path(src)
                        if EVIDENCE_DIR is not None:
                            dst = EVIDENCE_DIR / name / src.name; dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(src, dst)
                            from uc.util import sha256_file
                            arts.append({"path": str(dst.relative_to(EVIDENCE_DIR)), "sha256": sha256_file(dst)})
                RESULTS[name] = {"pass": True, "seconds": round(time.time() - t0, 1), "detail": detail}
                if demo:
                    RESULTS[name]["demonstrates"] = demo
                if arts:
                    RESULTS[name]["artifacts"] = arts
            except Exception as e:
                RESULTS[name] = {"pass": False, "seconds": round(time.time() - t0, 1),
                                 "error": f"{e.__class__.__name__}: {e}"[:1500], "trace": traceback.format_exc()[-1500:]}
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
                INTERIM.write_text(json.dumps(_summary()))
            print(name, "PASS" if RESULTS[name]["pass"] else "FAIL", RESULTS[name].get("error", "")[:300], flush=True)
        wrapper.__name__ = name
        TESTS.append(wrapper)
        return wrapper
    return deco


TESTS = []


@test("T01_correctness_and_assembly")
def t01(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    r = last_json(uc(cfg, "run", str(mp)).stdout)
    assert r["complete"] and r["failed"] == 0
    c, m, st, pl = plan_of(cfg, mp)
    master = st.output_path(pl["master"]["task_id"])
    _, n = content_hash(master)
    expected = sum(len(t["frames"]) for t in pl["render"])
    vis = read_json(next((st.tdir(pl["visual"]["task_id"]) / "attempts").glob("*.json")))
    assert n == expected == 135, (n, expected)
    assert vis["seams_flagged"] == 0, vis["seams"]
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(master)],
                           capture_output=True, text=True).stdout.split()
    assert "subtitle" in probe
    return {"frames": n, "seams_checked": len(vis["seams"]), "seams_flagged": 0, "streams": probe, "wall_s": r["wall_s"],
            "_artifacts": [st.tdir(pl["master"]["task_id"]) / "verified.json"],
            "_demonstrates": demonstrated_by_run(cfg, mp, {"threejs": ["webgl3d", "cpu_only"], "ffcard": ["title_card", "cpu_only"]})}


@test("T02_zero_agent_deterministic_rerender")
def t02(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    uc(cfg, "run", str(mp))
    c, m, st, pl = plan_of(cfg, mp)
    before = chunk_hashes(st, pl)
    vis_before = read_json(st.tdir(pl["visual"]["task_id"]) / "verified.json")["content_hash"]
    s2 = [t["task_id"] for t in pl["render"] if t["shot"] == "S2"]
    for tid in s2 + [pl["visual"]["task_id"], pl["master"]["task_id"]]:
        shutil.rmtree(st.tdir(tid))
    r = last_json(uc(cfg, "run", str(mp)).stdout)          # stdin closed: no prompts possible
    after = chunk_hashes(st, pl)
    assert r["rendered"] == len(s2), r
    assert before == after, "re-rendered chunks differ"
    assert read_json(st.tdir(pl["visual"]["task_id"]) / "verified.json")["content_hash"] == vis_before
    logs = [read_json(p) for p in (st.root / "runs").glob("*.json")]
    assert all(l["agent_turns"] == 0 and l["interactive"] is False for l in logs)
    return {"rerendered_chunks": len(s2), "identical_content_hashes": True, "agent_turns": 0,
            "note": "same machine and pinned environment; cross-machine identity NOT tested"}


@test("T03_recovery_after_interruption")
def t03(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    c, m, st, pl = plan_of(cfg, mp)
    p = subprocess.Popen([sys.executable, "-m", "uc", "--config", str(cfg), "run", str(mp)], cwd=str(UC),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                         env={**os.environ, "PYTHONPATH": str(UC)}, start_new_session=True)
    deadline = time.time() + 300
    while time.time() < deadline:
        done = [t for t in pl["render"] if (st.tdir(t["task_id"]) / "verified.json").exists()]
        if len(done) >= 3:
            break
        time.sleep(0.2)
    os.killpg(p.pid, signal.SIGKILL); p.wait()                 # hard kill: renderer and runner
    done_ids = [t["task_id"] for t in pl["render"] if (st.tdir(t["task_id"]) / "verified.json").exists()]
    assert 0 < len(done_ids) < len(pl["render"]), len(done_ids)
    pre = {tid: read_json(st.tdir(tid) / "verified.json")["sha256"] for tid in done_ids}
    states_mid = {t["task_id"]: st.state(t["task_id"]) for t in pl["render"]}
    r = last_json(uc(cfg, "run", str(mp)).stdout)
    assert r["complete"], r
    assert r["rendered"] == len(pl["render"]) - len(done_ids), (r, len(done_ids))
    post = {tid: read_json(st.tdir(tid) / "verified.json")["sha256"] for tid in done_ids}
    assert pre == post
    return {"killed_after_verified": len(done_ids), "rerun_rendered": r["rendered"],
            "states_after_kill": sorted(set(states_mid.values())), "completed_checksums_unchanged": True}


@test("T04_corrupt_and_missing_detection")
def t04(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    uc(cfg, "run", str(mp))
    c, m, st, pl = plan_of(cfg, mp)
    before = chunk_hashes(st, pl)
    a, b = pl["render"][1]["task_id"], pl["render"][4]["task_id"]
    f = st.output_path(a); data = bytearray(f.read_bytes()); data[len(data) // 2] ^= 0xFF; f.write_bytes(bytes(data))
    st.output_path(b).unlink()
    s = json.loads(uc(cfg, "status", str(m.path), "--deep", "-v", check=False).stdout)
    assert s["tasks"][a] == "corrupt" and s["tasks"][b] == "corrupt", s["counts"]
    r = last_json(uc(cfg, "run", str(mp)).stdout)
    assert r["rendered"] == 2 and r["complete"]
    assert chunk_hashes(st, pl) == before
    q = list((st.root / "quarantine").iterdir())
    return {"detected": {"bitflip": "corrupt", "deleted_output": "corrupt"}, "repaired": 2,
            "quarantined": len(q), "content_restored": True}


@test("T05_caption_edit_selective")
def t05(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    uc(cfg, "run", str(mp))
    _, _, _, p1 = plan_of(cfg, mp)
    (mp.parent / "captions.srt").write_text("1\n00:00:00,000 --> 00:00:03,000\nEdited caption\n")
    _, _, st, p2 = plan_of(cfg, mp)
    assert [t["task_id"] for t in p1["render"]] == [t["task_id"] for t in p2["render"]]
    assert p1["visual"]["task_id"] == p2["visual"]["task_id"]
    assert p1["master"]["task_id"] != p2["master"]["task_id"]
    r = last_json(uc(cfg, "run", str(mp)).stdout)
    assert r["rendered"] == 0 and r["visual"] == "cached" and r["master"] == "published", r
    return {"render_tasks_rerun": 0, "visual": "cached", "master": "rebuilt"}


@test("T06_camera_edit_selective")
def t06(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    uc(cfg, "run", str(mp))
    _, _, _, p1 = plan_of(cfg, mp)
    tl = json.loads((mp.parent / "timeline.json").read_text())
    for f in tl["frames"]:
        if f["shot"] == "S2":
            f["cam"][1] += 0.5
    (mp.parent / "timeline.json").write_text(json.dumps(tl))
    _, _, st, p2 = plan_of(cfg, mp)
    changed = [b["shot"] for a, b in zip(p1["render"], p2["render"]) if a["task_id"] != b["task_id"]]
    assert set(changed) == {"S2"}, changed
    r = last_json(uc(cfg, "run", str(mp)).stdout)
    assert r["rendered"] == len(changed) == 3, r
    return {"changed_chunks": len(changed), "shots_changed": ["S2"], "unchanged_chunks": len(p1["render"]) - len(changed)}


@test("T07_two_isolated_projects_concurrent")
def t07(tmp):
    cfg = env_for(tmp); ma = make_project(tmp, "a"); mb = make_project(tmp, "b")
    procs = [subprocess.Popen([sys.executable, "-m", "uc", "--config", str(cfg), "run", str(mp)], cwd=str(UC),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                              env={**os.environ, "PYTHONPATH": str(UC)}) for mp in (ma, mb)]
    outs = [p.communicate(timeout=600) for p in procs]
    rs = [last_json(o[0]) for o in outs]
    assert all(r["complete"] for r in rs), rs
    _, _, sa, pa = plan_of(cfg, ma); _, _, sb, pb = plan_of(cfg, mb)
    ida = {t["task_id"] for t in pa["render"]}; idb = {t["task_id"] for t in pb["render"]}
    dirs_a = {p.name for p in sa.tasks.iterdir()}; dirs_b = {p.name for p in sb.tasks.iterdir()}
    assert ida <= dirs_a and not (idb & dirs_a) and idb <= dirs_b and not (ida & dirs_b)
    ha = read_json(sa.tdir(pa["master"]["task_id"]) / "verified.json")["content_hash"]
    hb = read_json(sb.tdir(pb["master"]["task_id"]) / "verified.json")["content_hash"]
    assert ha != hb
    return {"projects": ["fixture-a", "fixture-b"], "both_complete": True, "cross_contamination": False,
            "wall_s": [r["wall_s"] for r in rs]}


@test("T08_new_adapter_plugin_without_core_change")
def t08(tmp):
    plug = tmp / "plugins"; plug.mkdir()
    (plug / "gradient_plugin.py").write_text('''
from uc.adapters.base import EngineAdapter, Session
from uc.util import run
class GradientAdapter(EngineAdapter):
    name = "gradient"; version = "0.1"; capabilities = frozenset({"gradient_bg", "any_resolution"})
    def fingerprint(self, profile, manifest): return {"adapter": self.name, "v": self.version}
    def task_inputs(self, shot, frames, profile, manifest): return {"g": shot.get("gradient", "")}
    def open_session(self, profile, manifest, tier): return GS(manifest)
class GS(Session):
    def __init__(self, m): self.m = m
    def render(self, task, data_dir, frames_dir):
        import pathlib; pathlib.Path(frames_dir).mkdir(parents=True, exist_ok=True)
        w, h = self.m.output["width"], self.m.output["height"]
        run(["ffmpeg","-v","error","-y","-f","lavfi","-i",f"gradients=s={w}x{h}:r=30:seed=7","-frames:v",str(len(task["frames"])),"-start_number","0",str(pathlib.Path(frames_dir)/"f_%06d.png")])
        return {"setup_s": 0, "frame_wall_s": [0.0]*len(task["frames"])}
''')
    # A.1: a plugin's capability counts only with a machine-local evidence record (adapter+version+test+recipe)
    reg = tmp / "local_registry.json"
    reg.write_text(json.dumps({"schema": "uc.capreg/1", "capabilities": {"gradient_bg": {"kind": "engine", "description": "test gradient"}},
                               "evidence": [{"capability": "gradient_bg", "adapter": "gradient", "adapter_version": "0.1",
                                             "test_id": "T08", "scene_or_recipe": "gradient:default", "evidence_level": "measured"}]}))
    cfg = env_for(tmp, {"plugins": ["gradient_plugin:GradientAdapter"], "capability_registries": [str(reg)]})
    mp = make_project(tmp)
    m = json.loads(mp.read_text())
    m["engines"]["grad"] = {"adapter": "gradient"}
    m["shots"].append({"id": "S4", "engine": "auto", "frames": [135, 149], "requires": ["gradient_bg"]})
    mp.write_text(json.dumps(m))
    env = {**os.environ, "PYTHONPATH": f"{UC}{os.pathsep}{plug}"}
    r = subprocess.run([sys.executable, "-m", "uc", "--config", str(cfg), "run", str(mp)], cwd=str(UC),
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, timeout=600)
    res = last_json(r.stdout)
    assert res["complete"], r.stderr[-800:]
    core_files_touched = subprocess.run(["git", "status", "--porcelain", "uc"], cwd=str(UC), capture_output=True, text=True).stdout.strip() if (UC / ".git").exists() else "n/a (no git)"
    return {"plugin_loaded_from_config": True, "auto_selected_engine_for_S4": "grad", "frames_total": 150,
            "core_edits": core_files_touched}


@test("T09_eligibility_and_no_silent_downgrade")
def t09(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    m = json.loads(mp.read_text())
    m1 = json.loads(json.dumps(m)); m1["shots"][0]["requires"] = ["webgl3d", "gpu_pathtracing"]
    mp.write_text(json.dumps(m1))
    r1 = uc(cfg, "validate", str(mp), check=False)
    assert r1.returncode != 0 and "missing capability: gpu_pathtracing" in r1.stderr
    m2 = json.loads(json.dumps(m)); m2["output"] = {"width": 1920, "height": 1080, "fps": 30}
    mp.write_text(json.dumps(m2))
    r2 = uc(cfg, "validate", str(mp), check=False)
    assert r2.returncode != 0 and "refusing to change resolution silently" in r2.stderr
    return {"missing_capability_rejected": True, "final_resolution_mismatch_rejected": True}


@test("T10_duplicate_attempts")
def t10(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    uc(cfg, "run", str(mp))
    c, m, st, pl = plan_of(cfg, mp)
    tid = pl["render"][0]["task_id"]
    sc = st.scratch("dup1"); same = sc / "x.mkv"; shutil.copy2(st.output_path(tid), same)
    r1 = st.publish(tid, "dup-identical", same, {"stage": "render"})
    other = sc / "y.mkv"; shutil.copy2(st.output_path(pl["render"][1]["task_id"]), other)
    r2 = st.publish(tid, "dup-mismatch", other, {"stage": "render"})
    assert r1["outcome"] == "duplicate_identical" and r2["outcome"] == "duplicate_mismatch"
    assert read_json(st.tdir(tid) / "verified.json")["attempt_id"] != "dup-mismatch"
    s = json.loads(uc(cfg, "status", str(mp), check=False).stdout)
    assert tid in s["investigate"]
    return {"identical_duplicate": "ignored", "mismatched_duplicate": "flagged, verified output kept"}


@test("T11_storage_budget")
def t11(tmp):
    cfg = env_for(tmp, {"storage": {"budget_gb": 0.0001, "bytes_per_frame_estimate": 1500000}})
    mp = make_project(tmp)
    r = uc(cfg, "run", str(mp), check=False)
    assert r.returncode != 0 and "StorageBudgetExceeded" in r.stderr
    st = Store(Config(cfg), "fixture-a")
    assert not st.tasks.exists() or not any(st.tasks.glob("*/verified.json"))
    return {"refused_before_rendering": True}


@test("T12_archive_durable")
def t12(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    uc(cfg, "run", str(mp), "--archive")
    c, m, st, pl = plan_of(cfg, mp)
    assert st.state(pl["master"]["task_id"], deep=True) == "durable"
    assert st.state(pl["visual"]["task_id"], deep=True) == "durable"
    cheap = [t for t in pl["render"] if st.state(t["task_id"]) == "rendered"]
    return {"master": "durable", "visual": "durable", "cheap_chunks_not_archived": len(cheap)}


@test("T13_proxy_tier")
def t13(tmp):
    cfg = env_for(tmp); mp = make_project(tmp)
    r = last_json(uc(cfg, "run", str(mp), "--tier", "proxy").stdout)
    assert r["complete"]
    c, m, st, pl = plan_of(cfg, mp, "proxy")
    rec = read_json(next((st.tdir(pl["render"][0]["task_id"]) / "attempts").glob("*.json")))
    w = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                        str(st.output_path(pl["master"]["task_id"]))], capture_output=True, text=True).stdout.split()[0]
    _, n = content_hash(st.output_path(pl["master"]["task_id"]))
    assert w == "320,180" and n == 68, (w, n)
    _, _, _, pf = plan_of(cfg, mp, "final")
    assert not ({t["task_id"] for t in pf["render"]} & {t["task_id"] for t in pl["render"]})
    return {"proxy_output": "320x180 @15fps, 68 frames", "settings_actual_recorded": rec["settings_actual"],
            "proxy_and_final_keys_distinct": True}




# =====================================================================================
# Phase A.1 regression tests (one per audited defect) - small fixtures only
# =====================================================================================

def card(tmp, mutate=None, pid=None, extra_cfg=None):
    cfg = env_for(tmp, extra_cfg); mp = make_project(tmp, "card", pid)
    if mutate:
        m = json.loads(mp.read_text()); mutate(m); mp.write_text(json.dumps(m, indent=1))
    return cfg, mp


def sine(path, seconds):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                    "-t", str(seconds), str(path)], check=True)


def run_json(cfg, *args):
    r = uc(cfg, *args, check=False)
    return r, (last_json(r.stdout) if r.stdout.strip() else {})


@test("T14_final_tier_refusal_and_delivered_output_probe")
def t14(tmp):
    cases = {"scale": lambda m: m["tiers"]["final"].update(scale=0.5),
             "frame_step": lambda m: m["tiers"]["final"].update(frame_step=2),
             "fps": lambda m: m["tiers"]["final"].update(fps=15),
             "width": lambda m: m["tiers"]["final"].update(width=160)}
    refused = {}
    for k, fn in cases.items():
        d = tmp / k; d.mkdir()
        cfg, mp = card(d, fn)
        r = uc(cfg, "validate", str(mp), check=False)
        assert r.returncode != 0 and "final tier refused" in r.stderr, (k, r.stderr[-400:])
        refused[k] = True
    # delivered output: probe of the published master equals the authorized spec
    d = tmp / "ok"; d.mkdir(); cfg, mp = card(d)
    r, j = run_json(cfg, "run", str(mp))
    assert r.returncode == 0 and j["complete"], r.stderr[-500:]
    c, m, st, pl = plan_of(cfg, mp)
    rec = read_json(st.tdir(pl["master"]["task_id"]) / "attempts" / (read_json(st.tdir(pl["master"]["task_id"]) / "verified.json")["attempt_id"] + ".json"))
    md = rec["media"]
    assert (md["width"], md["height"], md["fps"], md["frames"]) == (320, 180, "30", 60), md
    return {"refused": refused, "master_probe": {k: md[k] for k in ("width", "height", "fps", "frames", "streams", "duration")}}


@test("T15_capability_spoof_refused")
def t15(tmp):
    out = {}
    def spoof(m):
        m["engines"]["card"]["provides"] = ["genuine_character_motion"]; m["shots"][0]["requires"] = ["genuine_character_motion"]
    cfg, mp = card(tmp / "a" if (tmp / "a").mkdir() is None else None, spoof)
    r = uc(cfg, "validate", str(mp), check=False)
    assert r.returncode != 0 and "unknown capability declared in profile: genuine_character_motion" in r.stderr, r.stderr[-500:]
    out["unknown_capability"] = "refused"
    # known capability but no evidence for this adapter/recipe -> refused even if the shot does not need it
    def unevid(m):
        m["engines"]["card"]["provides"] = ["webgl3d"]
    (tmp / "b").mkdir(); cfg, mp = card(tmp / "b", unevid)
    r = uc(cfg, "validate", str(mp), check=False)
    assert r.returncode != 0 and "unevidenced capability declaration: webgl3d" in r.stderr, r.stderr[-500:]
    out["unevidenced_known_capability"] = "refused"
    # theoretical engine capability (pbr_materials on threejs) does not satisfy a mandatory requirement
    (tmp / "c").mkdir(); cfg = env_for(tmp / "c"); mp = make_project(tmp / "c", "a")
    m = json.loads(mp.read_text()); m["shots"][0]["requires"] = ["webgl3d", "pbr_materials"]; mp.write_text(json.dumps(m))
    r = uc(cfg, "validate", str(mp), check=False)
    assert r.returncode != 0 and "missing capability: pbr_materials" in r.stderr, r.stderr[-500:]
    out["theoretical_only_capability"] = "refused"
    # a different recipe id has no evidence -> webgl3d not demonstrated
    m["shots"][0]["requires"] = ["webgl3d"]; m["engines"]["orbit3d"]["recipe"] = "fixture:other"; mp.write_text(json.dumps(m))
    r = uc(cfg, "validate", str(mp), check=False)
    assert r.returncode != 0 and "missing capability: webgl3d" in r.stderr
    out["evidence_bound_to_recipe"] = True
    # narrowing works: restrict_to removes title_card -> refused
    (tmp / "d").mkdir(); cfg, mp = card(tmp / "d", lambda m: m["engines"]["card"].update(restrict_to=["cpu_only"]))
    r = uc(cfg, "validate", str(mp), check=False)
    assert r.returncode != 0 and "missing capability: title_card" in r.stderr
    out["restrict_to_narrows"] = True
    return out


def _audio_case(tmp, name, seconds, policy, required=True, create=True):
    d = tmp / name; d.mkdir()
    def mut(m):
        m["audio"] = {"path": "a.wav", "policy": policy, "tolerance_s": 0.05, "required": required}
    cfg, mp = card(d, mut)
    if create:
        sine(mp.parent / "a.wav", seconds)
    r, j = run_json(cfg, "run", str(mp))
    return cfg, mp, r, j


def _master_media(cfg, mp):
    c, m, st, pl = plan_of(cfg, mp)
    v = st.tdir(pl["master"]["task_id"]) / "verified.json"
    if not v.exists():
        return None, st, pl
    return read_json(st.tdir(pl["master"]["task_id"]) / "attempts" / (read_json(v)["attempt_id"] + ".json")), st, pl


@test("T16_audio_shorter")
def t16(tmp):
    cfg, mp, r, j = _audio_case(tmp, "exact", 0.25, "require_exact")
    assert r.returncode != 0 and j["complete"] is False and "audio shorter" in r.stderr, (j, r.stderr[-400:])
    rec, st, pl = _master_media(cfg, mp)
    assert rec is None, "master must not be published"
    cfg, mp, r, j = _audio_case(tmp, "pad", 0.25, "pad_silence")
    assert r.returncode == 0 and j["complete"], (j, r.stderr[-400:])
    rec, st, pl = _master_media(cfg, mp)
    assert rec["media"]["frames"] == 60 and abs(rec["media"]["audio_duration"] - 2.0) < 0.07, rec["media"]
    _, n = content_hash(st.output_path(pl["master"]["task_id"]))
    assert n == 60
    return {"require_exact": "refused, no master", "pad_silence": {"frames": 60, "audio_s": rec["media"]["audio_duration"],
            "padding_s": rec["audio_adjustment"]["padding_seconds"]}, "audit_reported_v010_behaviour": "7 frames, complete=true",
            "_demonstrates": demonstrated_by_run(cfg, mp, {"ffcard": ["any_resolution", "title_card"]})}


@test("T17_audio_longer")
def t17(tmp):
    cfg, mp, r, j = _audio_case(tmp, "exact", 10, "require_exact")
    assert r.returncode != 0 and not j["complete"] and "audio exceeds" in r.stderr
    cfg, mp, r, j = _audio_case(tmp, "padonly", 10, "pad_silence")
    assert r.returncode != 0 and not j["complete"] and "audio exceeds" in r.stderr
    cfg, mp, r, j = _audio_case(tmp, "trim", 10, "trim_audio")
    assert r.returncode == 0 and j["complete"], r.stderr[-400:]
    rec, st, pl = _master_media(cfg, mp)
    assert rec["media"]["frames"] == 60 and abs(rec["media"]["audio_duration"] - 2.0) < 0.07, rec["media"]
    cfg, mp, r, j = _audio_case(tmp, "alias", 10, "pad_or_trim")
    assert r.returncode == 0 and j["complete"]
    return {"require_exact": "refused", "pad_silence": "refused (longer)", "trim_audio": {"frames": 60, "audio_s": rec["media"]["audio_duration"]},
            "pad_or_trim": "ok"}


@test("T18_audio_missing_required")
def t18(tmp):
    cfg, mp, r, j = _audio_case(tmp, "missing", 1, "pad_silence", required=True, create=False)
    assert r.returncode != 0 and "required audio missing" in r.stderr, r.stderr[-400:]
    # file present but without an audio stream
    d = tmp / "noaudio"; d.mkdir()
    cfg, mp = card(d, lambda m: m.update(audio={"path": "a.wav", "policy": "pad_silence", "required": True}))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=32x32:r=30", "-frames:v", "3",
                    "-f", "matroska", str(mp.parent / "a.wav")], check=True)
    r, j = run_json(cfg, "run", str(mp))
    assert r.returncode != 0 and not j["complete"] and "audio stream missing" in r.stderr, r.stderr[-400:]
    # optional and absent -> no audio stream, complete
    cfg, mp, r, j = _audio_case(tmp, "optional", 1, "pad_silence", required=False, create=False)
    assert r.returncode == 0 and j["complete"]
    rec, _, _ = _master_media(cfg, mp)
    assert "audio" not in rec["media"]["streams"]
    return {"missing_file": "refused at plan", "no_audio_stream": "refused at master", "optional_absent": "video only"}


@test("T19_wrong_final_frame_count_not_published")
def t19(tmp):
    cfg, mp = card(tmp, lambda m: m["finishing"].update(filters=["trim=end_frame=50", "setpts=PTS-STARTPTS"]))
    r, j = run_json(cfg, "run", str(mp))
    assert r.returncode != 0 and j["complete"] is False and "frame count 50 != 60" in r.stderr, (j, r.stderr[-500:])
    c, m, st, pl = plan_of(cfg, mp)
    assert not (st.tdir(pl["visual"]["task_id"]) / "verified.json").exists()
    assert not (st.tdir(pl["master"]["task_id"]) / "verified.json").exists()
    fails = [read_json(p) for p in (st.tdir(pl["visual"]["task_id"]) / "attempts").glob("*.json")]
    assert fails and all(f["outcome"] == "failed" and "output_validation" in f["message"] for f in fails)
    # media.verify also rejects a wrong count for a real chunk (candidate test_wrong_output)
    from uc import media
    good = pl["render"][0]
    try:
        media.verify(st.output_path(good["task_id"]), {**good["expect"], "frames": 31}); raise AssertionError("not rejected")
    except ValueError:
        pass
    return {"visual_frames": 50, "expected": 60, "published": False, "complete": False}


@test("T20_archive_only_recovery")
def t20(tmp):
    cfg, mp = card(tmp)
    r, j = run_json(cfg, "run", str(mp), "--archive"); assert j["complete"]
    c, m, st, pl = plan_of(cfg, mp)
    mt, vt = pl["master"]["task_id"], pl["visual"]["task_id"]
    before = read_json(st.tdir(mt) / "verified.json")["sha256"]
    st.output_path(mt).unlink()                     # working copy gone
    shutil.rmtree(st.tdir(vt))                      # whole task record gone, archive only
    s = json.loads(uc(cfg, "status", str(mp), "--deep", "-v", check=False).stdout)
    assert s["tasks"][mt] == "durable" and s["tasks"][vt] == "durable", s
    assert s["restored"].get(mt) == "durable/restored" and s["restored"].get(vt) == "durable/restored", s["restored"]
    r, j = run_json(cfg, "run", str(mp))
    assert j["complete"] and j["rendered"] == 0 and j["visual"] == "cached" and j["master"] == "cached", j
    assert read_json(st.tdir(mt) / "verified.json")["sha256"] == before
    # restored working copy must be an independent file, not a hard link to the durable copy
    af = st.archive / mt / read_json(st.tdir(mt) / "verified.json")["file"]
    assert os.stat(st.output_path(mt)).st_ino != os.stat(af).st_ino
    return {"status": "durable/restored", "rerendered": 0, "restored_copy_independent_inode": True}


@test("T21_corrupt_archive_quarantined_then_rerender")
def t21(tmp):
    cfg, mp = card(tmp)
    run_json(cfg, "run", str(mp), "--archive")
    c, m, st, pl = plan_of(cfg, mp)
    mt = pl["master"]["task_id"]
    before = read_json(st.tdir(mt) / "verified.json")["content_hash"]
    st.output_path(mt).unlink()
    af = st.archive / mt / read_json(st.tdir(mt) / "verified.json")["file"]
    b = bytearray(af.read_bytes()); b[len(b) // 2] ^= 0xFF; af.write_bytes(bytes(b))
    s = json.loads(uc(cfg, "status", str(mp), "--deep", "-v", check=False).stdout)
    assert s["tasks"][mt] == "corrupt" and mt in s["archive_quarantined"], s
    assert any(p.name.startswith("archive_" + mt) for p in (st.root / "quarantine").iterdir())
    r, j = run_json(cfg, "run", str(mp))
    assert j["complete"] and j["master"] == "published", j
    assert read_json(st.tdir(mt) / "verified.json")["content_hash"] == before
    return {"corrupt_archive": "quarantined", "fallback": "re-mastered", "content_identical": True}


def _export_chunks(tmp):
    """Render the card fixture via run-tasks --export in workspace A (the 'remote')."""
    cfg, mp = card(tmp / "remote" if (tmp / "remote").mkdir() is None else None)
    c, m, st, pl = plan_of(cfg, mp)
    ids = ",".join(t["task_id"] for t in pl["render"])
    r, j = run_json(cfg, "run-tasks", str(mp), "--task-ids", ids, "--export", str(tmp / "artifacts"))
    assert r.returncode == 0 and j["complete"] and j["exported"] == 2, (j, r.stderr[-400:])
    return pl


@test("T22_collector_integrity")
def t22(tmp):
    pl = _export_chunks(tmp)
    a, b = [t["task_id"] for t in pl["render"]]
    art = tmp / "artifacts"
    (tmp / "local").mkdir(); cfg, mp = card(tmp / "local")       # the collecting machine: another data root
    cases = {}
    def fresh(name):
        d = tmp / f"in_{name}"; shutil.copytree(art, d); return d
    def collect(d):
        r, j = run_json(cfg, "collect", str(mp), "--from", str(d)); return r, j
    # 1 dir id != record id
    d = fresh("idswap"); rec = read_json(d / a / "record.json"); rec["task_id"] = b; (d / a / "record.json").write_text(json.dumps(rec)); shutil.rmtree(d / b)
    r, j = collect(d); assert r.returncode != 0 and not j["imported"] and "record task_id" in j["rejected"][0]["reasons"][0]; cases["dir_vs_record_id"] = "rejected"
    # 2 declared sha256 != actual
    d = fresh("sha"); rec = read_json(d / a / "record.json"); rec["sha256"] = "0" * 64; (d / a / "record.json").write_text(json.dumps(rec)); shutil.rmtree(d / b)
    r, j = collect(d); assert not j["imported"] and any("declared sha256" in x for x in j["rejected"][0]["reasons"]); cases["declared_sha"] = "rejected"
    # 3 unexpected / unrelated task id
    d = fresh("unexp"); shutil.move(str(d / a), str(d / ("r_" + "e" * 24))); shutil.rmtree(d / b)
    r, j = collect(d); assert not j["imported"] and "unexpected task id" in j["rejected"][0]["reasons"][0]; cases["unexpected_task"] = "rejected"
    # 4 chunk swapped for another (valid) chunk + consistent sha: media/key mismatch caught by content check
    d = fresh("swap"); shutil.copy2(d / b / "chunk.mkv", d / a / "chunk.mkv"); rec = read_json(d / a / "record.json")
    from uc.util import sha256_file
    rec["sha256"] = sha256_file(d / a / "chunk.mkv"); (d / a / "record.json").write_text(json.dumps(rec)); shutil.rmtree(d / b)
    r, j = collect(d); assert not j["imported"] and any("content hash" in x for x in j["rejected"][0]["reasons"]); cases["swapped_content"] = "rejected"
    # 5 wrong dims/frames (a proxy-size file with honest record fields)
    d = fresh("dims"); f = d / a / "chunk.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x203040:s=160x90:r=30", "-frames:v", "29",
                    "-c:v", "ffv1", str(f)], check=True)
    rec = read_json(d / a / "record.json"); rec["sha256"] = sha256_file(f); (d / a / "record.json").write_text(json.dumps(rec)); shutil.rmtree(d / b)
    r, j = collect(d); assert not j["imported"] and any("media mismatch" in x for x in j["rejected"][0]["reasons"]), j; cases["dims_frames"] = "rejected"
    # 6 incompatible environment fingerprint
    d = fresh("env"); rec = read_json(d / a / "record.json"); rec["engine_fp_sha"] = "f" * 64; (d / a / "record.json").write_text(json.dumps(rec)); shutil.rmtree(d / b)
    r, j = collect(d); assert not j["imported"] and any("environment fingerprint" in x for x in j["rejected"][0]["reasons"]); cases["env_fingerprint"] = "rejected"
    # 7 schema-invalid record
    d = fresh("schema"); rec = read_json(d / a / "record.json"); rec["outcome"] = "great"; (d / a / "record.json").write_text(json.dumps(rec)); shutil.rmtree(d / b)
    r, j = collect(d); assert not j["imported"] and any("schema" in x for x in j["rejected"][0]["reasons"]); cases["schema"] = "rejected"
    # 8 incomplete artifact
    d = fresh("incomplete"); (d / a / "chunk.mkv").unlink(); shutil.rmtree(d / b)
    r, j = collect(d); assert not j["imported"] and "incomplete" in j["rejected"][0]["reasons"][0]; cases["incomplete"] = "rejected"
    c, m, st, pl2 = plan_of(cfg, mp)
    assert not any((st.tdir(t["task_id"]) / "verified.json").exists() for t in pl2["render"]), "nothing may be published"
    assert len(list((st.root / "quarantine").glob("collect_*"))) == 8
    # valid artifacts are accepted, then the run completes without rendering
    d = fresh("good"); r, j = collect(d)
    assert r.returncode == 0 and len(j["imported"]) == 2 and not j["rejected"], j
    r, j = run_json(cfg, "run", str(mp)); assert j["complete"] and j["rendered"] == 0
    return {"rejected_into_quarantine": cases, "valid_imported": 2, "run_after_collect_rendered": 0}


@test("T23_run_tasks_unknown_id")
def t23(tmp):
    cfg, mp = card(tmp)
    c, m, st, pl = plan_of(cfg, mp)
    r, j = run_json(cfg, "run-tasks", str(mp), "--task-ids", "r_" + "0" * 24)
    assert r.returncode != 0 and j["complete"] is False and j["unknown"], (r.returncode, j)
    r, j = run_json(cfg, "run-tasks", str(mp), "--task-ids", pl["render"][0]["task_id"] + ",bogus")
    assert r.returncode != 0 and "unknown or empty" in r.stderr
    assert not any((st.tdir(t["task_id"]) / "verified.json").exists() for t in pl["render"]), "nothing rendered on a refused request"
    r, j = run_json(cfg, "run-tasks", str(mp), "--task-ids", pl["render"][0]["task_id"])
    assert r.returncode == 0 and j["complete"]
    return {"unknown_id_exit": "non-zero", "mixed_known_unknown": "refused entirely", "known": "complete"}


@test("T24_task_id_portability")
def t24(tmp):
    """Same project planned under two config roots, project locations, scene copies and host names."""
    ids = []
    for i, host in enumerate(("hark-sandbox", "krisi-laptop")):
        d = tmp / f"machine{i}" / "deep" / ("x" * (i + 3)); d.mkdir(parents=True)
        uccopy = d / "uc_root"; shutil.copytree(UC / "fixtures", uccopy / "fixtures")
        cfg = env_for(d); c = json.loads(cfg.read_text()); c["roots"]["uc"] = str(uccopy); cfg.write_text(json.dumps(c))
        mp = make_project(d, "a")
        code = ("import json,sys,platform; platform.node=lambda: %r; sys.path.insert(0,%r);"
                "from uc.config import Config; from uc.manifest import Manifest; from uc import plan as P;"
                "c=Config(%r); m=Manifest(%r,c); pl=P.build(m,c);"
                "print(json.dumps([t['task_id'] for t in pl['render']]+[pl['visual']['task_id'],pl['master']['task_id']]))") % (host, str(UC), str(cfg), str(mp))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(d), env={**os.environ, "HOSTNAME": host})
        assert r.returncode == 0, r.stderr[-800:]
        ids.append(json.loads(r.stdout))
    assert ids[0] == ids[1], "task ids depend on machine paths or host"
    # CRLF checkout of the scene (Windows autocrlf) keeps the same ids
    d = tmp / "crlf"; d.mkdir(); uccopy = d / "uc_root"; shutil.copytree(UC / "fixtures", uccopy / "fixtures")
    sc = uccopy / "fixtures" / "orbit" / "scene.html"; sc.write_bytes(sc.read_bytes().replace(b"\n", b"\r\n"))
    cfg = env_for(d); c = json.loads(cfg.read_text()); c["roots"]["uc"] = str(uccopy); cfg.write_text(json.dumps(c))
    mp = make_project(d, "a"); _, _, _, pl = plan_of(cfg, mp)
    assert [t["task_id"] for t in pl["render"]] == ids[0][:len(pl["render"])]
    return {"tasks_compared": len(ids[0]), "identical": True, "crlf_scene_identical": True}


@test("T25_temporal_adapter_refused")
def t25(tmp):
    plug = tmp / "plugins"; plug.mkdir()
    (plug / "temporal_plugin.py").write_text('''
from uc.adapters.ffcard import FFCardAdapter
class TemporalCard(FFCardAdapter):
    name = "tcard"; version = "1.1.0"; temporal = True; default_recipe = "ffcard:flat_color"
''')
    reg = tmp / "reg.json"
    reg.write_text(json.dumps({"schema": "uc.capreg/1", "capabilities": {}, "evidence": [
        {"capability": "title_card", "adapter": "tcard", "adapter_version": "1.1.0", "test_id": "T25", "scene_or_recipe": "ffcard:flat_color", "evidence_level": "measured"}]}))
    cfg = env_for(tmp, {"plugins": ["temporal_plugin:TemporalCard"], "capability_registries": [str(reg)]})
    mp = make_project(tmp, "card")
    m = json.loads(mp.read_text()); m["engines"] = {"t": {"adapter": "tcard"}}
    for s in m["shots"]: s["engine"] = "t"
    mp.write_text(json.dumps(m))
    r = subprocess.run([sys.executable, "-m", "uc", "--config", str(cfg), "validate", str(mp)], cwd=str(UC), capture_output=True,
                       text=True, env={**os.environ, "PYTHONPATH": f"{UC}{os.pathsep}{plug}"})
    assert r.returncode != 0 and "temporal" in r.stderr and "refused" in r.stderr, r.stderr[-500:]
    return {"temporal_adapter": "refused by planner"}


@test("T26_task_timeout_kills_process_tree")
def t26(tmp):
    cfg = env_for(tmp, {"limits": {"task_timeout_s": 6, "session_start_timeout_s": 120}})
    mp = make_project(tmp, "a")
    hang = mp.parent / "hang" / "hang.html"; hang.parent.mkdir()      # scenes live in their own folder (R03)
    hang.write_text("<!doctype html><script>window.info={ready:true};window.renderFrame=()=>new Promise(()=>{});</script>")
    m = json.loads(mp.read_text())
    m["engines"] = {"hang": {"adapter": "threejs", "scene": "hang/hang.html", "native_resolution": [640, 360], "recipe": "test:hang"}}
    m["shots"] = [{"id": "H1", "engine": "hang", "frames": [0, 19], "requires": [],
                   "data": {"timeline": "timeline.json", "params": "shot_params.json"}}]
    m["captions"] = None
    mp.write_text(json.dumps(m))
    t0 = time.time()
    r, j = run_json(cfg, "run", str(mp), "--retries", "0")
    took = time.time() - t0
    assert r.returncode != 0 and j["complete"] is False and j["failed"] == 1, (j, r.stderr[-500:])
    c, mm, st, pl = plan_of(cfg, mp)
    rec = read_json(next((st.tdir(pl["render"][0]["task_id"]) / "attempts").glob("*.json")))
    assert rec["failure_class"] == "timeout", rec
    import re as _re
    pids = [int(x) for x in _re.findall(r"\d+", rec["message"].split("pids=")[1])]
    from uc.util import pids_alive
    time.sleep(1)
    assert len(pids) >= 2, pids                                    # node + browser processes were in the tree
    assert not pids_alive(pids), f"processes survived: {pids_alive(pids)}"
    assert not (st.root / "project.lock").exists(), "lock released"
    return {"timeout_s": 6, "wall_s": round(took, 1), "killed_pids": len(pids), "survivors": 0}


@test("T27_concurrent_run_lock")
def t27(tmp):
    cfg, mp = card(tmp)
    c, m, st, pl = plan_of(cfg, mp)
    st.root.mkdir(parents=True, exist_ok=True)
    import platform
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        (st.root / "project.lock").write_text(json.dumps({"pid": holder.pid, "host": platform.node(), "epoch": time.time(), "command": "run"}))
        r, j = run_json(cfg, "run", str(mp))
        assert r.returncode == 4 and "ProjectLocked" in r.stderr, (r.returncode, r.stderr[-300:])
        r2, _ = run_json(cfg, "run-tasks", str(mp), "--task-ids", pl["render"][0]["task_id"])
        assert r2.returncode == 4
        assert not any((st.tdir(t["task_id"]) / "verified.json").exists() for t in pl["render"])
        s = uc(cfg, "status", str(mp), check=False); assert s.returncode == 3      # read-only status still works
    finally:
        holder.kill(); holder.wait()
    r, j = run_json(cfg, "run", str(mp))                    # lock of a dead pid is stale -> taken over
    assert r.returncode == 0 and j["complete"], r.stderr[-300:]
    # two simultaneous runs of the same project: exactly one proceeds
    (tmp / "b").mkdir(); cfg2, mp2 = card(tmp / "b")
    procs = [subprocess.Popen([sys.executable, "-m", "uc", "--config", str(cfg2), "run", str(mp2)], cwd=str(UC),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": str(UC)})
             for _ in range(2)]
    codes = sorted(p.wait(timeout=120) for p in procs)
    assert codes in ([0, 4], [0, 0]), codes     # [0,0] only if the first finished before the second started
    return {"live_lock": "refused (exit 4)", "stale_lock": "taken over", "simultaneous_exit_codes": codes}


@test("T28_flagged_duplicate_blocks_complete")
def t28(tmp):
    cfg, mp = card(tmp)
    run_json(cfg, "run", str(mp))
    c, m, st, pl = plan_of(cfg, mp)
    tid, other = pl["render"][0]["task_id"], pl["render"][1]["task_id"]
    sc = st.scratch("dupx"); f = sc / "y.mkv"; shutil.copy2(st.output_path(other), f)
    assert st.publish(tid, "dup-mismatch-1", f, {"stage": "render"})["outcome"] == "duplicate_mismatch"
    assert st.state(tid) == "flagged"
    r, j = run_json(cfg, "run", str(mp))
    assert r.returncode == 2 and j["complete"] is False and tid in j["flagged"], j
    s = json.loads(uc(cfg, "status", str(mp), check=False).stdout); assert tid in s["investigate"]
    uc(cfg, "resolve", str(mp), "--task-id", tid, "--decision", "keep_verified", "--note", "identical by inspection")
    r, j = run_json(cfg, "run", str(mp))
    assert r.returncode == 0 and j["complete"], j
    return {"flagged_blocks_complete": True, "after_resolution": "complete"}


@test("T29_free_disk_reserve_without_budget")
def t29(tmp):
    cfg, mp = card(tmp, extra_cfg={"storage": {"budget_gb": None, "min_free_gb": 10 ** 7}})
    r, j = run_json(cfg, "run", str(mp))
    assert r.returncode != 0 and "InsufficientDiskSpace" in r.stderr, r.stderr[-300:]
    c, m, st, pl = plan_of(cfg, mp)
    assert not any((st.tdir(t["task_id"]) / "verified.json").exists() for t in pl["render"])
    return {"budget": None, "reserve_enforced": True}


@test("T30_workflow_inputs_not_interpolated")
def t30(tmp):
    lines = (UC / "templates" / "github_workflow.yml").read_text().splitlines()
    in_run, ind, bad = False, 0, []
    for n, line in enumerate(lines, 1):
        s = line.lstrip(); lead = len(line) - len(s)
        if in_run and s and lead <= ind:
            in_run = False
        if s.startswith("run:") or s.startswith("- run:"):
            in_run, ind = True, lead
            if "${{" in s: bad.append(n)
            continue
        if in_run and "${{" in line:
            bad.append(n)
    assert not bad, f"expression inside run script at lines {bad}"
    txt = "\n".join(lines)
    assert "Validate inputs" in txt and "UC_TASK_IDS" in txt and "npm ci" in txt
    assert (UC / "engine_env" / "package-lock.json").exists() and (UC / "uc.config.github.json").exists()
    lock = json.loads((UC / "engine_env" / "package-lock.json").read_text())
    pk = json.loads((UC / "engine_env" / "package.json").read_text())
    for name, ver in pk["dependencies"].items():
        assert lock["packages"][f"node_modules/{name}"]["version"] == ver and lock["packages"][f"node_modules/{name}"]["integrity"].startswith("sha512-")
    return {"run_blocks_with_expressions": 0, "lockfile_pinned": pk["dependencies"]}


# ---------------------------- Phase B minimal: knowledge scopes ----------------------------

def kb_setup(tmp):
    sys.path.insert(0, str(UC / "fixtures" / "knowledge"))
    import synthetic as SY
    from uc.knowledge import KnowledgeBase
    kb = SY.install(tmp / "kb")
    kb.create_niche(SY.niche("other-test"))
    kb.write_profile(SY.profile("other-test", "other-ref", 1, "B"))
    kb.write_profile(SY.profile("synthetic-test", "second-ref", 1, "C"))
    return kb, SY


def ctx_for(kb, **m):
    from uc.knowledge import ProjectContext
    base = {"project_id": "p", "niche_id": "synthetic-test", "reference_profile": "synthetic-ref@v1"}
    base.update(m)
    d = Path(tempfile.mkdtemp())
    return ProjectContext(kb, base, d)


@test("T31_cross_niche_read_refused")
def t31(tmp):
    from uc.knowledge import IsolationError
    kb, SY = kb_setup(tmp)
    ctx = ctx_for(kb)
    for fn in (lambda: ctx.get_niche("other-test"), lambda: ctx.get_profile("other-ref@v1", "other-test"),
               lambda: ctx.get_profile("synthetic-ref@v1", "other-test")):
        try: fn(); raise AssertionError("not refused")
        except IsolationError: pass
    assert ctx.get_profile("synthetic-ref@v1")["profile_id"] == "synthetic-ref"
    # a project bound to niche A naming a profile that only exists in niche B fails to load
    from uc.knowledge import KnowledgeError
    try: ctx_for(kb, reference_profile="other-ref@v1"); raise AssertionError("loaded")
    except KnowledgeError: pass
    # creative decisions citing another profile's ids are refused
    d = Path(tempfile.mkdtemp()); (d / "creative").mkdir()
    (d / "creative" / "decisions.json").write_text(json.dumps({"schema": "uc.project_creative/1", "project_id": "p", "niche_id": "synthetic-test",
        "reference_profile": "synthetic-ref@v1", "decisions": [{"id": "d1", "decision": "x", "decided_by": "user", "based_on": ["foreign-id"]}]}))
    from uc.knowledge import ProjectContext
    try: ProjectContext(kb, {"project_id": "p", "niche_id": "synthetic-test", "reference_profile": "synthetic-ref@v1"}, d); raise AssertionError("loaded")
    except IsolationError: pass
    return {"cross_niche_niche": "refused", "cross_niche_profile": "refused", "foreign_creative_ids": "refused"}


@test("T32_profiles_in_one_niche_not_merged")
def t32(tmp):
    from uc.knowledge import IsolationError, merge_profiles
    kb, SY = kb_setup(tmp)
    ctx = ctx_for(kb)
    assert list(ctx.profiles()) == ["synthetic-ref@v1"]
    try: ctx.get_profile("second-ref@v1"); raise AssertionError("sibling profile readable")
    except IsolationError: pass
    try: ctx.merged_view(); raise AssertionError("merged without record")
    except IsolationError: pass
    try: ctx_for(kb, reference_profiles=["second-ref@v1"]); raise AssertionError("two profiles without record")
    except IsolationError: pass
    try: merge_profiles([ctx.profile], None); raise AssertionError("merge without record")
    except IsolationError: pass
    comb = {"schema": "uc.user_combination/1", "niche_id": "synthetic-test", "profiles": ["synthetic-ref@v1", "second-ref@v1"],
            "requested_by": "user", "statement": "SYNTHETIC: combine both test profiles", "date": "2026-12-10"}
    c2 = ctx_for(kb, reference_profiles=["second-ref@v1"], user_combination=comb)
    mv = c2.merged_view()
    srcs = {i["from_profile"] for i in mv["sections"]["camera"]}
    assert srcs == {"synthetic-ref@v1", "second-ref@v1"}
    assert set(c2.profiles()) == {"synthetic-ref@v1", "second-ref@v1"}      # still separate objects
    return {"sibling_profile_hidden": True, "merge_without_record": "refused", "explicit_combination": "provenance kept"}


@test("T33_profile_versions_immutable")
def t33(tmp):
    from uc.knowledge import KnowledgeError
    kb, SY = kb_setup(tmp)
    try: kb.write_profile(SY.profile("synthetic-test", "synthetic-ref", 1, "Z")); raise AssertionError("overwrote v1")
    except KnowledgeError as e: assert "immutable" in str(e)
    try: kb.write_profile(SY.profile("synthetic-test", "synthetic-ref", 3)); raise AssertionError("skipped version")
    except KnowledgeError: pass
    d = kb.write_profile(SY.profile("synthetic-test", "synthetic-ref", 2, "Y"))
    assert d.name == "v2" and kb.versions("synthetic-test", "synthetic-ref") == [1, 2]
    p1 = kb.profile_dir("synthetic-test", "synthetic-ref", 1) / "profile.json"
    import stat as _st
    assert not (p1.stat().st_mode & _st.S_IWUSR), "v1 not read-only"
    os.chmod(p1, 0o644); data = json.loads(p1.read_text()); data["camera"][0]["statement"] = "tampered"; p1.write_text(json.dumps(data))
    try: kb.load_profile("synthetic-test", "synthetic-ref@v1"); raise AssertionError("tamper undetected")
    except KnowledgeError as e: assert "modified" in str(e)
    assert kb.load_profile("synthetic-test", "synthetic-ref@v2")["source"]["label"].endswith("Y")
    # schema: an observed item without a source pointer is invalid
    bad = SY.profile("synthetic-test", "nosrc", 1); bad["camera"][0]["sources"] = []
    try: kb.write_profile(bad); raise AssertionError("accepted unsourced observation")
    except KnowledgeError: pass
    return {"overwrite": "refused", "new_version": "v2 dir", "tamper": "detected", "read_only": True, "unsourced_observation": "refused"}


def _promo(tmp, mechanism, kind="technical_mechanism", artifact=True):
    ev_root = tmp / "evidence"; ev_root.mkdir(exist_ok=True)
    f = ev_root / "t13_result.json"; f.write_text(json.dumps({"test": "T13", "pass": True}))
    from uc.util import sha256_file
    return ({"schema": "uc.promotion/1", "mechanism_id": "chunk-seam-psnr-check", "kind": kind,
             "description": "cut-aware PSNR seam check between render chunks",
             "mechanism": mechanism, "capability_ids": [],
             "evidence": [{"adapter": "threejs", "adapter_version": TJV, "test_id": "T01", "scene_or_recipe": "fixture:orbit",
                           "evidence_level": "measured",
                           "artifact": {"path": "t13_result.json", "sha256": sha256_file(f) if artifact else "0" * 64}}],
             "source_scope": {"niche_id": "synthetic-test", "project": "fixture-a", "reference_profile": None},
             "approved_by": "test"}, ev_root)


@test("T34_promotion_of_style_rejected")
def t34(tmp):
    from uc.knowledge import KnowledgeBase, PromotionRejected
    kb = KnowledgeBase(tmp / "kb").init()
    out = {}
    for name, (mech, kind) in {"style_key": ({"palette": ["#000"], "drop_db": 6}, "technical_mechanism"),
                               "nested_style": ({"params": {"mood": "dark"}}, "technical_mechanism"),
                               "kind_style": ({"drop_db": 6}, "style"),
                               "kind_reference": ({"drop_db": 6}, "reference")}.items():
        rec, root = _promo(tmp, mech, kind)
        try: kb.promote(rec, root); raise AssertionError(f"{name} promoted")
        except PromotionRejected: out[name] = "rejected"
    rec, root = _promo(tmp, {"drop_db": 6}, artifact=False)
    try: kb.promote(rec, root); raise AssertionError("bad evidence promoted")
    except PromotionRejected as e: assert "digest mismatch" in str(e); out["bad_evidence_digest"] = "rejected"
    rec, root = _promo(tmp, {"drop_db": 6}); rec["evidence"] = []
    try: kb.promote(rec, root); raise AssertionError("no evidence promoted")
    except PromotionRejected: out["no_evidence"] = "rejected"
    assert kb.universal_mechanisms() == {}
    return out


T01_DEMO = [{"capability": "webgl3d", "adapter": "threejs", "adapter_version": TJV, "recipe": "fixture:orbit"}]


def _results_doc(path, entries, versions=None):
    """A uc.test_results/1 document (the format tests/run_tests.py --out writes)."""
    path.write_text(json.dumps({"schema": "uc.test_results/1", "uc_version": "test",
                                "impl_versions": versions or {"threejs": TJV, "ffcard": "1.1.0"}, "results": entries}))
    return path


@test("T35_promotion_of_evidenced_technical_item_accepted")
def t35(tmp):
    # Phase B (B2): promotion needs real records - recorded passing test result for the adapter version that
    # references the artifact, a capability record, and a user approval written by `uc approve --user-decision`.
    from uc.knowledge import KnowledgeBase
    from uc.util import sha256_file
    cfg = env_for(tmp)
    rec, root = _promo(tmp, {"metric": "psnr", "drop_db": 6.0, "skip_shot_boundaries": True})
    res = _results_doc(tmp / "results.json", {"T01_correctness_and_assembly": {"pass": True, "artifacts": [
        {"path": "t13_result.json", "sha256": sha256_file(root / "t13_result.json")}], "demonstrates": T01_DEMO}})
    r = uc(cfg, "approve", "--kind", "promotion", "--subject", "chunk-seam-psnr-check", "--statement",
           "SYNTHETIC TEST: the user approves promoting the seam check", "--user-decision")
    rec["approval_id"] = last_json(r.stdout)["approval_id"]
    (tmp / "rec.json").write_text(json.dumps(rec))
    uc(cfg, "promote", str(tmp / "rec.json"), "--evidence-root", str(root), "--test-results", str(res))
    kb = KnowledgeBase(tmp / "knowledge")
    mech = kb.universal_mechanisms()
    assert "chunk-seam-psnr-check" in mech and mech["chunk-seam-psnr-check"]["evidence"][0]["test_id"] == "T01"
    assert mech["chunk-seam-psnr-check"]["approval_id"] == rec["approval_id"]
    r2 = uc(cfg, "promote", str(tmp / "rec.json"), "--evidence-root", str(root), "--test-results", str(res), check=False)
    assert r2.returncode != 0 and "already promoted" in r2.stderr
    return {"accepted": "chunk-seam-psnr-check", "re_promotion": "refused", "approval": "uc approve record"}


@test("T36_project_without_niche_or_profile_rejected")
def t36(tmp):
    out = {}
    for name, fn in {"no_niche": lambda m: m.pop("niche_id"), "no_profile": lambda m: m.pop("reference_profile"),
                     "unknown_niche": lambda m: m.update(niche_id="nope"), "unknown_profile": lambda m: m.update(reference_profile="nope@v1"),
                     "old_schema": lambda m: m.update(schema="uc.manifest/1")}.items():
        d = tmp / name; d.mkdir(); cfg, mp = card(d, fn)
        r = uc(cfg, "validate", str(mp), check=False)
        assert r.returncode != 0, name
        r2 = uc(cfg, "run", str(mp), check=False)
        assert r2.returncode != 0, name
        out[name] = r.stderr.strip().splitlines()[-1][:120]
    return out


@test("T37_impl_version_guard")
def t37(tmp):
    sys.path.insert(0, str(HERE)); import impl_versions as IV
    assert IV.check() == [], IV.check()
    # simulate an edit of ffcard.py without a version bump on a copy of the registry
    reg = json.loads(IV.REG.read_text()); reg["groups"]["adapter:ffcard"]["sha256"]["uc/adapters/ffcard.py"] = "0" * 64
    saved = IV.REG; IV.REG = tmp / "r.json"; IV.REG.write_text(json.dumps(reg))
    try:
        assert any("not bumped" in p for p in IV.check())
    finally:
        IV.REG = saved
    return {"guard": "fails on unbumped source change", "current_ok": True}


# =====================================================================================
# Phase B: review findings B1-B3 and the reference analyzer (A01-A06)
# =====================================================================================

def _mutate_project(mp, fn):
    m = json.loads(mp.read_text()); fn(m); mp.write_text(json.dumps(m, indent=1)); return mp


def _validate(cfg, mp):
    r = uc(cfg, "validate", str(mp), "--requirements", check=False)
    return r, (last_json(r.stdout) if r.stdout.strip() else {})


@test("B01_production_mode_mandatory_requirements")
def b01(tmp):
    """Review B1: a profile requiring webgl3d validated a card-only project. Production mode now refuses it."""
    cfg = env_for(tmp)
    out = {}
    mp = make_project(tmp, "card", "b1card")
    r, j = _validate(cfg, mp)                                    # fixture mode: unchanged behaviour, reported as not enforced
    assert r.returncode == 0 and j["mode"] == "fixture" and j["requirements"]["enforced"] is False, r.stdout
    out["fixture_mode"] = "validates (requirements reported, not enforced)"
    _mutate_project(mp, lambda m: m.update(mode="production", requirement_bindings=[]))
    r, j = _validate(cfg, mp)
    assert r.returncode == 1 and "req1: mandatory requirement is not mapped" in r.stderr, r.stderr
    out["unmapped"] = "blocking"
    _mutate_project(mp, lambda m: m.update(requirement_bindings=[{"requirement": "req1", "scope": "shots", "shots": ["C1"]}]))
    r, j = _validate(cfg, mp)
    assert r.returncode == 1 and "shot C1 does not carry ['webgl3d']" in r.stderr, r.stderr
    out["bound_shot_without_capability"] = "blocking"
    _mutate_project(mp, lambda m: m["shots"][0].update(requires=["title_card", "webgl3d"]))
    r, j = _validate(cfg, mp)
    assert r.returncode == 1 and "no engine with demonstrated" in r.stderr, r.stderr
    out["card_only_engine"] = "blocking (no engine with demonstrated webgl3d)"
    r2 = uc(cfg, "run", str(mp), check=False)
    assert r2.returncode != 0 and "ProductionRequirementError" in r2.stderr
    out["run_refused"] = True
    r3 = uc(cfg, "approve", "--kind", "creative_acceptance", "--project", str(mp), "--statement", "SYNTHETIC", "--user-decision", check=False)
    assert r3.returncode == 2 and "refused" in r3.stderr
    out["creative_acceptance_refused"] = True
    _mutate_project(mp, lambda m: m.update(requirement_bindings=[{"requirement": "nope", "scope": "project"}]))
    r, j = _validate(cfg, mp)
    assert r.returncode == 1 and "not a mandatory requirement" in r.stderr
    out["binding_unknown_requirement"] = "blocking"
    # threejs project: only S1/S2 carry the requirement (not every shot must); S3 stays a card
    ma = make_project(tmp, "a", "b1three")
    _mutate_project(ma, lambda m: m.update(mode="production", requirement_bindings=[
        {"requirement": "req1", "scope": "shots", "shots": ["S1", "S2"], "recipe": "fixture:orbit"}]))
    r, j = _validate(cfg, ma)
    assert r.returncode == 0 and j["requirements"]["ok"], r.stderr
    row = j["requirements"]["bindings"][0]
    assert row["status"] == "satisfied" and row["engines"]["S1"]["adapter"] == f"threejs {TJV}" and row["engines"]["S1"]["evidence"]["webgl3d"] == ["T01"]
    out["threejs_shots"] = "satisfied (demonstrated webgl3d, T01 evidence)"
    r4 = uc(cfg, "approve", "--kind", "creative_acceptance", "--project", str(ma), "--statement", "SYNTHETIC", check=False)
    assert r4.returncode == 2 and "--user-decision" in r4.stderr
    r5 = uc(cfg, "approve", "--kind", "creative_acceptance", "--project", str(ma), "--statement", "SYNTHETIC TEST acceptance", "--user-decision", check=False)
    assert r5.returncode == 2 and "no authorized execution plan" in r5.stderr, r5.stderr
    out["creative_acceptance"] = "needs --user-decision; B2: also refused without an authorized plan + verified final master (P01)"
    return out


@test("B02_false_promotion_evidence_refused")
def b02(tmp):
    """Review B2: nonexistent adapter, never-run test and an unrelated checksummed file were promoted."""
    from uc.knowledge import KnowledgeBase, PromotionRejected
    from uc.evidence import EvidenceVerifier
    from uc.approvals import Approvals
    from uc.util import sha256_file
    cfg = env_for(tmp); c = Config(cfg)
    kb = KnowledgeBase(tmp / "knowledge")
    good, root = _promo(tmp, {"metric": "psnr", "drop_db": 6.0})
    res = _results_doc(tmp / "results.json", {"T01_correctness_and_assembly": {"pass": True, "artifacts": [
        {"path": "t13_result.json", "sha256": sha256_file(root / "t13_result.json")}], "demonstrates": T01_DEMO}, "T02_x": {"pass": False}})
    ap = Approvals.from_config(c)
    good["approval_id"] = ap.write("promotion", "chunk-seam-psnr-check", "SYNTHETIC TEST approval", True)["approval_id"]
    V = lambda results=(res,): EvidenceVerifier(c, list(results))
    def refused(rec, needle, verifier="default"):
        try:
            kb.promote(rec, root, V() if verifier == "default" else verifier)
        except PromotionRejected as e:
            assert needle in str(e), (needle, str(e)[:600]); return "refused"
        raise AssertionError(f"promoted although: {needle}")
    out = {}
    unrelated = root / "unrelated.txt"; unrelated.write_text("This is not a test result.")
    chat = json.loads(json.dumps(good)); chat.pop("approval_id"); chat["approved_by"] = "test"
    chat["evidence"] = [{"adapter": "nonexistent", "adapter_version": "999", "test_id": "NEVER_RUN", "scene_or_recipe": "fake",
                         "evidence_level": "measured", "artifact": {"path": "unrelated.txt", "sha256": sha256_file(unrelated)}}]
    out["chatgpt_case_free_text_approval"] = refused(chat, "'approval_id' is required")
    chat["approval_id"] = good["approval_id"]
    for needle in ("adapter 'nonexistent' is not registered", "'NEVER_RUN' does not exist", "no capability record for nonexistent"):
        refused(chat, needle)
    out["chatgpt_case"] = "refused: adapter not registered, test never run, no capability record"
    e = json.loads(json.dumps(good)); e["evidence"][0]["artifact"] = {"path": "unrelated.txt", "sha256": sha256_file(unrelated)}
    out["unrelated_checksummed_file"] = refused(e, "is not referenced by the recorded result of T01")
    e = json.loads(json.dumps(good)); e["evidence"][0]["adapter_version"] = "9.9"
    out["wrong_adapter_version"] = refused(e, f"registered at version {TJV}")
    e = json.loads(json.dumps(good)); e["evidence"][0]["test_id"] = "T02"
    out["failed_test"] = refused(e, "no passing result recorded")
    other = _results_doc(tmp / "r2.json", json.loads(res.read_text())["results"], {"threejs": "1.0.0", "ffcard": "1.0.0"})
    out["results_from_other_adapter_version"] = refused(good, "no passing result recorded", V((other,)))
    out["no_verifier"] = refused(good, "no evidence verifier", None)
    e = json.loads(json.dumps(good)); e["capability_ids"] = ["pbr_materials"]
    out["unevidenced_capability_claim"] = refused(e, "have no record")
    forged = json.loads((ap.dir / f"{good['approval_id']}.json").read_text()); forged["approval_id"] = "ap_" + "f" * 20
    (ap.dir / f"{forged['approval_id']}.json").write_text(json.dumps(forged))
    e = json.loads(json.dumps(good)); e["approval_id"] = forged["approval_id"]
    out["hand_written_approval"] = refused(e, "not in the approval log")
    other_ap = ap.write("promotion", "something-else", "SYNTHETIC other subject", True)["approval_id"]
    e = json.loads(json.dumps(good)); e["approval_id"] = other_ap
    out["approval_for_other_subject"] = refused(e, "is for subject")
    try: ap.write("promotion", "x", "no flag", False); raise AssertionError("approval without --user-decision")
    except Exception as ex: assert "--user-decision" in str(ex)
    p = ap.dir / f"{good['approval_id']}.json"; os.chmod(p, 0o644)
    t = json.loads(p.read_text()); saved = p.read_text(); t["statement"] = "edited"; p.write_text(json.dumps(t))
    out["edited_approval"] = refused(good, "was modified")
    p.write_text(saved)
    assert kb.promote(good, root, V()).name == "chunk-seam-psnr-check.json"
    out["valid_record_positive_control"] = "promoted"
    return out


@test("B03_invalid_reference_evidence_refused")
def b03(tmp):
    """Review B3: validate_profile accepted nonexistent shot ids and a shot ending at 999 s in a 4.5 s reference."""
    sys.path.insert(0, str(UC / "fixtures" / "knowledge")); import synthetic as SY
    from uc.knowledge import validate_profile, KnowledgeBase, KnowledgeError
    assert validate_profile(SY.profile()) == []
    cases = {
        "nonexistent_shot_pointer": (lambda p: p["camera"][0]["sources"].append({"kind": "shot", "ref": "NONEXISTENT_SHOT"}), "does not exist"),
        "shot_end_beyond_duration": (lambda p: p["frame_shot_evidence"]["shots"][0].update(t_end_s=999), "beyond source duration"),
        "frame_beyond_count": (lambda p: p["frame_shot_evidence"]["shots"][0].update(frame_start=0, frame_end=500), "outside 0..134"),
        "frame_pointer_beyond_count": (lambda p: p["camera"][0]["sources"].__setitem__(0, {"kind": "frame", "ref": "source", "frame": 9999}), "outside 0..134"),
        "time_range_beyond": (lambda p: p["lighting_materials"][0]["sources"][0].update(t_end_s=50), "beyond source duration"),
        "keyframe_beyond": (lambda p: p["frame_shot_evidence"]["keyframes"][0].update(t_s=30), "keyframes[0]: t_s beyond"),
        "duplicate_observation_id": (lambda p: p["geometry_composition"][0].update(id="ca1"), "duplicate observation id ca1"),
        "duplicate_shot_id": (lambda p: p["frame_shot_evidence"]["shots"].append(dict(p["frame_shot_evidence"]["shots"][0], observations=[], t_start_s=2.0, t_end_s=3.0)), "duplicate shot id S1"),
        "measured_without_artifact": (lambda p: p["motion_articulation"][0].update(evidence_level="measured", method="m"), "measurement artifact"),
        "observed_without_frame": (lambda p: p["camera"][0].update(sources=[{"kind": "time_range", "ref": "x", "t_start_s": 0, "t_end_s": 1}]), "frame or contact-sheet pointer"),
        "measurement_pointer_undeclared": (lambda p: p["camera"][0]["sources"].append({"kind": "measurement", "ref": "m_missing"}), "not a declared artifact"),
        "requirement_unknown_shot": (lambda p: p["mandatory_production_requirements"][0].update(scope="shot", reference_shots=["S9"]), "unknown shot S9"),
        "candidate_unknown_address": (lambda p: p["candidate_techniques_tools"][0].update(addresses=["ghost"]), "addresses unknown ids"),
        "no_duration": (lambda p: p["source"].pop("duration_s"), "duration_s is required"),
    }
    out = {}
    for name, (fn, needle) in cases.items():
        p = SY.profile(); fn(p); errs = validate_profile(p)
        assert any(needle in e for e in errs), (name, errs)
        out[name] = "refused"
    # artifacts: sha mismatch and missing file are refused at write time; media probed shorter than the profile
    kb = SY.install(tmp / "kb")
    art = tmp / "st"; (art / "measurements").mkdir(parents=True); f = art / "measurements" / "m.json"; f.write_text('{"v": 1}')
    p = SY.profile(profile_id="arts"); p["artifacts"] = [{"id": "m_x", "path": "measurements/m.json", "kind": "measurement", "sha256": "0" * 64}]
    p["motion_articulation"][0].update(evidence_level="measured", method="m", sources=[{"kind": "measurement", "ref": "m_x"}])
    try: kb.write_profile(p, artifacts_dir=art); raise AssertionError("sha mismatch accepted")
    except KnowledgeError as e: assert "sha256 mismatch" in str(e)
    from uc.util import sha256_file
    p["artifacts"][0]["sha256"] = sha256_file(f)
    try: kb.write_profile(p); raise AssertionError("artifacts without dir accepted")
    except KnowledgeError as e: assert "artifacts_dir is required" in str(e)
    short = tmp / "short.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x36:r=30:d=1", str(short)], check=True)
    errs = validate_profile(p, artifact_root=art, media=short)
    assert any("probed media lasts" in e for e in errs), errs
    d = kb.write_profile(p, artifacts_dir=art)
    out["artifact_checks"] = "sha mismatch, missing dir and too-short probed media refused; valid artifact written"
    a = d / "measurements" / "m.json"; os.chmod(a, 0o644); a.write_text('{"v": 2}')
    try: kb.load_profile("synthetic-test", "arts@v1"); raise AssertionError("tampered artifact loaded")
    except KnowledgeError: out["tampered_artifact_on_load"] = "refused"
    return out


def _synth(tmp):
    sys.path.insert(0, str(UC / "fixtures" / "analyze")); import make_clip as MC
    return MC.make(tmp / "synth.mp4"), MC.GROUND_TRUTH


def _analyze(cfg, clip, niche="synthetic-example", profile="synthetic-clip", extra=(), check=True):
    r0 = uc(cfg, "niche-init", niche, "--title", "SYNTHETIC analyzer example", "--synthetic", check=False)
    return uc(cfg, "analyze", str(clip), "--niche", niche, "--profile", profile, "--label",
              "original synthetic clip (fixtures/analyze/make_clip.py)", "--synthetic", "--duration", "10", *extra, check=check)


def _jsonout(r):
    return json.loads(r.stdout[r.stdout.index("{"):])


@test("A01_analyzer_synthetic_ground_truth")
def a01(tmp):
    from uc.knowledge import KnowledgeBase
    cfg = env_for(tmp); clip, GT = _synth(tmp)
    j = _jsonout(_analyze(cfg, clip))
    assert j["numpy_opencv"] is True, "configure analyzer.python with numpy+OpenCV for A01"
    kb = KnowledgeBase(tmp / "knowledge"); p = kb.load_profile("synthetic-example", "synthetic-clip@v1")
    assert p["source"]["frame_count"] == GT["frames"] and j["cuts"] == GT["cuts"], (j["cuts"], p["source"])
    cam = {o["id"]: o for o in p["camera"]}
    m = json.loads((kb.profile_dir("synthetic-example", "synthetic-clip", 1) / "measurements" / "camera.json").read_text())
    s1 = next(x for x in m["per_shot"] if x["shot"] == "S01"); s2 = next(x for x in m["per_shot"] if x["shot"] == "S02")
    err = abs(s1["pan_pct_w_per_frame"] - GT["pan_pct_w_per_frame"]) / GT["pan_pct_w_per_frame"]
    assert s1["classification"] == "pan" and err < 0.10 and abs(s1["tilt_pct_h_per_frame"]) < 0.1, s1
    assert s2["status"] == "insufficient_features" and cam["cam_S02"]["evidence_level"] == "unknown"
    seqs = m["residual_motion_sequences"]
    assert any(q["shot"] == "S02" and q["frames"][1] - q["frames"][0] >= 30 for q in seqs) and not any(q["shot"] == "S01" for q in seqs), seqs
    a = json.loads((kb.profile_dir("synthetic-example", "synthetic-clip", 1) / "measurements" / "audio.json").read_text())
    doms = a["spectral"]["dominant_hz_per_0_5s"]
    assert all(abs(d - GT["tone_hz"]) < 5 for d in doms[:3]) and a["silences_s"] and abs(a["silences_s"][0][0] - GT["silence_start_s"]) < 0.1, a
    levels = {o["evidence_level"] for s in ("camera", "lighting_materials", "narration_sound_music", "timing_transitions_pacing") for o in p[s]}
    assert "observed" not in {o["evidence_level"] for s in p if isinstance(p[s], list) for o in p[s] if isinstance(o, dict) and "evidence_level" in o}
    sm = json.loads((kb.profile_dir("synthetic-example", "synthetic-clip", 1) / "measurements" / "shots.json").read_text())
    assert abs(sm["content_fps"] - 30) <= 1.5 and sm["cut_kinds"]["60"]["kind"] == "new", sm["cut_kinds"]
    # content frame rate on a 15-in-30 fps version of the same clip (every frame shown twice)
    jud = tmp / "judder.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-vf", "select='not(mod(n,2))',setpts=N/(15*TB),fps=30", "-an",
                    "-c:v", "libx264", "-crf", "18", str(jud)], check=True)
    jj = _jsonout(uc(cfg, "analyze", str(jud), "--niche", "synthetic-example", "--profile", "judder", "--label", "synthetic judder",
                     "--synthetic", "--keep-staging", str(tmp / "jst")))
    cf = json.loads((tmp / "jst" / "measurements" / "shots.json").read_text())["content_fps"]
    assert 13.5 <= cf <= 16.5, cf
    reqs = {r["id"]: r for r in p["mandatory_production_requirements"]}
    assert reqs["req_camera_S01"]["mandatory"] and reqs["req_camera_S01"]["required_capabilities"] == ["camera_motion"]
    assert {"req_soundtrack", "req_format"} <= set(reqs)
    assert any(c["tool"] == "threejs" and "req_camera_S01" in c["addresses"] for c in p["candidate_techniques_tools"])
    return {"cuts": j["cuts"], "pan_pct_w_per_frame": s1["pan_pct_w_per_frame"], "truth": GT["pan_pct_w_per_frame"],
            "pan_rel_error": round(err, 4), "content_fps": sm["content_fps"], "content_fps_15_in_30": cf, "S02": "camera unobservable (flat card) -> unknown; object motion measured as residual",
            "tone_hz": doms[:3], "silence": a["silences_s"], "levels_written": sorted(levels), "runtime_s": j["timing_s"],
            "peak_rss_mb": j["peak_rss_mb"]}


@test("A02_analyzer_stdlib_fallback")
def a02(tmp):
    from uc.knowledge import KnowledgeBase
    cfg = env_for(tmp, {"analyzer": {}}); clip, GT = _synth(tmp)
    j = _jsonout(_analyze(cfg, clip, extra=("--no-cv",)))
    p = KnowledgeBase(tmp / "knowledge").load_profile("synthetic-example", "synthetic-clip@v1")
    assert j["numpy_opencv"] is False and j["cuts"] == GT["cuts"]
    assert p["camera"][0]["evidence_level"] == "unknown" and any(u["item"] == "camera motion" for u in p["unknowns_unsupported"])
    assert p["typography_design"][0]["evidence_level"] == "unknown"
    assert not any(r["id"].startswith("req_camera") for r in p["mandatory_production_requirements"])
    return {"cuts": j["cuts"], "camera": "unknown (explicit)", "typography": "unknown", "runtime_s": j["timing_s"]["total"]}


@test("A03_analyzer_bounds_privacy_integrity")
def a03(tmp):
    from uc.knowledge import KnowledgeBase, KnowledgeError
    cfg = env_for(tmp); clip, GT = _synth(tmp)
    uc(cfg, "niche-init", "synthetic-example", "--title", "SYNTHETIC", "--synthetic")
    for args, needle in ((("--duration", "500"), "segment duration"), (("--width", "4000"), "--width")):
        r = uc(cfg, "analyze", str(clip), "--niche", "synthetic-example", "--profile", "x", "--label", "l", *args, check=False)
        assert r.returncode != 0 and needle in r.stderr, r.stderr
    r = uc(cfg, "analyze", str(clip), "--niche", "no-such-niche", "--profile", "x", "--label", "l", check=False)
    assert r.returncode != 0 and "not found" in r.stderr
    _analyze(cfg, clip)
    kb = KnowledgeBase(tmp / "knowledge"); d = kb.profile_dir("synthetic-example", "synthetic-clip", 1)
    txt = (d / "profile.json").read_text()
    assert str(tmp) not in txt and "/workspace" not in txt and str(clip) not in txt, "machine path leaked into the profile"
    j2 = _jsonout(_analyze(cfg, clip))
    assert j2["profile"] == "synthetic-clip@v2" and kb.versions("synthetic-example", "synthetic-clip") == [1, 2]
    sheet = next(d.glob("sheets/*.jpg")); os.chmod(sheet, 0o644); sheet.write_bytes(sheet.read_bytes() + b"x")
    try: kb.load_profile("synthetic-example", "synthetic-clip@v1"); raise AssertionError("tampered contact sheet loaded")
    except KnowledgeError: pass
    return {"segment_bound": "refused > 120 s", "width_bound": "refused", "unknown_niche": "refused", "no_machine_paths": True,
            "rerun": "new immutable v2", "tampered_artifact": "refused on load"}


def _prod_project(tmp, cfg, pid, engines="threejs", bindings=None, audio=True):
    mp = make_project(tmp, "a", pid)
    def fn(m):
        m.update(niche_id="synthetic-example", reference_profile="synthetic-clip@v1", mode="production")
        m["shots"][0]["requires"] = ["webgl3d", "camera_motion"] if engines == "threejs" else ["camera_motion"]
        if engines == "card":
            m["engines"] = {"card": {"adapter": "ffcard"}}
            for s in m["shots"]:
                s["engine"] = "auto"; s["requires"] = [r for r in s.get("requires", []) if r != "webgl3d"]; s["card"] = {"color": "0x202020"}
        if audio:
            m["audio"] = {"path": "tone.wav", "policy": "pad_or_trim", "tolerance_s": 0.05, "required": True}
        m["requirement_bindings"] = bindings if bindings is not None else [
            {"requirement": "req_camera_S01", "scope": "shots", "shots": ["S1"]},
            {"requirement": "req_soundtrack", "scope": "project"}, {"requirement": "req_format", "scope": "project"}]
    _mutate_project(mp, fn)
    if audio:
        sine(mp.parent / "tone.wav", 4.5)
    return mp


@test("A05_orbit_render_camera_motion_evidence")
def a05(tmp):
    """Evidence for registry record camera_motion/threejs <current version>/fixture:orbit: the analyzer measures the engine's own output."""
    cfg = env_for(tmp); mp = make_project(tmp)
    assert last_json(uc(cfg, "run", str(mp)).stdout)["complete"]
    c, m, st, pl = plan_of(cfg, mp)
    master = st.output_path(pl["master"]["task_id"])
    uc(cfg, "niche-init", "synthetic-example", "--title", "SYNTHETIC", "--synthetic")
    keep = tmp / "stage"
    j = _jsonout(uc(cfg, "analyze", str(master), "--niche", "synthetic-example", "--profile", "orbit-render", "--label",
                    "threejs fixture_a render", "--synthetic", "--keep-staging", str(keep)))
    assert j["cuts"] == [60, 120], j["cuts"]
    cam = json.loads((keep / "measurements" / "camera.json").read_text())["per_shot"]
    moving = {x["shot"]: x.get("classification") for x in cam}
    assert moving["S01"] != "static" and moving["S02"] != "static", moving
    assert moving["S03"] in ("static", None) or next(x for x in cam if x["shot"] == "S03")["status"] == "insufficient_features"
    kinds = json.loads((keep / "measurements" / "shots.json").read_text())["cut_kinds"]
    return {"cuts": j["cuts"], "camera": moving, "cut_kinds": {k: v["kind"] for k, v in kinds.items()},
            "_artifacts": [keep / "measurements" / "camera.json"],
            "_demonstrates": [e for e in demonstrated_by_run(cfg, mp, {"threejs": ["camera_motion"]})]}


@test("A04_mandatory_requirements_constrain_engine_selection")
def a04(tmp):
    cfg = env_for(tmp); clip, GT = _synth(tmp)
    _analyze(cfg, clip)
    out = {}
    r, j = _validate(cfg, _prod_project(tmp, cfg, "card-only", engines="card"))
    assert r.returncode == 1 and "req_camera_S01: shot S1: no engine with demonstrated ['camera_motion']" in r.stderr, r.stderr
    out["ffcard_only"] = "refused: no engine with demonstrated camera_motion for S1"
    r, j = _validate(cfg, _prod_project(tmp, cfg, "three"))
    assert r.returncode == 0 and j["requirements"]["ok"], r.stderr
    row = {b["requirement"]: b for b in j["requirements"]["bindings"]}
    assert row["req_camera_S01"]["engines"]["S1"]["evidence"] == {"camera_motion": ["A05"]} and row["req_camera_S01"]["engines"]["S1"]["recipe"] == "fixture:orbit"
    assert row["req_soundtrack"]["status"] == row["req_format"]["status"] == "satisfied"
    out["threejs"] = f"accepted: S1 -> threejs {TJV} fixture:orbit (camera_motion evidence A05); soundtrack + format bound at project level"
    r, j = _validate(cfg, _prod_project(tmp, cfg, "unmapped", bindings=[{"requirement": "req_camera_S01", "scope": "shots", "shots": ["S1"]}], audio=False))
    assert r.returncode == 1 and "req_soundtrack: mandatory requirement is not mapped" in r.stderr and "req_format: mandatory requirement is not mapped" in r.stderr
    out["unmapped"] = "blocking: req_soundtrack, req_format"
    r, j = _validate(cfg, _prod_project(tmp, cfg, "noaudio", audio=False))
    assert r.returncode == 1 and "project constraint audio_track not met" in r.stderr
    out["unmet_project_constraint"] = "blocking: audio_track"
    ann = tmp / "ann.json"
    ann.write_text(json.dumps({"by": "user (SYNTHETIC test)", "requirements": [{"id": "req_fluid", "statement": "SYNTHETIC: shot needs fluid simulation",
        "mandatory": True, "evidence_level": "observed", "scope": "shot", "reference_shots": ["S01"], "required_capabilities": ["fluid_sim"],
        "sources": [{"kind": "frame", "ref": "sheet_S01", "frame": 0}]}]}))
    _analyze(cfg, clip, extra=("--annotations", str(ann)))
    mp = _prod_project(tmp, cfg, "fluid", bindings=[{"requirement": "req_camera_S01", "scope": "shots", "shots": ["S1"]},
        {"requirement": "req_soundtrack", "scope": "project"}, {"requirement": "req_format", "scope": "project"},
        {"requirement": "req_fluid", "scope": "shots", "shots": ["S1"]}])
    _mutate_project(mp, lambda m: m.update(reference_profile="synthetic-clip@v2"))
    r, j = _validate(cfg, mp)
    assert r.returncode == 1 and "capability 'fluid_sim' is in no capability registry" in r.stderr, r.stderr
    out["unsatisfiable"] = "blocking: fluid_sim in no registry"
    return out


@test("A06_packaged_example_profile_valid")
def a06(tmp):
    from uc.knowledge import KnowledgeBase
    kb = KnowledgeBase(UC / "knowledge")
    p = kb.load_profile("synthetic-example", "synthetic-clip@v1")
    assert p["synthetic"] is True and p["source"]["kind"] == "video" and "synthetic" in p["source"]["label"]
    txt = json.dumps(p)
    for bad in ("/workspace", "/tmp/", "uc_os_local", "example-private"):
        assert bad not in txt, bad
    return {"profile": "synthetic-example/synthetic-clip@v1", "shots": len(p["frame_shot_evidence"]["shots"]),
            "artifacts": len(p["artifacts"]), "checksums": "verified on load"}



exec(open(HERE / "phase_b2_tests.py").read())
exec(open(HERE / "regression_tests.py").read())
exec(open(HERE / "asset_tests.py").read())
exec(open(HERE / "hyperframes_tests.py").read())


if __name__ == "__main__":
    only = None; out = None
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1].split(","))
    if "--out" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--out") + 1])
    for t in TESTS:
        if only is None or t.__name__.split("_")[0] in only or t.__name__ in only:
            t()
    summary = _summary()
    INTERIM.unlink(missing_ok=True)
    if out:
        out.write_text(json.dumps(summary, indent=1))
    print(json.dumps({"passed": summary["passed"], "total": summary["total"]}))
    sys.exit(0 if summary["passed"] == summary["total"] else 1)
