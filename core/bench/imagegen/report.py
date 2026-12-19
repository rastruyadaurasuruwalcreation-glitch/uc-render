"""Merge the benchmark job outputs into tables, determinism checks, cutout-suitability notes and contact sheets.
  python3 report.py <artifacts_root> <out_dir>
<artifacts_root> holds one folder per job (imgbench-<cfg>-<role>/ with results.jsonl, job.json, images/).
Writes out_dir/summary.csv, summary.md, images.csv, determinism.json, cutout.json, sheet_<cfg>.jpg, sheet_combined.jpg,
cutouts_<cfg>.jpg. Needs Pillow, numpy, opencv-python-headless.
The cutout score is an AUTOMATED HEURISTIC on an OpenCV GrabCut mask (rect init) - a screening hint, not a quality verdict."""
import csv, json, statistics as stt, sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
PROMPTS = {p["id"]: p for p in json.loads((HERE / "prompts.json").read_text())["prompts"]}
ORDER = ["A", "B", "B2", "C"]


def font(n):
    try:
        return ImageFont.load_default(size=n)
    except TypeError:
        return ImageFont.load_default()


def load(root):
    jobs, recs = {}, []
    for d in sorted(Path(root).iterdir()):
        if not d.is_dir() or not (d / "results.jsonl").is_file():
            continue
        jf = d / "job.json"
        job = json.loads(jf.read_text()) if jf.is_file() else {}
        key = f"{job.get('config', d.name)}-{job.get('role', '?')}"
        jobs[key] = dict(job, _dir=str(d))
        for l in (d / "results.jsonl").read_text().splitlines():
            r = json.loads(l)
            r["_dir"] = str(d)
            recs.append(r)
    return jobs, recs


def infer_s(r):
    """Per-image generation seconds without model loading. OpenVINO: generate() wall. sd.cpp: the CLI's own
    'generate_image'-style timing when present, else sampling+decode timings, else process wall minus load timings."""
    if r.get("infer_s") is not None:
        return r["infer_s"]
    t = r.get("timings") or {}
    for k, v in t.items():
        if "generate" in k.lower():
            return v
    parts = [v for k, v in t.items() if any(x in k.lower() for x in ("sampl", "decod", "condition", "encode"))]
    if parts:
        return round(sum(parts), 3)
    loads = sum(v for k, v in t.items() if "load" in k.lower())
    return round(r.get("wall_s", 0) - loads, 3) if r.get("wall_s") else None


def load_s(r):
    if r.get("load_s") is not None:
        return r["load_s"]
    t = r.get("timings") or {}
    v = [x for k, x in t.items() if "load" in k.lower()]
    return round(sum(v), 3) if v else None


def step_s(r):
    if isinstance(r.get("step_s"), list) and r["step_s"]:
        return round(stt.median(r["step_s"]), 3)
    t = r.get("timings") or {}
    v = [x for k, x in t.items() if "sampl" in k.lower()]
    return round(v[0] / r["steps"], 3) if v and r.get("steps") else None


