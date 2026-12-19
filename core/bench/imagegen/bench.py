"""CPU image-generation benchmark: one configuration per CI job.
  python3 bench.py <A|B|B2|C> <main|repro> --out DIR --models DIR --work DIR
A  = stable-diffusion.cpp (pinned release binary) + SD-Turbo GGUF, steps 1/2/4, cfg 1, with and without TAESD
B  = OpenVINO GenAI + OpenVINO/LCM_Dreamshaper_v7-int8-ov, steps 4/6/8, guidance 8.0 (model card)
B2 = OpenVINO GenAI + rupeshs/sdxl-turbo-openvino-int8 (pre-converted IR), steps 1/2/4, guidance 0.0
C  = stable-diffusion.cpp + Z-Image-Turbo Q4_K GGUF + Qwen3-4B Q4_K_M + FLUX ae VAE, 8 steps, cfg 1, few images
Writes DIR/results.jsonl (one record per image), DIR/job.json (system, setup, download, disk), DIR/images/*.png,
DIR/logs/*. Every image is written as soon as it exists, so a timeout keeps what was done.
Needs: python3 with Pillow + numpy, /usr/bin/time, curl, unzip. Nothing is written inside the repository."""
import argparse, hashlib, json, os, platform, re, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPTS = json.loads((HERE / "prompts.json").read_text())
MODELS = json.loads((HERE / "models.json").read_text())
P = {p["id"]: p for p in PROMPTS["prompts"]}


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, **kw)


def pixel_sha(png):
    from PIL import Image
    im = Image.open(png).convert("RGB")
    return hashlib.sha256(im.tobytes()).hexdigest(), im.size


def file_sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def du(p):
    r = sh(["du", "-sb", str(p)])
    return int(r.stdout.split()[0]) if r.returncode == 0 and r.stdout else None


def parse_time_v(text):
    """Values from GNU time -v."""
    out = {}
    m = re.search(r"Maximum resident set size \(kbytes\): (\d+)", text)
    if m:
        out["peak_rss_mb"] = round(int(m.group(1)) / 1024, 1)
    m = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([\d:.]+)", text)
    if m:
        parts = [float(x) for x in m.group(1).split(":")]
        s = 0.0
        for x in parts:
            s = s * 60 + x
        out["proc_wall_s"] = round(s, 2)
    m = re.search(r"Exit status: (\d+)", text)
    if m:
        out["exit_status"] = int(m.group(1))
    return out


def sysinfo(out):
    info = {"uname": platform.uname()._asdict(), "python": sys.version.split()[0], "nproc": os.cpu_count()}
    ls = sh(["lscpu"]).stdout
    (out / "logs" / "lscpu.txt").write_text(ls)
    keep = ("Architecture", "Model name", "CPU(s)", "Thread(s) per core", "Core(s) per socket", "Socket(s)", "CPU max MHz",
            "L2 cache", "L3 cache", "Hypervisor vendor", "Virtualization type")
    info["lscpu"] = {k.strip(): v.strip() for k, v in (l.split(":", 1) for l in ls.splitlines() if ":" in l) if k.strip() in keep}
    flags = next((l.split(":", 1)[1].split() for l in ls.splitlines() if l.startswith("Flags")), [])
    info["isa"] = sorted(f for f in flags if f in ("avx", "avx2", "fma", "f16c", "avx512f", "avx512_vnni", "avx512_bf16", "amx_tile", "avx_vnni"))
    info["free"] = sh(["free", "-m"]).stdout
    info["df_root"] = sh(["df", "-B1", "/"]).stdout
    return info


