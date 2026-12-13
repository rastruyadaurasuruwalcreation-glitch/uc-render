import hashlib, json, os, time, uuid, subprocess, tempfile
from pathlib import Path

def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def hash_obj(obj):
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()

def sha256_file(p, bufsize=1 << 20):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while True:
            b = f.read(bufsize)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def new_id():
    return time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:8]

def atomic_write_text(path, text):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_", suffix=path.suffix)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)

def write_once_json(path, obj):
    """Create a file exclusively. Returns True if written, False if it already existed."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj, indent=1, sort_keys=True)); f.flush(); os.fsync(f.fileno())
    return True

def read_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))

DEFAULT_TIMEOUT = float(os.environ.get("UC_SUBPROCESS_TIMEOUT_SECONDS", "21600"))  # candidate: bounded by default


def run(cmd, timeout=None, **kw):
    timeout = DEFAULT_TIMEOUT if timeout is None else timeout
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"command timed out after {timeout}s: {' '.join(map(str, cmd))[:300]}")
    if r.returncode != 0:
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(map(str, cmd))}\n{r.stderr[-2000:]}")
    return r

def content_hash(video_path):
    """Hash of decoded frame content (framemd5), independent of container metadata."""
    r = run(["ffmpeg", "-v", "error", "-xerror", "-i", str(video_path), "-map", "0:v:0", "-f", "framemd5", "-"])
    lines = [l.split(",")[-1].strip() for l in r.stdout.splitlines() if l and not l.startswith("#")]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest(), len(lines)


# ---------- Phase A.1 helpers ----------
import re as _re, signal as _signal, sys as _sys
from fractions import Fraction

_FFV = {}

def ffmpeg_version():
    """Normalised ffmpeg version (major.minor.patch) used in keys; the full banner is machine-specific."""
    if "v" not in _FFV:
        line = run(["ffmpeg", "-version"]).stdout.splitlines()[0]
        m = _re.search(r"ffmpeg version n?(\d+\.\d+(?:\.\d+)?)", line)
        _FFV["v"] = m.group(1) if m else line.split()[2]
        _FFV["banner"] = line
    return _FFV["v"]

def ffmpeg_banner():
    ffmpeg_version(); return _FFV["banner"]


def _descendants(pid):
    """All descendant pids of pid (POSIX), collected before anything is killed so orphans are not missed."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=20).stdout
        kids = {}
        for line in out.splitlines():
            p = line.split()
            if len(p) == 2:
                kids.setdefault(int(p[1]), []).append(int(p[0]))
    except Exception:
        kids = {}
        for d in Path("/proc").glob("[0-9]*"):
            try:
                st = (d / "stat").read_text(); ppid = int(st.rsplit(")", 1)[1].split()[1])
                kids.setdefault(ppid, []).append(int(d.name))
            except Exception:
                pass
    res, stack = [], [int(pid)]
    while stack:
        for c in kids.get(stack.pop(), []):
            res.append(c); stack.append(c)
    return res


def kill_tree(proc_or_pid):
    """Kill a process and every descendant (browser children included). Returns the pids signalled."""
    pid = getattr(proc_or_pid, "pid", proc_or_pid)
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return [pid]
    pids = [pid] + _descendants(pid)
    groups = set()
    for p in pids:
        try:
            groups.add(os.getpgid(p))
        except Exception:
            pass
    for g in groups:
        if g in pids:                       # only groups led by the tree itself (never our own group)
            try: os.killpg(g, _signal.SIGKILL)
            except Exception: pass
    for p in pids:
        try: os.kill(p, _signal.SIGKILL)
        except Exception: pass
    if hasattr(proc_or_pid, "wait"):
        try: proc_or_pid.wait(timeout=10)
        except Exception: pass
    return pids


def pids_alive(pids):
    alive = []
    for p in pids:
        try:
            os.kill(p, 0)
            st = Path(f"/proc/{p}/stat")
            if st.exists() and st.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                continue                    # zombie: already dead, waiting to be reaped
            alive.append(p)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    return alive


def sha256_text(p):
    """Checksum of a text source with line endings normalised (CRLF/CR -> LF), so a Windows
    checkout (git autocrlf) yields the same render key as Linux."""
    data = Path(p).read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def tree_sha(d):
    """One checksum over every file under folder d (relative path + line-ending-normalised content), sorted;
    caches and VCS folders skipped. Fingerprints a scene with everything it can load."""
    d = Path(d); h = hashlib.sha256()
    for p in sorted(x for x in d.rglob("*") if x.is_file() and not ({"__pycache__", ".git", "node_modules"} & set(x.relative_to(d).parts))):
        h.update(p.relative_to(d).as_posix().encode() + b"\0" + sha256_text(p).encode() + b"\n")
    return h.hexdigest()
