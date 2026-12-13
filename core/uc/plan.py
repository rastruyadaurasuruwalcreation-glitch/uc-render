"""Task planning: engine eligibility, chunking, and per-stage dependency keys.
Each stage's key is built only from that stage's own inputs, so an unrelated edit
(captions, audio, another shot) never invalidates a render chunk.
Keys contain content hashes and versions only - never machine paths or host names - so a plan
made on another machine with the same pinned environment yields the same task ids."""
import json, math
from fractions import Fraction
from pathlib import Path
from .util import hash_obj, sha256_file
from . import adapters as A
from .capabilities import Registry
from .encoders import chunk_encoder, visual_encoder, master_encoder, FINISH_IMPL, MASTER_IMPL
from .manifest import ManifestError
from . import media

def registry(cfg):
    # cached on the config object itself: an id()-keyed cache handed a dead config's registry to a new config (R08)
    if getattr(cfg, "_uc_registry", None) is None:
        cfg._uc_registry = Registry(cfg)
    return cfg._uc_registry


def select_engine(manifest, shot, tier, cfg):
    """Mandatory-capability filter over DEMONSTRATED capabilities (within their recorded limits). Explicit engine must be
    eligible; 'auto' takes the eligible profile with the lowest measured s/frame, unmeasured ones after it, ties and
    unmeasured in manifest order (the project's recipe preference)."""
    requires = shot.get("requires", [])
    names = list(manifest.engines) if shot.get("engine") == "auto" else [shot["engine"]]
    reg = registry(cfg)
    rejected, ok_list = {}, []
    for n in names:
        prof = manifest.engines[n]
        ad = A.get(prof["adapter"], cfg)
        if ad.temporal:
            rejected[n] = [f"adapter {ad.name} is temporal (frame depends on earlier frames); refused: "
                           "overlap/state baking is not implemented"]
            continue
        caps, errors = reg.effective(ad, prof, manifest, shot)
        ok, why = ad.eligible(prof, requires, tier, manifest.output, demonstrated=caps, errors=errors)
        if ok:
            ok_list.append((n, prof, ad))
        else:
            rejected[n] = why + reg.limit_report(ad, prof, manifest, shot, set(requires) - set(caps))
    if ok_list:
        costs = [reg.cost(ad, prof, manifest, shot) for _, prof, ad in ok_list]
        i = min(range(len(ok_list)), key=lambda k: (costs[k] is None, costs[k] or 0, k))
        return ok_list[i]
    raise ManifestError(f"shot {shot['id']}: no eligible engine. Rejections: {json.dumps(rejected)}")


def chunk_frames(manifest, shot, frames, data_root):
    c = manifest.chunking
    if c.get("mode", "fixed") == "fixed":
        size = int(c.get("frames", 60))
    else:  # auto: from measured calibration (uc calibrate)
        cal_p = Path(data_root) / manifest.project_id / "calibration.json"
        if not cal_p.exists():
            raise ManifestError("chunking.mode=auto needs a calibration (run: uc calibrate)")
        cal = json.loads(cal_p.read_text())
        spf = cal["shots"].get(shot["id"], {}).get("max_s_per_frame") or cal["default_s_per_frame"]
        size = int(c.get("target_chunk_seconds", 600) / max(spf, 1e-3))
        size = max(int(c.get("min_frames", 10)), min(size, int(c.get("max_frames", 600))))
    return [frames[i:i + size] for i in range(0, len(frames), size)]


def tier_settings(manifest, tier_name):
    t = dict(manifest.tier(tier_name)); t["name"] = tier_name
    t.setdefault("frame_step", 1); t.setdefault("scale", 1.0)
    if tier_name == "final" and (t["scale"] != 1 or t["frame_step"] != 1):   # defence in depth (manifest validates too)
        raise ManifestError(f"final tier refused: scale={t['scale']} frame_step={t['frame_step']}")
    return t


def stage_spec(manifest, tier, nframes, audio=False, captions=False, audio_tolerance=None):
    """What a stage output of this tier must probe as (uc.media spec)."""
    return media.expected(manifest, tier, nframes, audio, captions, audio_tolerance)


def engine_identity(ad, prof, manifest):
    return {"impl": {"adapter": ad.name, "impl_version": ad.version}, "engine": ad.fingerprint(prof, manifest),
            "encoder": chunk_encoder()}


