"""Contract 4 storage: immutable attempt records + verified outputs, per isolated project.
Layout (under data_root/<project_id>/):
  tasks/<task_id>/output.<ext>        verified output (first verified attempt wins)
  tasks/<task_id>/verified.json       written once, with checksums
  tasks/<task_id>/attempts/<aid>.json immutable attempt result records
  tasks/<task_id>/inflight/<aid>.json advisory only; expires
  tasks/<task_id>/archive.json        durable copy record + verified checksum (location derived from config)
  tasks/<task_id>/resolutions/*.json  user decisions on duplicate_mismatch attempts
  archive_root/<project>/<task_id>/   durable copy: output file + copy of verified.json
  scratch/<aid>/                      temporary working files
State is derived from these files; nothing else is authoritative."""
import json, os, platform, shutil, time
from pathlib import Path
from .util import sha256_file, content_hash, write_once_json, atomic_write_text, now_iso, read_json, new_id
from . import CONTRACT_VERSIONS

def pid_alive(pid):
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code)); ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    try:
        os.kill(int(pid), 0)
        return True
    except (ProcessLookupError, ValueError):
        return False
    except PermissionError:
        return True


def inflight_live(meta):
    """Advisory: an in-flight marker counts only until it expires, and on this host only
    while its process is alive."""
    if meta.get("expires_epoch", 0) <= time.time():
        return False
    if meta.get("host") == platform.node() and meta.get("pid") is not None:
        return pid_alive(meta["pid"])
    return True


STATES = ("missing", "in-flight", "failed", "rendered", "durable", "corrupt", "unverified", "flagged")
OK_STATES = ("rendered", "durable")