def plan(cfg, role):
    """List of settings; each setting = dict(steps, cfg, taesd, w, h, items=[(prompt_id, seed)])."""
    allp = []
    for p in PROMPTS["prompts"]:
        for s in (PROMPTS["consistency_seeds"] if p.get("consistency") else PROMPTS["seeds"]):
            allp.append((p["id"], s))
    rep = [("p01_portrait", 1001), ("p02_cartoon_cutout", 1001), ("p06_product", 1001)]
    hires = [("p02_cartoon_cutout", 1001), ("p04_room", 1001), ("p05_landscape", 1001)]
    S = []
    if cfg == "A" and role == "tune":
        # sd.cpp CPU flag variants on one image (run 50468724314 measured 8.7 s/step and 32.8 s VAE decode at 512²)
        one = [("p01_portrait", 1001)]
        for tag, extra in [("default", []), ("fa_off", ["--attn-type", "off"]), ("t2", ["--threads", "2"]),
                           ("vae_tiling", ["--vae-tiling"]), ("conv_direct_on", ["--conv-direct", "on"]),
                           ("mmap", ["--mmap"])]:
            S.append(dict(steps=4, cfg=1.0, taesd=False, w=512, h=512, items=one, extra=extra, variant=tag))
        return S
    if cfg == "A":
        if role == "main":
            for taesd in (True, False):
                for st in (1, 2, 4):
                    S.append(dict(steps=st, cfg=1.0, taesd=taesd, w=512, h=512, items=list(allp)))
            S.append(dict(steps=4, cfg=1.0, taesd=False, w=768, h=768, items=hires))
        else:
            S += [dict(steps=2, cfg=1.0, taesd=True, w=512, h=512, items=rep), dict(steps=4, cfg=1.0, taesd=False, w=512, h=512, items=rep)]
    if cfg == "B":
        if role == "main":
            for st in (4, 6, 8):
                S.append(dict(steps=st, cfg=8.0, taesd=False, w=512, h=512, items=list(allp)))
            S.append(dict(steps=4, cfg=8.0, taesd=False, w=768, h=768, items=hires))
        else:
            S.append(dict(steps=4, cfg=8.0, taesd=False, w=512, h=512, items=rep))
    elif cfg == "B2":
        if role == "main":
            for st in (1, 2, 4):
                S.append(dict(steps=st, cfg=0.0, taesd=False, w=512, h=512, items=list(allp)))
            S.append(dict(steps=2, cfg=0.0, taesd=False, w=768, h=768, items=hires))
        else:
            S.append(dict(steps=2, cfg=0.0, taesd=False, w=512, h=512, items=rep))
    elif cfg == "C":
        if role == "main":
            S.append(dict(steps=8, cfg=1.0, taesd=False, w=512, h=512,
                          items=[("p01_portrait", 1001), ("p02_cartoon_cutout", 1001), ("p07_heart", 1001)]))
            S.append(dict(steps=8, cfg=1.0, taesd=False, w=1024, h=576, items=[("p04_room", 1001)]))
            S.append(dict(steps=8, cfg=1.0, taesd=False, w=512, h=512, items=[("p01_portrait", 1001)], repeat=True))
        else:
            S.append(dict(steps=8, cfg=1.0, taesd=False, w=512, h=512, items=[("p01_portrait", 1001)]))
    # in-job determinism: re-run two images of the first setting at the end (fresh process for sd.cpp)
    if cfg in ("A", "B", "B2") and role == "main":
        f = S[0]
        S.append(dict(f, items=[("p01_portrait", 1001), ("p06_product", 1002)], repeat=True))
    return S


def label(cfg, st):
    return f"{cfg}_s{st['steps']}{'_taesd' if st['taesd'] else ''}_{st['w']}x{st['h']}" + (f"_{st['variant']}" if st.get("variant") else "")


# ---------------- stable-diffusion.cpp (A, C) ----------------
def sdcpp_setup(models, work, job):
    t0 = time.time()
    d = work / "sdcpp"; d.mkdir(parents=True, exist_ok=True)
    r = sh([sys.executable, str(HERE / "fetch.py"), "sdcpp", str(d), str(work / "fetch_sdcpp.json")])
    if r.returncode:
        raise SystemExit("sd.cpp release download failed: " + r.stdout + r.stderr)
    z = d / MODELS["sdcpp"]["asset"]
    r = sh(["unzip", "-o", "-q", str(z), "-d", str(d / "bin")])
    if r.returncode:
        raise SystemExit("unzip failed: " + r.stderr)
    cli = next((d / "bin").rglob("sd-cli"))
    cli.chmod(0o755)
    job["setup"] = {"what": f"sd.cpp release {MODELS['sdcpp']['tag']} ({MODELS['sdcpp']['asset']}, sha256 {MODELS['sdcpp']['sha256']})",
                    "setup_s": round(time.time() - t0, 2), "fetch": json.loads((work / "fetch_sdcpp.json").read_text()),
                    "install_bytes": du(d / "bin")}
    env = dict(os.environ, LD_LIBRARY_PATH=str(cli.parent) + ":" + os.environ.get("LD_LIBRARY_PATH", ""))
    v = subprocess.run([str(cli), "--version"], capture_output=True, text=True, env=env)
    h = subprocess.run([str(cli), "-h"], capture_output=True, text=True, env=env)
    job["setup"]["version_output"] = (v.stdout + v.stderr).strip()[:500]
    return cli, env, h.stdout + h.stderr


