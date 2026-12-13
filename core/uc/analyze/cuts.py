"""Shot-boundary detection (stdlib only).

Ported from Universal Creator v0.6.2 `tools/cut_events.py` (`detect_candidates`: adaptive local YDIF spike
+ scdet peak, suppression radius) - same rules, renamed fields. Added here: a colour-histogram
confirmation (chi-square distance between the two frames' 4x4x4 RGB histograms) and fade-to/from-black
runs. Candidates are measurements; a confirmed boundary is reported as `measured` with the method.
Known misses (from the v0.6.2 notes): same-setup or dark-on-dark cuts, and dissolves (reported unknown)."""
from statistics import median


def detect_candidates(ydif, scd, fps=30.0, window_seconds=0.65, min_gap_seconds=0.18):
    n = len(ydif)
    if n < 3:
        return []
    fps = max(1.0, float(fps))
    rad = max(4, min(65, round(window_seconds * fps)))
    gap = max(2, round(min_gap_seconds * fps))
    events = []
    for i in range(1, n):
        lo = max(0, i - rad); hi = min(n, i + rad + 1)
        surround = ydif[lo:max(lo, i - 2)] + ydif[min(hi, i + 3):hi]
        if len(surround) < 4:
            surround = ydif[lo:i] + ydif[i + 1:hi]
        if not surround:
            continue
        base = median(surround)
        mad = median([abs(x - base) for x in surround])
        thr = max(3.0, base * 2.35, base + 5 * max(mad, .45))
        yd_spike = ydif[i] > thr
        scd_peak = scd[i] >= 8.0 and scd[i] >= max(scd[max(0, i - 2):min(n, i + 3)])
        if not (yd_spike or scd_peak):
            continue
        score = (10 + scd[i] if scd_peak else 0) + (ydif[i] / max(base, .75) if yd_spike else 0)
        events.append({"frame": i, "ydif": round(ydif[i], 2), "ydif_threshold": round(thr, 2), "scd": round(scd[i], 2),
                       "reason": "+".join(r for r, on in (("scdet", scd_peak), ("local_ydif", yd_spike)) if on),
                       "score": round(score, 2)})
    keep = []
    for e in sorted(events, key=lambda e: e["score"], reverse=True):
        if all(abs(e["frame"] - k["frame"]) > gap for k in keep):
            keep.append(e)
    return sorted(keep, key=lambda e: e["frame"])


def chi2(h1, h2):
    s = 0.0
    for a, b in zip(h1, h2):
        if a + b:
            s += (a - b) ** 2 / (a + b)
    return s / 2.0


def confirm(cands, hists, scd, hist_thr=0.25, scd_strong=20.0, ydif_ratio=3.0, breaks=None):
    """A candidate is confirmed as a hard cut when (a) both detectors agree (scdet peak AND local YDIF spike),
    (b) the colour distribution changes (RGB 4x4x4 histogram chi2 >= hist_thr), (c) scdet is strong, or
    (d) the YDIF spike is >= ydif_ratio x its adaptive threshold (catches dark-on-dark cuts scdet scores low), or
    (e) `breaks[i]` (OpenCV path): the camera registration between frame i-1 and i breaks (same-setup cuts).
    A YDIF-only spike below that (flashes, fast object motion) stays a candidate, not a cut."""
    out = []
    for c in cands:
        i = c["frame"]
        d = chi2(hists[i - 1], hists[i]) if 0 < i < len(hists) else 0.0
        c = dict(c, hist_chi2=round(d, 3))
        why = [r for r, on in (("both_detectors", "scdet" in c["reason"] and "local_ydif" in c["reason"]),
                               ("histogram", d >= hist_thr), ("scdet_strong", scd[i] >= scd_strong),
                               ("ydif_ratio", c["ydif"] >= ydif_ratio * c["ydif_threshold"]),
                               ("registration_break", bool(breaks and breaks.get(i)))) if on]
        c["confirmed"] = bool(why); c["confirmed_by"] = why
        out.append(c)
    return out


def fades(yavg, fps, black=18.0, min_len=3):
    """Runs of near-black frames (mean luma below `black` on 0-255) and whether luma ramps into/out of them."""
    runs, i, n = [], 0, len(yavg)
    while i < n:
        if yavg[i] < black:
            j = i
            while j + 1 < n and yavg[j + 1] < black:
                j += 1
            if j - i + 1 >= min_len:
                pre = yavg[max(0, i - 8):i]; post = yavg[j + 1:j + 9]
                runs.append({"frames": [i, j], "t_s": [round(i / fps, 3), round((j + 1) / fps, 3)],
                             "ramp_in": bool(pre) and all(pre[k] >= pre[k + 1] - 0.5 for k in range(len(pre) - 1)) and pre[0] - pre[-1] > 10,
                             "ramp_out": bool(post) and all(post[k] <= post[k + 1] + 0.5 for k in range(len(post) - 1)) and post[-1] - post[0] > 10})
            i = j + 1
        else:
            i += 1
    return runs