class FFmpegVersionError(ManifestError):
    pass


def check_ffmpeg(cfg):
    """Fail closed when the config pins an ffmpeg version and the ffmpeg on PATH is another one (v0.4.1)."""
    want = cfg.raw.get("ffmpeg_required")
    if want:
        from .util import ffmpeg_version
        got = ffmpeg_version()
        if got != want:
            raise FFmpegVersionError(f"ffmpeg {got} on PATH, config requires {want} (pinned build; refusing to plan)")


def build(manifest, cfg, tier_name="final"):
    check_ffmpeg(cfg)
    tier = tier_settings(manifest, tier_name)
    tier_key = {k: v for k, v in tier.items()}
    render_tasks, fp_cache = [], {}
    for shot in manifest.shots:
        ename, prof, ad = select_engine(manifest, shot, tier, cfg)
        if ename not in fp_cache:
            fp_cache[ename] = engine_identity(ad, prof, manifest)
        first, last = shot["frames"]
        frames = list(range(first, last + 1, tier["frame_step"]))
        assets = manifest.asset_checksums(shot.get("assets", [])) if shot.get("assets") else {}
        for ci, fr in enumerate(chunk_frames(manifest, shot, frames, cfg.data_root)):
            key = {"stage": "render", "engine": fp_cache[ename], "inputs": ad.task_inputs(shot, fr, prof, manifest),
                   "assets": assets, "seed": shot.get("seed", 0), "tier": tier_key, "frames": fr,
                   "output": {"w": manifest.output["width"], "h": manifest.output["height"], "fps": manifest.output["fps"]}}
            render_tasks.append({"task_id": "r_" + hash_obj(key)[:24], "stage": "render", "shot": shot["id"],
                                 "chunk": ci, "frames": fr, "engine": ename, "adapter": ad.name,
                                 "adapter_version": ad.version, "temporal": ad.temporal,
                                 "engine_fp_sha": hash_obj(fp_cache[ename]),
                                 "expect": stage_spec(manifest, tier, len(fr)),
                                 "_shot": shot, "_profile": prof, "_key": key})
    total = sum(len(t["frames"]) for t in render_tasks)
    if tier_name == "final" and total != manifest.expected_frames():
        raise ManifestError(f"final plan covers {total} frames but the timeline has {manifest.expected_frames()}")
    fin = manifest.finishing
    vspec = stage_spec(manifest, tier, total)
    vkey = {"stage": "visual", "chunks": [t["task_id"] for t in render_tasks], "finishing": fin,
            "tier": tier_key, "fps": manifest.output["fps"] / tier["frame_step"], "encoder": visual_encoder(),
            "expect": vspec}
    visual = {"task_id": "v_" + hash_obj(vkey)[:24], "stage": "visual", "expect": vspec, "_key": vkey}
    cap = manifest.resolve(manifest.captions) if manifest.captions else None
    if cap is not None and not cap.exists():
        raise ManifestError(f"captions file missing: {manifest.captions}")
    aspec = manifest.audio
    aud = None
    if aspec:
        ap = manifest.resolve(aspec["path"])
        if ap.exists():
            aud = ap
        elif aspec["required"] and not cfg.raw.get("render_only_worker"):
            raise ManifestError(f"required audio missing: {aspec['path']}")   # render-only workers never receive audio
    d = manifest.m.get("delivery", {"crf": 18, "preset": "medium"})
    mspec = stage_spec(manifest, tier, total, bool(aud), bool(cap), aspec["tolerance_s"] if aud else None)
    mkey = {"stage": "master", "visual": visual["task_id"],
            "captions_sha": sha256_file(cap) if cap else None,
            "audio_sha": sha256_file(aud) if aud else None,
            "audio_policy": {k: aspec[k] for k in ("policy", "tolerance_s")} if aud else None,
            "delivery": d, "encoder": master_encoder(d), "expect": mspec}
    master = {"task_id": "m_" + hash_obj(mkey)[:24], "stage": "master", "expect": mspec, "_key": mkey,
              "captions": str(cap) if cap else None, "audio": str(aud) if aud else None,
              "audio_spec": aspec if aud else None}
    return {"tier": tier, "render": render_tasks, "visual": visual, "master": master}


def public(task):
    return {k: v for k, v in task.items() if not k.startswith("_")}
