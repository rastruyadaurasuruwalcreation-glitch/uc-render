"""Universal deep reference measurement (niche-neutral). It measures every frame and the whole soundtrack of one reference.
These are MEASUREMENTS only. Semantics (what an object is, why a shot works) come from a separate observation pass.
  python3 ref_deep.py <video> <shots_analysis.json> <out_dir>
Writes:
  frames.csv  per frame: luma p5/p50/p95, contrast, saturation, warmth, 5-bin hue mix, sharp-tile fraction (DOF proxy),
              centre-vs-edge sharpness ratio, motion magnitude, zoom (radial flow), rotation (curl), global pan
  shots.json  per-shot aggregates, a 5-colour palette and lighting-key class
  audio.json  100 ms RMS/centroid/speech-band ratio, onset events (SFX candidates), speech-activity runs, per-shot loudness
  palette_strip.png, timeline.png"""
import json, os, subprocess, sys, math
import numpy as np, cv2
from pathlib import Path
FF = os.environ.get("UC_FFMPEG", "ffmpeg")   # pinned ffmpeg on PATH unless overridden
src, ana, out = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text()), Path(sys.argv[3]); out.mkdir(parents=True, exist_ok=True)
W, H = 320, 180
cap = cv2.VideoCapture(str(src)); fps = cap.get(cv2.CAP_PROP_FPS)
rows, prev, smallprev = [], None, None
yy, xx = np.mgrid[0:H, 0:W]; cx, cy = (W - 1) / 2, (H - 1) / 2; rx, ry = xx - cx, yy - cy; rr = np.sqrt(rx ** 2 + ry ** 2) + 1e-6
TILE = 20; i = 0; labs = []
while True:
    ok, im = cap.read()
    if not ok: break
    s = cv2.resize(im, (W, H), interpolation=cv2.INTER_AREA); hsv = cv2.cvtColor(s, cv2.COLOR_BGR2HSV); g = cv2.cvtColor(s, cv2.COLOR_BGR2GRAY)
    y = g.astype(np.float32) / 255; p5, p50, p95 = np.percentile(y, [5, 50, 95])
    sat = hsv[..., 1].mean() / 255; b, gg, r = [s[..., k].astype(np.float32).mean() for k in range(3)]; warm = (r - b) / 255
    hue = hsv[..., 0][hsv[..., 1] > 50]; hb = np.histogram(hue, bins=[0, 15, 35, 85, 135, 181])[0]; hb = hb / max(1, hb.sum())   # red/orange, yellow, green, cyan-blue, purple-magenta-red
    lap = np.abs(cv2.Laplacian(g, cv2.CV_32F)); tiles = lap[: H // TILE * TILE, : W // TILE * TILE].reshape(H // TILE, TILE, W // TILE, TILE).var(axis=(1, 3))
    thr = max(50.0, np.percentile(tiles, 90) * 0.25); sharp_frac = float((tiles > thr).mean())
    c = tiles[2:-2, 4:-4].mean(); e = np.concatenate([tiles[:2].ravel(), tiles[-2:].ravel(), tiles[:, :4].ravel(), tiles[:, -4:].ravel()]).mean(); cer = float(c / (e + 1e-6))
    mag = zoom = rot = panx = pany = 0.0
    if prev is not None:
        fl = cv2.calcOpticalFlowFarneback(prev, g, None, 0.5, 3, 15, 3, 5, 1.2, 0); u, v = fl[..., 0], fl[..., 1]
        mag = float(np.sqrt(u ** 2 + v ** 2).mean()); panx, pany = float(u.mean()), float(v.mean())
        zoom = float(((u - panx) * rx + (v - pany) * ry).sum() / (rr ** 2).sum()); rot = float(((v - pany) * rx - (u - panx) * ry).sum() / (rr ** 2).sum())
    prev = g
    if i % 3 == 0: labs.append((i, cv2.cvtColor(cv2.resize(s, (80, 45)), cv2.COLOR_BGR2LAB).reshape(-1, 3)))
    rows.append([i, i / fps, p5, p50, p95, p95 - p5, sat, warm, *hb, sharp_frac, cer, mag, zoom, rot, panx / W * 100, pany / H * 100]); i += 1
cols = "i,t,l_p5,l_p50,l_p95,contrast,sat,warmth,hue_red,hue_yel,hue_grn,hue_blu,hue_mag,sharp_tile_frac,centre_edge_sharp,motion_px,zoom_per_frame,rot_rad_per_frame,pan_pct_w,tilt_pct_h".split(",")
A = np.array(rows); np.savetxt(out / "frames.csv", A, delimiter=",", header=",".join(cols), comments="", fmt="%.5f")
# per-shot aggregates + palette (k-means in Lab)
shots = []; strip = []
for sh in ana["shots"]:
    a, b = sh["frame_start"], sh["frame_end"]; S = A[a:b + 1]; m = lambda k: float(np.mean(S[:, cols.index(k)]))
    px = np.concatenate([l for f, l in labs if a <= f <= b]).astype(np.float32)
    _, lab, cen = cv2.kmeans(px, 5, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5), 2, cv2.KMEANS_PP_CENTERS, )
    share = np.bincount(lab.ravel(), minlength=5) / len(lab); order = np.argsort(-share)
    rgb = [cv2.cvtColor(np.uint8([[c]]), cv2.COLOR_LAB2RGB)[0, 0].tolist() for c in cen[order]]
    zoom_tot = float(np.prod(1 + S[1:, cols.index("zoom_per_frame")]) - 1)
    key = "high-key" if m("l_p50") > 0.6 else "low-key" if m("l_p50") < 0.3 else "mid-key"
    shots.append({"id": sh["id"], "t0": sh["t_start_s"], "t1": sh["t_end_s"], "dur_s": round(sh["t_end_s"] - sh["t_start_s"], 3),
      "luma_p5_p50_p95": [round(m("l_p5"), 3), round(m("l_p50"), 3), round(m("l_p95"), 3)], "key": key, "contrast": round(m("contrast"), 3), "saturation": round(m("sat"), 3), "warmth": round(m("warmth"), 3),
      "hue_mix_red_yel_grn_blu_mag": [round(m(k), 2) for k in ("hue_red", "hue_yel", "hue_grn", "hue_blu", "hue_mag")],
      "sharp_tile_frac": round(m("sharp_tile_frac"), 3), "centre_edge_sharp": round(m("centre_edge_sharp"), 2),
      "object_motion_px_per_frame_mean": round(m("motion_px"), 3), "zoom_total_pct": round(zoom_tot * 100, 2), "rot_total_deg": round(float(np.degrees(S[1:, cols.index("rot_rad_per_frame")].sum())), 2),
      "pan_total_pct_w": round(float(S[1:, cols.index("pan_pct_w")].sum()), 2), "tilt_total_pct_h": round(float(S[1:, cols.index("tilt_pct_h")].sum()), 2),
      "palette_rgb_by_share": [[*c, round(float(share[o]), 3)] for c, o in zip(rgb, order)]})
    strip.append(np.concatenate([np.full((40, max(1, int(share[o] * 400)), 3), cv2.cvtColor(np.uint8([[cen[o]]]), cv2.COLOR_LAB2BGR)[0, 0], np.uint8) for o in order], 1)[:, :400])