class Store:
    def __init__(self, cfg, project_id):
        self.cfg = cfg
        self.pid = project_id
        self.root = cfg.data_root / project_id
        self.tasks = self.root / "tasks"
        self.scratch_root = self.root / "scratch"
        self.archive = cfg.archive_root / project_id
        self.restore_enabled = True      # False while another process holds the project lock
        self.events = []                 # restore / archive-quarantine events of this process

    def tdir(self, tid): return self.tasks / tid
    def scratch(self, aid):
        p = self.scratch_root / aid; p.mkdir(parents=True, exist_ok=True); return p

    def output_path(self, tid):
        d = self.tdir(tid)
        if (d / "verified.json").exists():
            return d / read_json(d / "verified.json")["file"]
        for p in d.glob("output.*"):
            return p
        return None

    # ---------- in-flight (advisory) ----------
    def mark_inflight(self, tid, aid, ttl_s=6 * 3600):
        write_once_json(self.tdir(tid) / "inflight" / f"{aid}.json",
                        {"attempt_id": aid, "started": now_iso(), "expires_epoch": time.time() + ttl_s,
                         "host": platform.node(), "pid": os.getpid()})

    def clear_inflight(self, tid, aid):
        p = self.tdir(tid) / "inflight" / f"{aid}.json"
        if p.exists():
            p.unlink()

    # ---------- publish ----------
    def publish(self, tid, aid, tmp_file, record):
        """Atomically publish tmp_file as the task output. First verified output wins;
        later attempts are compared and flagged if content differs."""
        tmp_file = Path(tmp_file)
        sha = sha256_file(tmp_file)
        chash, nframes = content_hash(tmp_file)
        d = self.tdir(tid); d.mkdir(parents=True, exist_ok=True)
        final = d / ("output" + tmp_file.suffix)
        outcome = "published"
        try:
            os.link(tmp_file, final)          # atomic, fails if exists (POSIX and NTFS)
        except FileExistsError:
            outcome = "duplicate"
        except OSError:                       # filesystem without hard links
            if final.exists():
                outcome = "duplicate"
            else:
                shutil.copy2(tmp_file, str(final) + ".part"); os.replace(str(final) + ".part", final)
        if outcome == "published":
            ok = write_once_json(d / "verified.json", {"schema": CONTRACT_VERSIONS["result"], "task_id": tid,
                                                         "attempt_id": aid, "file": final.name, "sha256": sha,
                                                         "content_hash": chash, "frames": nframes,
                                                         "bytes": final.stat().st_size, "verified_at": now_iso()})
            if not ok:
                outcome = "duplicate"
        if outcome == "duplicate":
            v = read_json(d / "verified.json") if (d / "verified.json").exists() else {}
            outcome = "duplicate_identical" if v.get("content_hash") == chash else "duplicate_mismatch"
        tmp_file.unlink(missing_ok=True)
        rec = {**{k: v for k, v in record.items() if k not in ("outcome",)},
               "schema": CONTRACT_VERSIONS["result"], "task_id": tid, "attempt_id": aid, "outcome": outcome,
               "sha256": sha, "content_hash": chash, "frames": nframes, "finished": now_iso()}
        write_once_json(d / "attempts" / f"{aid}.json", rec)
        return rec

    def record_failure(self, tid, aid, failure_class, message, record=None):
        rec = {"schema": CONTRACT_VERSIONS["result"], "task_id": tid, "attempt_id": aid, "outcome": "failed",
               "failure_class": failure_class, "message": str(message)[:2000], "finished": now_iso()}
        rec = {**(record or {}), **rec}
        write_once_json(self.tdir(tid) / "attempts" / f"{aid}.json", rec)
        return rec

    # ---------- derived state ----------
    def _archived(self, tid):
        """(archive file, archived verified.json) - location derived from the configured archive root
        (never from a stored absolute path, so a moved/remapped archive still resolves)."""
        ad = self.archive / tid
        meta = ad / "verified.json"
        if not meta.exists():
            v = self.tdir(tid) / "verified.json"
            if not (v.exists() and (self.tdir(tid) / "archive.json").exists()):
                return None, None
            meta = v
        try:
            m = read_json(meta)
        except Exception:
            return None, None
        f = ad / m["file"]
        return (f if f.exists() else None), m

    def _try_restore(self, tid, why):
        """Restore a checksum-verified archived copy into the task dir. Returns 'durable' on success,
        'corrupt' if the archive exists but fails its checksum (it is then quarantined), None if none."""
        af, meta = self._archived(tid)
        if af is None:
            return None
        if sha256_file(af) != meta["sha256"]:
            self.quarantine_archive(tid, f"archived copy failed sha256 while recovering ({why})")
            return "corrupt"
        if not self.restore_enabled:
            self.events.append({"task_id": tid, "event": "restorable", "why": why})
            return "durable"
        d = self.tdir(tid); d.mkdir(parents=True, exist_ok=True)
        final = d / meta["file"]
        part = d / (meta["file"] + f".restore.{new_id()}")
        # always a real copy: a hard link would make the working copy and the durable copy one inode,
        # so damage to either would destroy both (found by the ported candidate archive test)
        shutil.copy2(af, part)
        if sha256_file(part) != meta["sha256"]:
            part.unlink(missing_ok=True)
            return "corrupt"
        if final.exists():
            q = self.root / "quarantine" / f"{tid}_{new_id()}"; q.mkdir(parents=True, exist_ok=True)
            shutil.move(str(final), str(q / final.name)); (q / "reason.txt").write_text(f"replaced by archive restore: {why}")
        os.replace(part, final)
        if not (d / "verified.json").exists():
            write_once_json(d / "verified.json", meta)
        if not (d / "archive.json").exists():
            atomic_write_text(d / "archive.json", json.dumps({"sha256": meta["sha256"], "archived_at": None,
                                                                "restored_at": now_iso()}, indent=1))
        write_once_json(d / "restores" / f"{new_id()}.json", {"task_id": tid, "why": why, "restored_at": now_iso(),
                                                              "sha256": meta["sha256"]})
        self.events.append({"task_id": tid, "event": "restored", "why": why})
        return "durable"

    def state(self, tid, deep=False):
        """Derived state. Before declaring missing or corrupt, a checksum-verified archived copy is
        restored ('durable', event 'restored'); a corrupt archive is quarantined. A task with an
        unresolved duplicate_mismatch is 'flagged' (never counts as complete)."""
        st = self._state(tid, deep)
        if st in OK_STATES and self.unresolved_mismatch(tid):
            return "flagged"
        return st

    def _state(self, tid, deep):
        d = self.tdir(tid)
        v = d / "verified.json"
        out = self.output_path(tid)
        if v.exists() and out and out.exists():
            meta = read_json(v)
            if out.stat().st_size != meta["bytes"] or (deep and sha256_file(out) != meta["sha256"]):
                return self._try_restore(tid, "working output corrupt") or "corrupt"
            if (d / "archive.json").exists():
                af, am = self._archived(tid)
                if af is not None:
                    if af.stat().st_size == meta["bytes"] and (not deep or sha256_file(af) == meta["sha256"]):
                        return "durable"
                    self.quarantine_archive(tid, "archived copy failed size/sha256 check")
            return "rendered"
        if v.exists() and not (out and out.exists()):
            return self._try_restore(tid, "working output missing") or "corrupt"
        if out and out.exists():
            return "unverified"       # crash between link and record
        r = self._try_restore(tid, "task record missing")   # archive-only recovery
        if r == "durable":
            return r
        infl = list((d / "inflight").glob("*.json")) if (d / "inflight").exists() else []
        if any(inflight_live(read_json(p)) for p in infl):
            return "in-flight"
        atts = list((d / "attempts").glob("*.json")) if (d / "attempts").exists() else []
        if atts and all(read_json(p)["outcome"] == "failed" for p in atts):
            return "failed"
        return "missing"

    def mismatches(self, tid):
        d = self.tdir(tid) / "attempts"
        if not d.exists():
            return set()
        return {read_json(p)["attempt_id"] for p in d.glob("*.json") if read_json(p)["outcome"] == "duplicate_mismatch"}

    def resolved(self, tid):
        d = self.tdir(tid) / "resolutions"
        out = set()
        if d.exists():
            for p in d.glob("*.json"):
                out |= set(read_json(p).get("attempt_ids", []))
        return out

    def unresolved_mismatch(self, tid):
        return sorted(self.mismatches(tid) - self.resolved(tid))

    def flags(self, tid):
        return ["duplicate_mismatch"] if self.unresolved_mismatch(tid) else []

    def resolve(self, tid, decision, note=""):
        """User decision on mismatched duplicates: keep_verified (acknowledge, keep first output) or
        quarantine (remove the verified output so the task re-renders)."""
        if decision not in ("keep_verified", "quarantine"):
            raise ValueError("decision must be keep_verified or quarantine")
        ids = self.unresolved_mismatch(tid)
        if not ids:
            raise ValueError(f"{tid}: no unresolved duplicate_mismatch")
        if decision == "quarantine":
            self.quarantine(tid, f"resolve: quarantined after duplicate_mismatch {ids}. {note}")
            self.quarantine_archive(tid, "resolve: output quarantined by user decision")
        write_once_json(self.tdir(tid) / "resolutions" / f"{new_id()}.json",
                        {"task_id": tid, "attempt_ids": ids, "decision": decision, "note": note, "at": now_iso()})
        return {"task_id": tid, "resolved": ids, "decision": decision}

    def quarantine(self, tid, reason):
        d = self.tdir(tid)
        q = self.root / "quarantine" / f"{tid}_{new_id()}"
        q.mkdir(parents=True, exist_ok=True)
        for name in ["verified.json"] + [p.name for p in d.glob("output.*")]:
            if (d / name).exists():
                shutil.move(str(d / name), str(q / name))
        (q / "reason.txt").write_text(reason)
        return q

    def quarantine_archive(self, tid, reason):
        ad = self.archive / tid
        if not ad.exists():
            return None
        q = self.root / "quarantine" / f"archive_{tid}_{new_id()}"
        q.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(ad), str(q))
        (q / "reason.txt").write_text(reason)
        (self.tdir(tid) / "archive.json").unlink(missing_ok=True)
        self.events.append({"task_id": tid, "event": "archive_quarantined", "why": reason})
        return q

    # ---------- durable archive ----------
    def archive_task(self, tid):
        meta = read_json(self.tdir(tid) / "verified.json")
        src = self.output_path(tid)
        dst = self.archive / tid / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not (dst.exists() and sha256_file(dst) == meta["sha256"]):
            shutil.copy2(src, str(dst) + ".part"); os.replace(str(dst) + ".part", dst)
        if sha256_file(dst) != meta["sha256"]:
            raise IOError(f"archive copy of {tid} failed checksum")
        atomic_write_text(dst.parent / "verified.json", json.dumps(meta, indent=1, sort_keys=True))
        atomic_write_text(self.tdir(tid) / "archive.json",
                          json.dumps({"sha256": meta["sha256"], "archived_at": now_iso()}, indent=1))
        return dst

    # ---------- usage ----------
    def usage_bytes(self):
        tot = 0
        for root in (self.root, self.archive):
            if root.exists():
                for p in root.rglob("*"):
                    if p.is_file():
                        tot += p.stat().st_size
        return tot

    def gc_scratch(self):
        """Remove scratch of attempts that are no longer in flight (crashed or finished)."""
        live = set()
        if self.tasks.exists():
            for f in self.tasks.glob("*/inflight/*.json"):
                if inflight_live(read_json(f)):
                    live.add(f.stem)
        n = 0
        if self.scratch_root.exists():
            for p in self.scratch_root.iterdir():
                if p.name not in live:
                    shutil.rmtree(p, ignore_errors=True); n += 1
        return n