def cutout(path):
    import cv2
    im = cv2.imread(str(path))
    h, w = im.shape[:2]
    s = 256 / max(h, w)
    sm = cv2.resize(im, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    hh, ww = sm.shape[:2]
    mask = np.zeros((hh, ww), np.uint8)
    m = int(0.04 * min(hh, ww))
    bg, fg = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    cv2.grabCut(sm, mask, (m, m, ww - 2 * m, hh - 2 * m), bg, fg, 5, cv2.GC_INIT_WITH_RECT)
    fgm = ((mask == 1) | (mask == 3)).astype(np.uint8)
    frac = float(fgm.mean())
    n, lab, stats, _ = cv2.connectedComponentsWithStats(fgm, 8)
    areas = sorted(stats[1:, cv2.CC_STAT_AREA], reverse=True)
    largest = float(areas[0] / max(1, fgm.sum())) if areas else 0.0
    border = np.concatenate([fgm[:m + 2].ravel(), fgm[-m - 2:].ravel(), fgm[:, :m + 2].ravel(), fgm[:, -m - 2:].ravel()])
    border_fg = float(border.mean())
    bgpix = sm[fgm == 0]
    bg_std = float(bgpix.std(axis=0).mean()) if len(bgpix) else 0.0
    k = np.ones((5, 5), np.uint8)
    inner = cv2.erode(fgm, k) ^ fgm
    outer = cv2.dilate(fgm, k) ^ fgm
    contrast = float(abs(sm[inner > 0].mean(axis=0) - sm[outer > 0].mean(axis=0)).mean()) if inner.any() and outer.any() else 0.0
    score, why = 5, []
    if frac < 0.03 or frac > 0.85:
        score, why = 1, [f"mask covers {frac:.0%} of frame"]
    else:
        if border_fg > 0.15: score -= 2; why.append("subject cut by frame edge")
        elif border_fg > 0.05: score -= 1; why.append("touches frame edge")
        if largest < 0.7: score -= 2; why.append("mask fragmented")
        elif largest < 0.9: score -= 1; why.append("stray mask islands")
        if bg_std > 40: score -= 1; why.append("busy background")
        if contrast < 25: score -= 1; why.append("low edge contrast")
    score = max(1, min(5, score))
    cut = Image.fromarray(cv2.cvtColor(sm, cv2.COLOR_BGR2RGB)).convert("RGBA")
    a = Image.fromarray(cv2.GaussianBlur(fgm * 255, (3, 3), 0))
    cut.putalpha(a)
    return dict(score=score, why=", ".join(why) or "clean", fg_frac=round(frac, 3), largest_cc=round(largest, 3),
                border_fg=round(border_fg, 3), bg_std=round(bg_std, 1), edge_contrast=round(contrast, 1)), cut


def checker(size, sq=12):
    w, h = size
    c = Image.new("RGB", size, (235, 235, 235)); d = ImageDraw.Draw(c)
    for y in range(0, h, sq):
        for x in range(0, w, sq):
            if (x // sq + y // sq) % 2:
                d.rectangle([x, y, x + sq - 1, y + sq - 1], fill=(200, 200, 200))
    return c


def sheet(rows, title, path, tw=180):
    """rows = [(row_label, [(image_path_or_PIL, caption_lines)])]"""
    f, fb = font(12), font(18)
    lab_w, cap_h, pad = 190, 44, 6
    ncol = max(len(c) for _, c in rows) if rows else 1
    W = lab_w + ncol * (tw + pad) + pad
    hs = []
    for _, cells in rows:
        mh = 0
        for im, _ in cells:
            i = im if isinstance(im, Image.Image) else Image.open(im)
            mh = max(mh, int(tw * i.height / i.width))
        hs.append(mh + cap_h + pad)
    H = 40 + sum(hs) + pad
    S = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(S)
    d.text((pad, 10), title, fill="black", font=fb)
    y = 40
    for (rl, cells), rh in zip(rows, hs):
        d.multiline_text((pad, y + 4), rl, fill="black", font=f, spacing=2)
        x = lab_w
        for im, cap in cells:
            i = im if isinstance(im, Image.Image) else Image.open(im)
            i = i.copy(); i.thumbnail((tw, 10000))
            if i.mode == "RGBA":
                bgc = checker(i.size); bgc.paste(i, (0, 0), i); i = bgc
            S.paste(i.convert("RGB"), (x, y))
            d.multiline_text((x, y + i.height + 2), "\n".join(cap), fill="black", font=f, spacing=1)
            x += tw + pad
        y += rh
    S.save(path, quality=88)
    return path


def fmt(v, n=1):
    return "" if v is None else (f"{v:.{n}f}" if isinstance(v, float) else str(v))


def main():
    root, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    jobs, recs = load(root)
    ok = [r for r in recs if r.get("file")]
    # ---- cutout notes
    cut, cutimgs = {}, {}
    for r in ok:
        p = Path(r["_dir"]) / "images" / r["file"]
        try:
            c, im = cutout(p)
        except Exception as e:  # noqa: BLE001
            c, im = {"score": None, "why": f"error {e}"}, None
        r["cutout"] = c; cut[r["file"]] = c
        if im is not None and PROMPTS.get(r.get("prompt_id"), {}).get("cutout"):
            cutimgs[r["file"]] = im
    (out / "cutout.json").write_text(json.dumps(cut, indent=1))
    # ---- determinism
    det = []
    main_by = {}
    for r in ok:
        if r["role"] == "main" and not r.get("repeat"):
            main_by[(r["config"], r["setting"], r["prompt_id"], r["seed"])] = r
    for r in ok:
        k = (r["config"], r["setting"], r["prompt_id"], r["seed"])
        if (r.get("repeat") or r["role"] == "repro") and k in main_by:
            m = main_by[k]
            same = m["pixel_sha256"] == r["pixel_sha256"]
            e = dict(kind="in-job repeat" if r["role"] == "main" else "cross-job (separate runner)", config=k[0], setting=k[1], prompt_id=k[2],
                     seed=k[3], identical=same, cpu_main=jobs.get(f"{k[0]}-main", {}).get("system", {}).get("lscpu", {}).get("Model name"),
                     cpu_other=jobs.get(f"{k[0]}-{r['role']}", {}).get("system", {}).get("lscpu", {}).get("Model name"))
            if not same:
                a = np.asarray(Image.open(Path(m["_dir"]) / "images" / m["file"]).convert("RGB"), np.int16)
                b = np.asarray(Image.open(Path(r["_dir"]) / "images" / r["file"]).convert("RGB"), np.int16)
                if a.shape == b.shape:
                    dd = np.abs(a - b)
                    e.update(max_abs_diff=int(dd.max()), mean_abs_diff=round(float(dd.mean()), 3), pct_pixels_changed=round(float((dd.max(axis=2) > 0).mean() * 100), 2))
            det.append(e)
    (out / "determinism.json").write_text(json.dumps(det, indent=1))
    # ---- per-image table
    with open(out / "images.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["config", "role", "setting", "prompt_id", "seed", "repeat", "cold", "infer_s", "load_s", "step_s", "proc_wall_s", "peak_rss_mb",
                    "cutout_score", "cutout_note", "pixel_sha256", "file"])
        for r in ok:
            w.writerow([r["config"], r["role"], r["setting"], r["prompt_id"], r["seed"], r.get("repeat"), r.get("cold"), infer_s(r), load_s(r), step_s(r),
                        r.get("proc_wall_s") or r.get("wall_s"), r.get("peak_rss_mb"), r["cutout"].get("score"), r["cutout"].get("why"), r["pixel_sha256"], r["file"]])
    # ---- per-setting summary
    rows = []
    settings = []
    for r in ok:
        if r["role"] == "main" and not r.get("repeat") and (r["config"], r["setting"]) not in settings:
            settings.append((r["config"], r["setting"]))
    settings.sort(key=lambda s: (ORDER.index(s[0]) if s[0] in ORDER else 9))
    for cfg, st in settings:
        rs = [r for r in ok if r["config"] == cfg and r["setting"] == st and r["role"] == "main" and not r.get("repeat")]
        warm = [infer_s(r) for r in rs if not r.get("cold") and infer_s(r) is not None]
        cold = [r for r in rs if r.get("cold")]
        walls = [r.get("wall_s") or r.get("proc_wall_s") for r in rs]
        job = jobs.get(f"{cfg}-main", {})
        mf = job.get("models_fetch") or {}
        dj = [e for e in det if e["config"] == cfg and e["setting"] == st]
        cs = [r["cutout"]["score"] for r in rs if PROMPTS[r["prompt_id"]].get("cutout") and r["cutout"].get("score")]
        r0 = rs[0]
        per_img_wall = stt.median([r["wall_s"] for r in rs if r.get("wall_s")]) if any(r.get("wall_s") for r in rs) else None
        rows.append(dict(
            config=cfg, setting=st, runtime=r0.get("runtime"), model=r0.get("model"), steps=r0.get("steps"), cfg_scale=r0.get("cfg_scale"),
            taesd=r0.get("taesd"), res=f"{r0['width']}x{r0['height']}", n=len(rs),
            cold_first_image_s=(cold[0].get("wall_s") or (cold[0].get("load_s", 0) + cold[0].get("infer_s", 0))) if cold else None,
            warm_median_s=round(stt.median(warm), 2) if warm else None, warm_max_s=round(max(warm), 2) if warm else None,
            per_image_process_wall_s=per_img_wall,
            s_per_step=round(stt.median([step_s(r) for r in rs if step_s(r)]), 3) if any(step_s(r) for r in rs) else None,
            load_s=round(stt.median([load_s(r) for r in rs if load_s(r) is not None]), 2) if any(load_s(r) is not None for r in rs) else None,
            peak_rss_gb=round(max(r.get("peak_rss_mb") or 0 for r in rs) / 1024, 2),
            imgs_per_hour=round(3600 / (per_img_wall or stt.median(warm)), 0) if (warm or per_img_wall) else None,
            in_job_repeat=("identical" if all(e["identical"] for e in dj if e["kind"].startswith("in")) else "DIFFERENT") if any(e["kind"].startswith("in") for e in dj) else "",
            cross_job=("identical" if all(e["identical"] for e in dj if e["kind"].startswith("cross")) else "DIFFERENT") if any(e["kind"].startswith("cross") for e in dj) else "",
            cutout_mean=round(stt.mean(cs), 2) if cs else None,
            setup_s=(job.get("setup") or {}).get("setup_s"), download_bytes=mf.get("downloaded_bytes"), download_s=mf.get("wall_s"),
            model_disk_bytes=job.get("models_bytes_on_disk")))
    keys = list(rows[0].keys()) if rows else []
    with open(out / "summary.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys); w.writeheader(); w.writerows(rows)
    md = ["| config | setting | n | cold 1st img s | warm median s | warm max s | proc wall/img s | s/step | load s | peak RSS GB | img/h | repeat same-job | cross-job | cutout (cutout prompts) |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['config']} | {r['setting']} | {r['n']} | {fmt(r['cold_first_image_s'])} | {fmt(r['warm_median_s'])} | {fmt(r['warm_max_s'])} | "
                  f"{fmt(r['per_image_process_wall_s'])} | {fmt(r['s_per_step'], 2)} | {fmt(r['load_s'])} | {fmt(r['peak_rss_gb'], 2)} | {fmt(r['imgs_per_hour'], 0)} | "
                  f"{r['in_job_repeat']} | {r['cross_job']} | {fmt(r['cutout_mean'], 2)} |")
    jl = ["", "| job | CPU | ISA | setup s | model download bytes | download+verify s | models on disk bytes | run s |", "|---|---|---|---|---|---|---|---|"]
    for k, j in sorted(jobs.items()):
        s = j.get("system", {})
        mf = j.get("models_fetch") or {}
        jl.append(f"| {k} | {s.get('lscpu', {}).get('Model name')} ({s.get('lscpu', {}).get('CPU(s)')} vCPU, {s.get('lscpu', {}).get('Thread(s) per core')} thr/core) | "
                  f"{' '.join(s.get('isa', []))} | {(j.get('setup') or {}).get('setup_s')} | {mf.get('downloaded_bytes')} | {mf.get('wall_s')} | {j.get('models_bytes_on_disk')} | {j.get('run_s')} |")
    (out / "summary.md").write_text("\n".join(md + jl) + "\n")
    # ---- contact sheets
    def cap(r):
        return [f"{r['config']} s{r['steps']}{' tae' if r.get('taesd') else ''} seed {r['seed']}", f"{r['prompt_id'][:18]}", f"{fmt(infer_s(r))} s  cut {r['cutout'].get('score')}"]
    for cfg in ORDER:
        rs_cfg = [r for r in ok if r["config"] == cfg and r["role"] == "main" and not r.get("repeat")]
        if not rs_cfg:
            continue
        srows = []
        for c2, st in settings:
            if c2 != cfg:
                continue
            cells = [(Path(r["_dir"]) / "images" / r["file"], cap(r)) for r in rs_cfg if r["setting"] == st]
            srows.append((st.replace(f"{cfg}_", f"{cfg}\n"), cells))
        sheet(srows, f"Config {cfg}: {rs_cfg[0].get('model', '')[:110]}", out / f"sheet_{cfg}.jpg", tw=150 if len(srows[0][1]) > 12 else 180)
        cells = [(cutimgs[r["file"]], cap(r)) for r in rs_cfg if r["file"] in cutimgs]
        if cells:
            chunk = [cells[i:i + 12] for i in range(0, len(cells), 12)]
            sheet([(f"{cfg} cutouts\n(GrabCut)", c) for c in chunk], f"Config {cfg}: automated GrabCut cutouts on checkerboard (score 1-5 heuristic)", out / f"cutouts_{cfg}.jpg", tw=140)
    comb = []
    for cfg, st in settings:
        cells = [(Path(r["_dir"]) / "images" / r["file"], cap(r)) for r in ok
                 if r["config"] == cfg and r["setting"] == st and r["role"] == "main" and not r.get("repeat") and r["seed"] == 1001]
        comb.append((st.replace(f"{cfg}_", f"{cfg}\n"), cells))
    if comb:
        sheet(comb, "All configs, seed 1001 (label: config, steps, seed, prompt, generation seconds, cutout heuristic)", out / "sheet_combined.jpg", tw=150)
    print((out / "summary.md").read_text())


if __name__ == "__main__":
    main()