img = np.vstack([cv2.copyMakeBorder(cv2.resize(s_, (400, 40)), 0, 2, 0, 0, cv2.BORDER_CONSTANT) for s_ in strip])
for k, sh in enumerate(shots): cv2.putText(img, sh["id"], (4, k * 42 + 26), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)
cv2.imwrite(str(out / "palette_strip.png"), img)
(out / "shots.json").write_text(json.dumps(shots, indent=1))
# audio
asrc = sys.argv[4] if len(sys.argv) > 4 else str(src)
raw = subprocess.run([FF, "-v", "error", "-i", asrc, "-map", "0:a:0", "-ac", "1", "-ar", "22050", "-f", "f32le", "-"], capture_output=True, check=True).stdout
x = np.frombuffer(raw, np.float32); SR = 22050; hop = 2205; nfft = 4096
fr = [x[k:k + nfft] * np.hanning(nfft) for k in range(0, len(x) - nfft, hop)]; F = np.abs(np.fft.rfft(np.array(fr), axis=1)); f = np.fft.rfftfreq(nfft, 1 / SR)
rms = np.sqrt((np.array(fr) ** 2).mean(1)); db_ = 20 * np.log10(rms + 1e-9); cent = (F * f).sum(1) / (F.sum(1) + 1e-9)
speech = F[:, (f > 300) & (f < 3400)].sum(1) / (F.sum(1) + 1e-9); low = F[:, f < 250].sum(1) / (F.sum(1) + 1e-9)
flux = np.r_[0, np.maximum(0, np.diff(np.log1p(F), axis=0)).sum(1)]; thr = np.median(flux) + 3 * np.median(np.abs(flux - np.median(flux)))
on = [round(k * hop / SR, 2) for k in range(1, len(flux) - 1) if flux[k] > thr and flux[k] >= flux[k - 1] and flux[k] >= flux[k + 1]]
env = np.convolve(F[:, (f > 300) & (f < 3400)].sum(1), np.ones(3) / 3, "same"); act = (db_ > np.percentile(db_, 30)) & (speech > np.median(speech) * 0.9)
runs = []; st = None
for k, a_ in enumerate(act):
    if a_ and st is None: st = k
    if (not a_ or k == len(act) - 1) and st is not None:
        if k - st >= 3: runs.append([round(st * hop / SR, 2), round(k * hop / SR, 2)])
        st = None