TIMING = re.compile(r"([A-Za-z_][\w .:/-]{0,60}?) completed in ([\d.]+) ?(ms|s)\b")


def parse_sd_log(text):
    t = {}
    for name, val, unit in TIMING.findall(text):
        v = float(val) / (1000 if unit == "ms" else 1)
        k = name.strip()
        t[k] = round(t.get(k, 0) + v, 3)
    return t


def sdcpp_run(cfg, role, out, models, work, job):
    cli, env, helptext = sdcpp_setup(models, work, job)
    (out / "logs" / "sd-cli-help.txt").write_text(helptext)
    threads = os.cpu_count() or 4
    md = models
    if cfg == "A":
        base = ["--model", str(md / "sd_turbo/sd_turbo-f16-q8_0.gguf"), "--sampling-method", "euler_a"]
        model_id = "Green-Sky/SD-Turbo-GGUF sd_turbo-f16-q8_0.gguf (UNet q8_0, rest f16)"
    else:
        base = ["--diffusion-model", str(md / "zimage/z_image_turbo-Q4_K.gguf"), "--llm", str(md / "zimage/Qwen3-4B-Instruct-2507-Q4_K_M.gguf"),
                "--vae", str(md / "zimage/ae.safetensors")]
        model_id = "leejet/Z-Image-Turbo-GGUF z_image_turbo-Q4_K.gguf + unsloth Qwen3-4B-Instruct-2507-Q4_K_M + Comfy-Org ae.safetensors (FLUX VAE)"
    common = ["--rng", "cpu", "--threads", str(threads)]
    first = True
    n_fail = 0
    for st in plan(cfg, role):
        lab = label(cfg, st)
        for pid, seed in st["items"]:
            tag = f"{lab}_{pid}_{seed}" + ("_rep" if st.get("repeat") else "")
            png = out / "images" / f"{tag}.png"
            extra = list(st.get("extra", []))
            if "--threads" in extra:
                c = list(common); i = c.index("--threads"); del c[i:i + 2]
            else:
                c = common
            args = [str(cli)] + base + (["--taesd", str(md / "taesd/diffusion_pytorch_model.safetensors")] if st["taesd"] else []) + c + extra + [
                "--prompt", P[pid]["text"], "--cfg-scale", str(st["cfg"]), "--steps", str(st["steps"]), "--width", str(st["w"]), "--height", str(st["h"]),
                "--seed", str(seed), "--output", str(png), "-v"]
            t0 = time.time()
            r = subprocess.run(["/usr/bin/time", "-v"] + args, capture_output=True, text=True, env=env)
            wall = time.time() - t0
            log = r.stdout + "\n" + r.stderr
            (out / "logs" / f"{tag}.log").write_text(log)
            rec = dict(config=cfg, role=role, setting=lab, runtime="stable-diffusion.cpp " + MODELS["sdcpp"]["tag"], model=model_id,
                       steps=st["steps"], cfg_scale=st["cfg"], taesd=st["taesd"], width=st["w"], height=st["h"], prompt_id=pid, seed=seed,
                       repeat=bool(st.get("repeat")), cold=first, threads=threads, extra_args=extra, rng="cpu", wall_s=round(wall, 2), returncode=r.returncode,
                       timings=parse_sd_log(log), **parse_time_v(r.stderr))
            if r.returncode == 0 and png.is_file():
                rec["file"] = png.name; rec["png_sha256"] = file_sha(png); rec["pixel_sha256"], _ = pixel_sha(png)
            else:
                n_fail += 1
                rec["error_tail"] = log[-1500:]
            with open(out / "results.jsonl", "a") as f:
                f.write(json.dumps(rec) + "\n")
            print(json.dumps({k: rec.get(k) for k in ("setting", "prompt_id", "seed", "wall_s", "peak_rss_mb", "returncode", "timings")}), flush=True)
            if first and "file" not in rec:
                raise SystemExit("first image failed; aborting this job\n" + log[-4000:])
            first = False
    return n_fail


