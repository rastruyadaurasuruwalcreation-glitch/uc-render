"""Original synthetic LONG-reference fixture for segment analysis (no reference material), ffmpeg only.
Ground truth (30 fps, 640x360, 360 frames = 12.0 s; segments of 4 s -> boundaries at frames 120 and 240):
  S1 frames   0-99   camera pans right over a still testsrc2 panorama: content moves left 3 px/frame at 640 px
                     = +0.46875 % of width per frame
  cut at 100
  S2 frames 100-239  camera pans left over a still mandelbrot panorama: content moves right 2 px/frame
                     = -0.3125 % of width per frame; SPANS the boundary at frame 120
  cut at 240          EXACTLY on the 8 s boundary: the cut nearest a boundary (the overlap frame makes the pair measurable)
  S3 frames 240-359  static camera, flat card 0x203040 with a white square moving +6 px/frame (object motion)
Usage: python make_long_clip.py <out.mp4>"""
import subprocess, sys, tempfile
from pathlib import Path

GROUND_TRUTH = {"frames": 360, "fps": 30, "cuts": [100, 240], "segment_s": 4.0, "boundaries": [120, 240],
                "pan": {"S01": 0.46875, "S02": -0.3125}, "spanning_shot": "S02", "object_motion_shot": "S03"}


def make(out):
    out = Path(out)
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
        run("-f", "lavfi", "-i", "testsrc2=s=2560x720:r=1:d=1", "-frames:v", "1", str(d / "p1.png"))
        run("-f", "lavfi", "-i", "mandelbrot=s=2560x720:r=1", "-frames:v", "1", str(d / "p2.png"))
        run("-loop", "1", "-framerate", "30", "-i", str(d / "p1.png"), "-vf",
            "crop=1280:720:x='6*n':y=0,scale=640:360:flags=bicubic,format=yuv420p", "-frames:v", "100", "-c:v", "libx264",
            "-crf", "16", "-preset", "veryfast", "-g", "30", str(d / "a.mp4"))
        run("-loop", "1", "-framerate", "30", "-i", str(d / "p2.png"), "-vf",
            "crop=1280:720:x='1200-4*n':y=0,scale=640:360:flags=bicubic,format=yuv420p", "-frames:v", "140", "-c:v", "libx264",
            "-crf", "16", "-preset", "veryfast", "-g", "30", str(d / "b.mp4"))
        run("-f", "lavfi", "-i", "color=c=0x203040:s=640x360:r=30:d=4", "-f", "lavfi", "-i", "color=c=white:s=40x40:r=30:d=4",
            "-filter_complex", "[0][1]overlay=x='40+6*n':y=160,format=yuv420p", "-frames:v", "120", "-c:v", "libx264", "-crf", "16",
            "-preset", "veryfast", "-g", "30", str(d / "c.mp4"))
        (d / "l.txt").write_text("".join(f"file '{d / n}'\n" for n in ("a.mp4", "b.mp4", "c.mp4")))
        run("-f", "concat", "-safe", "0", "-i", str(d / "l.txt"), "-c", "copy", "-an", str(out))
    return out


if __name__ == "__main__":
    make(sys.argv[1])