gaps = [round(b[0] - a[1], 2) for a, b in zip(runs, runs[1:])]
cutt = [c / fps for c in ana["cuts"]]; near = lambda t: min(abs(t - c) for c in cutt)
shot_audio = [{"id": s["id"], "rms_db": round(float(db_[int(s["t0"] * SR / hop):max(int(s["t0"] * SR / hop) + 1, int(s["t1"] * SR / hop))].mean()), 1)} for s in shots]
for sa, s in zip(shot_audio, shots): s["audio_rms_db"] = sa["rms_db"]
(out / "shots.json").write_text(json.dumps(shots, indent=1))
au = {"hop_s": hop / SR, "rms_db": [round(float(v), 1) for v in db_], "centroid_hz": [round(float(v)) for v in cent], "speech_band_ratio": [round(float(v), 3) for v in speech], "low_band_ratio": [round(float(v), 3) for v in low],
      "onsets_s": on, "onsets_within_0.1s_of_cut": sum(near(t) < 0.1 for t in on), "speech_activity_runs_s": runs, "pause_lengths_s": gaps,
      "cuts_s": [round(c, 3) for c in cutt], "cuts_inside_pauses": sum(any(a[1] <= c <= b[0] for a, b in zip(runs, runs[1:])) for c in cutt)}
(out / "audio.json").write_text(json.dumps(au))
# timeline figure
T = 1000; fig = np.full((420, T, 3), 18, np.uint8); dur = A[-1, 1]
def plot(series, tt, y0, hgt, col, lo, hi):
    pts = [(int(t / dur * (T - 1)), int(y0 + hgt - (min(max(v, lo), hi) - lo) / (hi - lo) * hgt)) for t, v in zip(tt, series)]
    for p, q in zip(pts, pts[1:]): cv2.line(fig, p, q, col, 1)
plot(A[:, 2 + 1], A[:, 1], 10, 70, (200, 200, 200), 0, 1); plot(A[:, cols.index("sat")], A[:, 1], 90, 70, (0, 200, 255), 0, 1)
plot(np.convolve(A[:, cols.index("motion_px")], np.ones(5) / 5, "same"), A[:, 1], 170, 70, (0, 255, 0), 0, 3)
plot(A[:, cols.index("sharp_tile_frac")], A[:, 1], 250, 70, (255, 150, 0), 0, 1)
plot(db_, np.arange(len(db_)) * hop / SR, 330, 70, (255, 80, 255), -60, 0)
for c in cutt: cv2.line(fig, (int(c / dur * (T - 1)), 0), (int(c / dur * (T - 1)), 419), (90, 90, 255), 1)
for k, n in enumerate(["luma p50", "saturation", "object motion", "sharp area (DOF)", "audio dB"]): cv2.putText(fig, n, (4, 22 + k * 80), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)
cv2.imwrite(str(out / "timeline.png"), fig)
print(json.dumps({"frames": len(A), "shots": len(shots), "onsets": len(on), "speech_runs": len(runs)}))