# ---------------- OpenVINO GenAI (B, B2) ----------------
def ov_setup(cfg, work, job):
    t0 = time.time()
    v = MODELS["pip"]
    r = sh([sys.executable, "-m", "pip", "install", "-q", f"openvino-genai=={v['openvino-genai']}", f"openvino=={v['openvino']}",
            f"openvino-tokenizers=={v['openvino-tokenizers']}"])
    if r.returncode:
        raise SystemExit("pip install openvino-genai failed: " + r.stderr[-2000:])
    job["setup"] = {"what": f"pip openvino-genai=={v['openvino-genai']} openvino=={v['openvino']} openvino-tokenizers=={v['openvino-tokenizers']} (no torch)",
                    "setup_s": round(time.time() - t0, 2)}
    site = sh([sys.executable, "-c", "import openvino,openvino_genai,os;print(os.path.dirname(os.path.dirname(openvino.__file__)))"]).stdout.strip()
    job["setup"]["install_bytes"] = sum(du(Path(site) / x) or 0 for x in ("openvino", "openvino_genai", "openvino_tokenizers"))


def b2_prepare(models, work, job):
    """rupeshs/sdxl-turbo-openvino-int8 (2023 optimum export) is not directly loadable by GenAI's Text2ImagePipeline:
    (1) it ships HF tokenizers, not OpenVINO tokenizer IR -> convert both with openvino-tokenizers (transformers extra, no torch);
    (2) model_index.json names StableDiffusionXLImg2ImgPipeline -> set StableDiffusionXLPipeline;
    (3) text encoder input_ids are i32 while GenAI feeds i64 (run 50468724314: 'i64 is not representable as pointer to i32')
        -> add an i64->i32 input conversion with openvino PrePostProcessor (weights untouched).
    All edits go into a hard-linked copy so the sha256-verified cached originals stay intact. Cost recorded."""
    src = models / "sdxl_turbo_int8_ov"
    d = work / "sdxl_turbo_int8_ov_prepared"
    shutil.rmtree(d, ignore_errors=True)
    sh(["cp", "-al", str(src), str(d)])
    t0 = time.time()
    v = MODELS["pip"]["openvino-tokenizers"]
    r = sh([sys.executable, "-m", "pip", "install", "-q", f"openvino-tokenizers[transformers]=={v}"])
    if r.returncode:
        raise SystemExit("pip install openvino-tokenizers[transformers] failed: " + r.stderr[-2000:])
    t1 = time.time()
    conv = shutil.which("convert_tokenizer") or str(Path(sys.executable).parent / "convert_tokenizer")
    for tk in ("tokenizer", "tokenizer_2"):
        r = sh([conv, str(d / tk), "--with-detokenizer", "-o", str(d / tk)])
        if r.returncode:
            raise SystemExit(f"convert_tokenizer {tk} failed: " + (r.stdout + r.stderr)[-2000:])
    t2 = time.time()
    mi = d / "model_index.json"
    j = json.loads(mi.read_text()); orig = j.get("_class_name"); j["_class_name"] = "StableDiffusionXLPipeline"
    mi.unlink(); mi.write_text(json.dumps(j, indent=2))
    fix = ("import openvino as ov, sys, os\n"
           "core = ov.Core()\n"
           "for te in sys.argv[1:]:\n"
           "    m = core.read_model(te + '/openvino_model.xml')\n"
           "    i = m.input('input_ids')\n"
           "    if i.get_element_type() == ov.Type.i64: print(te, 'already i64'); continue\n"
           "    p = ov.preprocess.PrePostProcessor(m); p.input('input_ids').tensor().set_element_type(ov.Type.i64); m = p.build()\n"
           "    for f in ('openvino_model.xml', 'openvino_model.bin'): os.unlink(te + '/' + f)\n"
           "    ov.save_model(m, te + '/openvino_model.xml', compress_to_fp16=False); print(te, 'i32 -> i64 input')\n")
    r = sh([sys.executable, "-c", fix, str(d / "text_encoder"), str(d / "text_encoder_2")])
    if r.returncode:
        raise SystemExit("text encoder input fix failed: " + (r.stdout + r.stderr)[-2000:])
    job["b2_prepare"] = {"pip_transformers_s": round(t1 - t0, 2), "convert_tokenizers_s": round(t2 - t1, 2),
                         "text_encoder_fix": r.stdout.strip(), "text_encoder_fix_s": round(time.time() - t2, 2),
                         "model_index_class_name": f"{orig} -> StableDiffusionXLPipeline (in prepared copy)"}
    return d


