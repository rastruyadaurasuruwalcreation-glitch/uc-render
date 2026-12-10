"""Local backend: N worker threads, each owning one long-lived engine session per engine,
so a worker renders many chunks without restarting the engine. Portable (Linux/Windows/macOS).
Phase A.1: real free-disk check (always), per-task timeout with process-tree kill, every chunk is
probed against its planned spec before publish, flagged tasks are never re-rendered silently."""
import queue, shutil, threading, time, json
from pathlib import Path
from .base import Backend
from ..util import new_id, run, hash_obj
from .. import adapters as A
from .. import media
from ..adapters.base import TaskTimeout
from ..store import OK_STATES


class StorageBudgetExceeded(Exception):
    pass


class InsufficientDiskSpace(StorageBudgetExceeded):
    pass


def encode_chunk(frames_dir, out_file, fps, scale, out_w, out_h, timeout=None):
    vf = []
    if scale != 1.0:
        vf = ["-vf", f"scale={int(out_w*scale)}:{int(out_h*scale)}:flags=lanczos"]
    run(["ffmpeg", "-v", "error", "-y", "-framerate", str(fps), "-i", str(Path(frames_dir) / "f_%06d.png"),
         *vf, "-c:v", "ffv1", "-level", "3", "-g", "1", "-pix_fmt", "yuv444p",
         "-fflags", "+bitexact", "-flags:v", "+bitexact", "-map_metadata", "-1", str(out_file)], timeout=timeout)


def min_free_bytes(cfg):
    st = cfg.storage
    if st.get("min_free_bytes") is not None:
        return int(st["min_free_bytes"])
    return int(float(st.get("min_free_gb", 0.5)) * 1024 ** 3)


def disk_check(cfg, store, need_bytes):
    """Real free space at the data root (nearest existing ancestor) must cover the projected new
    bytes plus the configured reserve - enforced even when no budget is set."""
    p = store.root
    while not p.exists():
        p = p.parent
    free = shutil.disk_usage(p).free
    reserve = min_free_bytes(cfg)
    if free < need_bytes + reserve:
        raise InsufficientDiskSpace(f"insufficient actual free disk space at {p}: free {free/1024**3:.2f} GB < "
                                    f"projected {need_bytes/1024**3:.2f} GB + reserve {reserve/1024**3:.2f} GB; nothing scheduled")
    return free


