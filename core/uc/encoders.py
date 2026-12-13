"""Encoder and finishing settings. Every value here changes output bytes, so each stage's settings
(plus the normalised ffmpeg version) are part of that stage's dependency key."""
from .util import ffmpeg_version

CHUNK_IMPL = "uc.chunk-encode/2"
FINISH_IMPL = "uc.finish-visual/2"     # 2: output verified (frames/dims/fps) before publish
MASTER_IMPL = "uc.master/2"            # 2: no -shortest; explicit audio policy; probe-verified before publish


def chunk_encoder():
    return {"impl": CHUNK_IMPL, "codec": "ffv1", "level": 3, "g": 1, "pix_fmt": "yuv444p",
            "scaler": "lanczos", "bitexact": True, "ffmpeg": ffmpeg_version()}


def visual_encoder():
    return {"impl": FINISH_IMPL, "codec": "ffv1", "level": 3, "g": 1, "pix_fmt": "yuv444p",
            "bitexact": True, "ffmpeg": ffmpeg_version()}


def master_encoder(delivery):
    return {"impl": MASTER_IMPL, "vcodec": "libx264", "crf": delivery.get("crf", 18),
            "preset": delivery.get("preset", "medium"), "pix_fmt": "yuv420p", "x264_threads": 1,
            "acodec": "aac", "abitrate": "192k", "scodec": "mov_text", "bitexact": True,
            "ffmpeg": ffmpeg_version()}