def ov_child(spec_path):
    """Runs inside /usr/bin/time -v: one pipeline load, then every image of one setting."""
    import numpy as np
    import openvino_genai as og
    from PIL import Image
    spec = json.loads(Path(spec_path).read_text())
    out = Path(spec["out"])
    t0 = time.time()
    pipe = og.Text2ImagePipeline(spec["model_dir"], "CPU")
    load_s = time.time() - t0
    first = True
    for pid, seed in spec["items"]:
        marks = []
        cb = lambda step, n, latent: (marks.append(time.time()), False)[1]
        t1 = time.time()
        img = pipe.generate(P[pid]["text"], width=spec["w"], height=spec["h"], num_inference_steps=spec["steps"],
                            guidance_scale=spec["cfg"], rng_seed=seed, callback=cb)
        dt = time.time() - t1
        arr = np.asarray(img.data)[0]
        tag = f"{spec['label']}_{pid}_{seed}" + ("_rep" if spec.get("repeat") else "")
        png = out / "images" / f"{tag}.png"
        Image.fromarray(arr).save(png)
        steps_dt = [round(b - a, 3) for a, b in zip([t1] + marks[:-1], marks)]
        pm = {}
        try:
            m = pipe.get_performance_metrics()
            for a in dir(m):
                if a.startswith("get_"):
                    try:
                        val = getattr(m, a)()
                        pm[a[4:]] = val if isinstance(val, (int, float)) else (list(val) if hasattr(val, "__iter__") and not isinstance(val, str) else str(val))
                        if hasattr(val, "mean"):
                            pm[a[4:]] = {"mean": val.mean, "std": val.std}
                    except Exception as e:  # noqa: BLE001 - metric not available for this pipeline
                        pm[a[4:]] = f"n/a ({type(e).__name__})"
        except Exception as e:  # noqa: BLE001
            pm = {"error": str(e)}
        rec = dict(prompt_id=pid, seed=seed, infer_s=round(dt, 3), step_s=steps_dt, load_s=round(load_s, 2), cold=first,
                   file=png.name, png_sha256=file_sha(png), pixel_sha256=hashlib.sha256(arr.tobytes()).hexdigest(), ov_metrics=pm)
        with open(spec["partial"], "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        print(json.dumps({k: rec[k] for k in ("prompt_id", "seed", "infer_s", "cold")}), flush=True)
        first = False


def ov_run(cfg, role, out, models, work, job):
    ov_setup(cfg, work, job)
    if cfg == "B2":
        mdir = b2_prepare(models, work, job)
        model_id = "rupeshs/sdxl-turbo-openvino-int8 (OpenVINO IR, INT8 weights; tokenizers converted on runner)"
    else:
        mdir, model_id = models / "lcm_dreamshaper_v7_int8_ov", "OpenVINO/LCM_Dreamshaper_v7-int8-ov (OpenVINO IR, INT8_ASYM weights)"
    import openvino_genai  # noqa: F401 - confirm import after install
    ver = sh([sys.executable, "-c", "import openvino as o, openvino_genai as g; print(o.__version__, g.__version__)"]).stdout.strip()
    job["setup"]["version_output"] = ver
    n_fail, first_proc = 0, True
    for st in plan(cfg, role):
        lab = label(cfg, st)
        partial = work / f"{lab}{'_rep' if st.get('repeat') else ''}.jsonl"
        partial.unlink(missing_ok=True)
        spec = dict(model_dir=str(mdir), out=str(out), items=st["items"], steps=st["steps"], cfg=st["cfg"], w=st["w"], h=st["h"],
                    label=lab, repeat=bool(st.get("repeat")), partial=str(partial))
        sp = work / f"spec_{lab}.json"; sp.write_text(json.dumps(spec))
        t0 = time.time()
        r = subprocess.run(["/usr/bin/time", "-v", sys.executable, __file__, "--ov-child", str(sp)], capture_output=True, text=True)
        wall = time.time() - t0
        (out / "logs" / f"{lab}{'_rep' if st.get('repeat') else ''}.log").write_text(r.stdout + "\n" + r.stderr)
        tv = parse_time_v(r.stderr)
        done = [json.loads(l) for l in partial.read_text().splitlines()] if partial.is_file() else []
        for d in done:
            rec = dict(config=cfg, role=role, setting=lab, runtime=f"openvino-genai {ver}", model=model_id, steps=st["steps"], cfg_scale=st["cfg"],
                       taesd=False, width=st["w"], height=st["h"], repeat=bool(st.get("repeat")), rng="rng_seed (CppStdGenerator; TorchGenerator needs torch)",
                       proc_wall_s=tv.get("proc_wall_s"), peak_rss_mb=tv.get("peak_rss_mb"), returncode=r.returncode, first_process=first_proc, **d)
            rec["cold"] = bool(d["cold"] and first_proc)
            with open(out / "results.jsonl", "a") as f:
                f.write(json.dumps(rec, default=str) + "\n")
        if r.returncode or len(done) < len(st["items"]):
            n_fail += len(st["items"]) - len(done)
            with open(out / "results.jsonl", "a") as f:
                f.write(json.dumps(dict(config=cfg, role=role, setting=lab, returncode=r.returncode, missing=len(st["items"]) - len(done),
                                        error_tail=(r.stdout + r.stderr)[-3000:], wall_s=round(wall, 2))) + "\n")
            print((r.stdout + r.stderr)[-3000:], flush=True)
            if not done and first_proc:
                raise SystemExit("first OpenVINO process produced nothing; aborting")
        first_proc = False
    return n_fail


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--ov-child":
        return ov_child(sys.argv[2])
    ap = argparse.ArgumentParser()
    ap.add_argument("cfg", choices=["A", "B", "B2", "C"]); ap.add_argument("role", choices=["main", "repro", "tune"])
    ap.add_argument("--out", required=True); ap.add_argument("--models", required=True); ap.add_argument("--work", required=True)
    a = ap.parse_args()
    out, models, work = Path(a.out), Path(a.models), Path(a.work)
    for d in (out / "images", out / "logs", models, work):
        d.mkdir(parents=True, exist_ok=True)
    job = {"config": a.cfg, "role": a.role, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "system": sysinfo(out)}
    job["df_before_bytes_used"] = shutil.disk_usage("/").used
    # models: fetch (cache-restored files are only verified)
    r = sh([sys.executable, str(HERE / "fetch.py"), a.cfg, str(models), str(work / "fetch_models.json")])
    job["models_fetch"] = json.loads((work / "fetch_models.json").read_text()) if (work / "fetch_models.json").is_file() else None
    if r.returncode:
        (out / "job.json").write_text(json.dumps(job, indent=1)); raise SystemExit("model fetch failed: " + r.stdout + r.stderr)
    job["models_bytes_on_disk"] = du(models)
    (out / "job.json").write_text(json.dumps(job, indent=1, default=str))
    t0 = time.time()
    try:
        n_fail = sdcpp_run(a.cfg, a.role, out, models, work, job) if a.cfg in ("A", "C") else ov_run(a.cfg, a.role, out, models, work, job)
    finally:
        job["run_s"] = round(time.time() - t0, 2)
        job["df_after_bytes_used"] = shutil.disk_usage("/").used
        job["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        (out / "job.json").write_text(json.dumps(job, indent=1, default=str))
    print("failed images:", n_fail)
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
