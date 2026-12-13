"""Machine-local configuration. Nothing machine-specific is hardcoded in the core.
Lookup order: --config path, $UC_CONFIG, ./uc.config.json. Paths may be relative to the config file."""
import os, json
from pathlib import Path

DEFAULTS = {"data_root": "uc_data", "archive_root": "uc_archive", "roots": {},
            "node": "node", "node_modules": None, "env": {},
            "storage": {"budget_gb": None, "keep_if_render_seconds_over": 120}}

class Config:
    def __init__(self, path=None):
        path = path or os.environ.get("UC_CONFIG") or "uc.config.json"
        self.path = Path(path).resolve()
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.raw = {**DEFAULTS, **data}
        self.base = self.path.parent
        st = dict(DEFAULTS["storage"]); st.update(data.get("storage", {})); self.raw["storage"] = st
        # pinned ffmpeg (v0.4.1): `ffmpeg_dir` puts a pinned build first on PATH for this process and every engine
        # subprocess; `ffmpeg_required` (major.minor.patch) makes planning fail closed on any other version.
        fd = self.raw.get("ffmpeg_dir")
        if fd:
            d = str(self.p(fd))
            if d not in os.environ.get("PATH", "").split(os.pathsep):
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")

    def p(self, value):
        if value is None:
            return None
        v = Path(os.path.expandvars(os.path.expanduser(str(value))))
        return v if v.is_absolute() else (self.base / v).resolve()

    @property
    def data_root(self): return self.p(self.raw["data_root"])
    @property
    def archive_root(self): return self.p(self.raw["archive_root"])
    @property
    def storage(self): return self.raw["storage"]
    @property
    def node(self): return self.raw["node"]
    @property
    def node_modules(self): return self.p(self.raw["node_modules"])
    def env(self):
        e = dict(os.environ)
        for k, v in self.raw.get("env", {}).items():
            e[k] = str(self.p(v)) if ("PATH" in k or "/" in str(v) or "\\" in str(v)) else str(v)
        return e
    def root(self, name):
        if name not in self.raw["roots"]:
            raise KeyError(f"root '{name}' is not defined in {self.path}")
        return self.p(self.raw["roots"][name])
