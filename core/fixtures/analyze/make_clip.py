"""Original synthetic analyzer fixture (no reference material), generated at test time with ffmpeg only.
Ground truth:
  640x360, 30 fps (the analyzer measures it at 320 px, i.e. through a real downscale)
  frames 0-59   (2.0 s) S1: camera pans right across a still testsrc2 frame: a 1280-wide crop window moves +6 px/frame
                on a 2560-wide still, scaled to 640 -> content moves left 3 px/frame = 0.469 % of width/frame
                (59 pairs inside the shot -> 27.7 % of width)
  frame  60     hard cut
  frames 60-104 (1.5 s) S2: static camera, flat colour card 0x203040 with a 40x40 white square moving +8 px/frame
                (object motion, no camera motion)
  audio         440 Hz sine at -12 dBFS for 0-2.0 s, then digital silence to 3.5 s
Usage: python make_clip.py <out.mp4>"""
import subprocess, sys, tempfile
from pathlib import Path

GROUND_TRUTH = {"frames": 105, "fps": 30, "cuts": [60], "pan_pct_w_per_frame": 0.46875, "pan_shot": "S01",
                "static_shot": "S02", "tone_hz": 440.0, "silence_start_s": 2.0, "size": [640, 360]}


def make(out):
    out = Path(out)
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
        run("-f", "lavfi", "-i", "testsrc2=s=2560x720:r=1:d=1", "-frames:v", "1", str(d / "still.png"))
        run("-loop", "1", "-framerate", "30", "-i", str(d / "still.png"), "-vf",
            "crop=1280:720:x='6*n':y=0,scale=640:360:flags=bicubic,format=yuv420p", "-frames:v", "60", "-c:v", "libx264", "-crf", "16",
            "-preset", "veryfast", str(d / "a.mp4"))
        run("-f", "lavfi", "-i", "color=c=0x203040:s=640x360:r=30:d=1.5", "-f", "lavfi", "-i", "color=c=white:s=40x40:r=30:d=1.5",
            "-filter_complex", "[0][1]overlay=x='80+8*n':y=160,format=yuv420p", "-frames:v", "45", "-c:v", "libx264", "-crf", "16",
            "-preset", "veryfast", str(d / "b.mp4"))
        (d / "l.txt").write_text(f"file '{d / 'a.mp4'}'\nfile '{d / 'b.mp4'}'\n")
        run("-f", "concat", "-safe", "0", "-i", str(d / "l.txt"), "-c", "copy", str(d / "v.mp4"))
        run("-i", str(d / "v.mp4"), "-f", "lavfi", "-i", "sine=f=440:r=48000:d=2.0,volume=0.25", "-f", "lavfi",
            "-i", "anullsrc=r=48000:cl=mono", "-filter_complex", "[2]atrim=duration=1.5[s];[1][s]concat=n=2:v=0:a=1[a]",
            "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "96k", "-ac", "1", "-t", "3.5", str(out))
    return out


if __name__ == "__main__":
    make(sys.argv[1])