class LocalBackend(Backend):
    name = "local"

    def check_budget(self, pending, bytes_per_frame):
        need = sum(len(t["frames"]) for t in pending) * bytes_per_frame
        disk_check(self.cfg, self.store, need)
        budget = self.cfg.storage.get("budget_gb")
        if not budget:
            return None
        projected = self.store.usage_bytes() + need
        if projected > budget * 1024 ** 3:
            raise StorageBudgetExceeded(
                f"projected {projected/1024**3:.2f} GB exceeds budget {budget} GB; nothing scheduled")
        return projected

    def submit(self, tasks, tier, workers=1, retries=1, force=False, verify=True, log=print):
        """verify=True re-hashes existing outputs (sha256) so silent corruption is re-rendered."""
        pending, flagged = [], []
        for t in tasks:
            st = self.store.state(t["task_id"], deep=verify)
            if st in OK_STATES:
                continue
            if st == "flagged":
                flagged.append(t["task_id"]); log(f"skip {t['task_id']} (flagged duplicate_mismatch; resolve first)"); continue
            if st == "in-flight" and not force:
                log(f"skip {t['task_id']} (in flight elsewhere; advisory)"); continue
            if st in ("corrupt", "unverified"):
                self.store.quarantine(t["task_id"], f"state={st} before rerender")
            pending.append(t)
        if not pending:
            return {"rendered": 0, "failed": 0, "dup_mismatch": 0, "flagged": flagged, "workers": workers, "sessions": []}
        self.check_budget(pending, self.cfg.storage.get("bytes_per_frame_estimate", 1_500_000))
        timeout = self.cfg.raw.get("limits", {}).get("task_timeout_s", 3600)
        q = queue.Queue()
        for t in pending:
            q.put((t, 0))
        results, lock, sessions = {"rendered": 0, "failed": 0, "dup_mismatch": 0, "timeouts": 0}, threading.Lock(), []
        out = self.m.output
        fps = out["fps"] / tier["frame_step"]

        def render_bounded(s, t, data_dir, frames_dir):
            """Watchdog for any adapter: if the session does not return within timeout(+grace),
            kill it (process tree) and fail the task."""
            box = {}
            def go():
                try: box["r"] = s.render(t, data_dir, frames_dir)
                except BaseException as e: box["e"] = e
            th = threading.Thread(target=go, daemon=True); th.start(); th.join(timeout + 15)
            if th.is_alive():
                pids = getattr(s, "kill")() or []
                raise TaskTimeout(f"timeout after {timeout}s (watchdog); killed session pids={pids}")
            if "e" in box:
                raise box["e"]
            return box["r"]

        def worker(wi):
            sess = {}
            try:
                while True:
                    try:
                        t, tries = q.get_nowait()
                    except queue.Empty:
                        return
                    aid = new_id(); tid = t["task_id"]
                    self.store.mark_inflight(tid, aid)
                    scratch = self.store.scratch(aid)
                    rec = {"stage": "render", "shot": t["shot"], "chunk": t["chunk"], "engine": t["engine"],
                           "adapter": t["adapter"], "adapter_version": t.get("adapter_version"),
                           "engine_fp_sha": t.get("engine_fp_sha"), "task_key_sha": hash_obj(t["_key"]),
                           "backend": self.name, "worker": wi, "frames_in": [t["frames"][0], t["frames"][-1], len(t["frames"])],
                           "tier": tier, "settings_actual": {"fps": fps, "scale": tier["scale"],
                           "width": int(out["width"] * tier["scale"]), "height": int(out["height"] * tier["scale"]),
                           "codec": "ffv1/yuv444p"}}
                    try:
                        ad = A.get(t["adapter"], self.cfg)
                        if t["engine"] not in sess:
                            s0 = time.time()
                            sess[t["engine"]] = ad.open_session(t["_profile"], self.m, tier)
                            sessions.append({"worker": wi, "engine": t["engine"], "start_s": round(time.time() - s0, 2)})
                        s = sess[t["engine"]]
                        s.timeout_s = timeout
                        ad.prepare(t, scratch / "data", self.m)
                        t0 = time.time()
                        stats = render_bounded(s, t, scratch / "data", scratch / "frames")
                        t1 = time.time()
                        tmp = scratch / "chunk.mkv"
                        encode_chunk(scratch / "frames", tmp, fps, tier["scale"], out["width"], out["height"], timeout=timeout)
                        t2 = time.time()
                        rec["media"] = media.verify(tmp, t["expect"])        # publish only if it matches the plan
                        rec.update({"render_s": round(t1 - t0, 2), "encode_s": round(t2 - t1, 2),
                                    "setup_s": stats.get("setup_s"), "frame_wall_s": stats.get("frame_wall_s")})
                        r = self.store.publish(tid, aid, tmp, rec)
                        with lock:
                            results["rendered"] += 1
                            if r["outcome"] == "duplicate_mismatch":
                                results["dup_mismatch"] += 1
                        log(f"[w{wi}] {tid} {t['shot']}#{t['chunk']} {len(t['frames'])}f render {rec['render_s']}s -> {r['outcome']}")
                    except Exception as e:
                        is_to = isinstance(e, (TaskTimeout, TimeoutError))
                        self.store.record_failure(tid, aid, "timeout" if is_to else "technical", e, rec)
                        log(f"[w{wi}] {tid} FAILED ({tries+1}): {str(e)[:300]}")
                        if t["engine"] in sess:      # a failed session may be broken; kill its process tree
                            try: sess.pop(t["engine"]).kill()
                            except Exception: pass
                        with lock:
                            if is_to: results["timeouts"] += 1
                        if tries < retries:
                            q.put((t, tries + 1))
                        else:
                            with lock: results["failed"] += 1
                    finally:
                        self.store.clear_inflight(tid, aid)
                        shutil.rmtree(scratch, ignore_errors=True)
            finally:
                for s in sess.values():
                    try: s.close()
                    except Exception: pass

        ths = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(max(1, workers))]
        for th in ths: th.start()
        for th in ths: th.join()
        results["workers"] = workers; results["sessions"] = sessions; results["flagged"] = flagged
        return results
