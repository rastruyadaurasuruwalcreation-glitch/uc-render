"""Validate decoded media against the planned technical spec (not declared settings).
Merged from the ChatGPT A.1 candidate (uc/media.py: exactly one video stream, decoded frame count,
stream presence both ways, audio decode with -xerror) and Hark's probe (exact rational fps,
explicit audio target/tolerance, structured problem list).
verify() raises ValueError listing every mismatch; callers publish only when it returns."""
import json
from fractions import Fraction
from .util import run


def probe(path):
    return json.loads(run(["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-show_format",
                           "-of", "json", str(path)]).stdout)


def expected(manifest, tier, frames, audio=False, captions=False, audio_tolerance=None):
    fps = Fraction(manifest.output["fps"]).limit_denominator(1001) / tier["frame_step"]
    return {"width": int(manifest.output["width"] * tier["scale"]),
            "height": int(manifest.output["height"] * tier["scale"]),
            "fps": str(fps), "frames": int(frames), "audio": bool(audio), "captions": bool(captions),
            "audio_tolerance": audio_tolerance}


def _dur(stream, fmt):
    d = stream.get("duration")
    if d in (None, "N/A"):
        d = fmt.get("duration")
    return float(d) if d not in (None, "N/A") else None


def verify(path, spec):
    p = probe(path); streams = p.get("streams", []); fmt = p.get("format", {})
    problems = []
    v = [s for s in streams if s.get("codec_type") == "video"]
    if len(v) != 1:
        raise ValueError(f"output validation failed: expected exactly one video stream, found {len(v)}")
    v = v[0]
    fps = Fraction(spec["fps"])
    for k in ("width", "height"):
        if v.get(k) != spec[k]:
            problems.append(f"{k}: {v.get(k)} != {spec[k]}")
    n = int(v.get("nb_read_frames", -1)) if str(v.get("nb_read_frames", "-1")).lstrip("-").isdigit() else -1
    if n != spec["frames"]:
        problems.append(f"frame count {n} != {spec['frames']}")
    afr = v.get("avg_frame_rate", "0/1")
    got = Fraction(afr) if afr not in ("0/0",) else Fraction(0)
    if got != fps:
        problems.append(f"fps {got} != {fps}")
    for kind, key in (("audio", "audio"), ("subtitle", "captions")):
        present = any(s.get("codec_type") == kind for s in streams)
        if present != bool(spec.get(key)):
            problems.append(f"{'missing required' if spec.get(key) else 'unexpected'} {kind} stream")
    duration = spec["frames"] / float(fps)
    vd = _dur(v, fmt)
    if vd is None or abs(vd - duration) > max(0.005, 1 / float(fps)):
        problems.append(f"video duration {vd} != {duration:.4f}")
    ad = None
    if spec.get("audio") and any(s.get("codec_type") == "audio" for s in streams):
        a = next(s for s in streams if s.get("codec_type") == "audio")
        ad = _dur(a, fmt)
        tol = max(0.06, 1 / float(fps), spec.get("audio_tolerance") or 0)
        if ad is None or abs(ad - duration) > tol:
            problems.append(f"audio duration {ad} != {duration:.4f} (±{tol})")
        try:
            run(["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"])
        except RuntimeError as e:
            problems.append(f"audio does not decode cleanly: {str(e)[:200]}")
    if problems:
        raise ValueError("output validation failed: " + "; ".join(problems))
    return {**spec, "duration": vd, "audio_duration": ad, "codec": v.get("codec_name"),
            "streams": [s.get("codec_type") for s in streams]}
