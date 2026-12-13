"""Per-project run lock: one mutating command per project at a time.
Created with O_EXCL; a lock left by a dead process on this host (or older than stale_after_s
from another host) is stale and is replaced."""
import json, os, platform, time
from pathlib import Path
from .store import pid_alive


class ProjectLocked(Exception):
    pass


class ProjectLock:
    def __init__(self, path, stale_after_s=24 * 3600, command=""):
        self.path = Path(path); self.stale_after_s = stale_after_s; self.command = command; self.held = False

    def _info(self):
        try:
            return json.loads(self.path.read_text())
        except Exception:
            return None

    def _stale(self, info):
        if info is None:                      # unreadable/partial: stale only if old
            try:
                return time.time() - self.path.stat().st_mtime > 60
            except FileNotFoundError:
                return True
        if info.get("host") == platform.node():
            return not pid_alive(info.get("pid", -1))
        return time.time() - info.get("epoch", 0) > self.stale_after_s

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(3):
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError:
                info = self._info()
                if self._stale(info):
                    stale = self.path.with_name(self.path.name + f".stale.{int(time.time()*1000)}")
                    try:
                        os.replace(self.path, stale); stale.unlink(missing_ok=True)
                    except FileNotFoundError:
                        pass
                    continue
                raise ProjectLocked(f"project is locked by pid {info and info.get('pid')} on "
                                    f"{info and info.get('host')} ({info and info.get('command')}) since "
                                    f"{info and info.get('started')}; lock file {self.path}")
            with os.fdopen(fd, "w") as f:
                json.dump({"pid": os.getpid(), "host": platform.node(), "epoch": time.time(),
                           "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "command": self.command}, f)
            self.held = True
            return self
        raise ProjectLocked(f"could not acquire {self.path}")

    def release(self):
        if self.held:
            info = self._info()
            if info and info.get("pid") == os.getpid() and info.get("host") == platform.node():
                self.path.unlink(missing_ok=True)
            self.held = False

    def __enter__(self): return self.acquire()
    def __exit__(self, *a): self.release()
