"""Portable mouth track reconstruction. Python 3.9+, standard library only.
Frames are zero based. Windows are half open. One call per dialogue line.
"""
import argparse
import json
from fractions import Fraction
from pathlib import Path

SHAPES = frozenset("ABCDEFGHX")
VERSION = "uc.mouth/3R.1"


def require(test, why):
    if not test:
        raise ValueError(why)


def number(x):
    require(type(x) in (float, int), "expected JSON number in seconds")
    return Fraction(str(x))


def shape(x):
    require(isinstance(x, str) and x in SHAPES, "unknown mouth code")
    return x


def run_bounds(seq):
    i = 0
    while i < len(seq):
        end = i + 1
        while end < len(seq) and seq[end] == seq[i]:
            end += 1
        yield i, end
        i = end


def sample(doc, rate, count):
    cues = doc["mouthCues"]
    require(isinstance(cues, list) and cues, "empty cues")
    end = Fraction(0)
    parsed = []
    for c in cues:
        a, b = number(c["start"]), number(c["end"])
        require(a == end and b > a, "cues must be positive, contiguous and start at 0")
        parsed.append((b, shape(c["value"])))
        end = b
    if "duration" in doc.get("metadata", {}):
        require(number(doc["metadata"]["duration"]) == end, "cue/metadata duration mismatch")
    if count is None:
        count = -(-end * rate // 1)
    require(type(count) is int and count > 0 and abs(count / rate - end) <= 1 / rate + Fraction(1, 100),
            "frame count inconsistent with line duration")
    raw = []
    idx = 0
    for frame in range(count):
        time = Fraction(2 * frame + 1, 2) / rate
        while idx < len(parsed) and time >= parsed[idx][0]:
            idx += 1
        raw.append(parsed[idx][1] if idx < len(parsed) else "X")
    return raw


def compile_line(doc, fps=24, direction=None, frame_count=None):
    """Return a JSON-ready track. No filesystem, audio, mutable state or renderer required."""
    rate = Fraction(str(fps))
    require(rate > 0, "fps must be positive")
    d = {} if direction is None else direction
    allowed = {"mouth_offset_frames", "emotion", "stress_frames", "peak_frames", "overrides"}
    require(isinstance(d, dict) and set(d) <= allowed, "unknown/legacy mouth field")
    offset = d.get("mouth_offset_frames", 0)
    emotion = d.get("emotion", "neutral")
    require(type(offset) is int and isinstance(emotion, str) and emotion.strip(), "bad offset or emotion")
    raw = sample(doc, rate, frame_count)
    n = len(raw)
    require(abs(offset) < n, "offset would move whole line out of range")
    source = [raw[i - offset] if 0 <= i - offset < n else "X" for i in range(n)]
    result = source.copy()
    reasons = [["mouth_offset_frames"] if a != b else [] for a, b in zip(raw, source)]

    def indexes(key):
        values = d.get(key, [])
        require(isinstance(values, list) and all(type(i) is int and 0 <= i < n for i in values),
                "bad frame index in " + key)
        return set(values)

    def edit(i, value, rule):
        if value != result[i]:
            result[i] = value
            reasons[i].append(rule)

    stress, peaks = indexes("stress_frames"), indexes("peak_frames")
    def joins_neighbor(a, b, value):
        return (a > 0 and result[a - 1] == value) or (b < n and source[b] == value)

    for a, b in run_bounds(source):
        if source[a] == "C" and not joins_neighbor(a, b, "D") and any(i in stress for i in range(a, b)):
            for i in range(a, b):
                edit(i, "D", "stress_C_to_D")
        elif source[a] == "B" and b - a >= 2:
            peak = next((i for i in range(a, b) if i in peaks), None)
            if peak is not None:
                start = max(a, min(peak - 1, b - 4))
                stop = min(b, start + 4)
                if joins_neighbor(start, stop, "C"):
                    continue
                for i in range(start, stop):
                    edit(i, "C", "peak_B_to_C")

    overrides = d.get("overrides", [])
    require(isinstance(overrides, list), "overrides must be an array")
    seen = set()
    for o in overrides:
        require(isinstance(o, dict) and set(o) == {"start", "end", "value", "reason"}, "bad override")
        a, b, why = o["start"], o["end"], o["reason"]
        require(type(a) is int and type(b) is int and 0 <= a < b <= n, "bad override range")
        require(isinstance(why, str) and why.strip(), "override needs a reason")
        value = shape(o["value"])
        for i in range(a, b):
            require(i not in seen, "overlapping overrides")
            seen.add(i)
            edit(i, value, "manual: " + why)

    require(all(r or a == b for a, b, r in zip(raw, result, reasons)), "unexplained frame change")
    changes = [{"frame": i, "raw": raw[i], "shifted": source[i], "final": result[i], "rules": r}
               for i, r in enumerate(reasons) if r]
    return {"version": VERSION, "fps": str(rate), "frames": n, "emotion": emotion,
            "raw": raw, "mouth": result, "edits": changes,
            "agreement_frames": sum(a == b for a, b in zip(raw, result)),
            "raw_changes": sum(a != b for a, b in zip(raw, raw[1:])),
            "final_changes": sum(a != b for a, b in zip(result, result[1:]))}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cues", type=Path)
    cli.add_argument("--direction", type=Path)
    cli.add_argument("--fps", default="24")
    cli.add_argument("--frames", type=int)
    p = cli.parse_args()
    data = json.loads(p.cues.read_text(encoding="utf8"))
    opts = json.loads(p.direction.read_text(encoding="utf8")) if p.direction else {}
    print(json.dumps(compile_line(data, p.fps, opts, p.frames), sort_keys=True, indent=2))
