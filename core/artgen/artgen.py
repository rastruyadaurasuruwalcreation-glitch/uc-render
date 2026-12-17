"""Run one uc.artgen job with stable-diffusion.cpp; writes PNGs + manifest (seeds, args, model sha256, timings)."""
import hashlib, json, os, subprocess, sys, time
spec, job, models, sd, out = sys.argv[1:6]
S = json.load(open(spec)); J = S["jobs"][job]; os.makedirs(out, exist_ok=True)
def sha(p):
    h = hashlib.sha256(); f = open(p, "rb")
    for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
H = subprocess.run([sd, "--help"], capture_output=True, text=True).stdout + subprocess.run([sd, "--help"], capture_output=True, text=True).stderr
opt = lambda f: f in H
print("flags:", {f: opt(f) for f in ["--rng", "--vae-tiling", "--threads", "--seed", "--llm"]}, flush=True)
m = {k: os.path.join(models, os.path.basename(v)) for k, v in S["model"].items() if k != "licence"}
man = {"spec": S["schema"], "job": job, "models": {k: {"file": os.path.basename(p), "sha256": sha(p)} for k, p in m.items()}, "images": []}
for seed in J["seeds"]:
    o = os.path.join(out, f"{job}_s{seed}.png")
    a = [sd, "--diffusion-model", m["diffusion"], "--llm", m["llm"], "--vae", m["vae"], "-p", J["prompt"],
         "--cfg-scale", str(S["sampler"]["cfg"]), "--steps", str(S["sampler"]["steps"]), "-W", str(J["w"]), "-H", str(J["h"]),
         "--seed", str(seed), "-o", o]
    if opt("--rng"): a += ["--rng", S["sampler"]["rng"]]
    if opt("--vae-tiling"): a += ["--vae-tiling"]
    if opt("--threads"): a += ["--threads", str(os.cpu_count())]
    t = time.time(); r = subprocess.run(a); dt = round(time.time() - t, 1)
    print(f"{job} seed {seed}: exit {r.returncode} in {dt}s", flush=True)
    man["images"].append({"file": os.path.basename(o), "seed": seed, "seconds": dt, "exit": r.returncode, "sha256": sha(o) if os.path.exists(o) else None})
    json.dump(man, open(os.path.join(out, f"manifest_{job}.json"), "w"), indent=1)
