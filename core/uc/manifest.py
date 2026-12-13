"""Contract 1: project manifest (uc.manifest/1.1; minor bump in Phase A.1: niche_id + reference_profile
required, audio is an object with an explicit duration policy, final tier must be the authorized spec).
A manifest is the only mutable project file. Paths are project-relative or 'root:<name>/<rel>'
(resolved through the machine-local config), so manifests stay portable."""
import re
from pathlib import Path
from .util import read_json, sha256_file
from . import CONTRACT_VERSIONS

TIMING_DRIVERS_IMPLEMENTED = {"fixed"}
TIMING_DRIVERS_RESERVED = {"narration", "music", "event", "visual"}
AUDIO_POLICIES = {"require_exact", "pad_silence", "trim_audio", "pad_or_trim"}
# names used by the ChatGPT A.1 candidate, accepted as aliases
AUDIO_POLICY_ALIASES = {"strict": "require_exact", "pad_short_reject_long": "pad_silence", "pad_or_trim": "pad_or_trim"}
# Phase B2: what a project is FOR. Only `production` (original work, verified outputs) can receive creative acceptance.
#   infrastructure          engine/pipeline test scenes (fixture mode)
#   research_reconstruction rebuilding a reference to learn from it (may use reference media; never creative acceptance)
#   production              original work bound to a reference profile's requirements (production mode)
PURPOSES = ("infrastructure", "research_reconstruction", "production")
PROFILE_REF = re.compile(r"^[a-z0-9][a-z0-9_-]*@v?[1-9][0-9]*$")
NICHE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def parse_profile_ref(ref):
    pid, _, v = ref.partition("@")
    return pid, int(v.lstrip("v"))


class ManifestError(Exception):
    pass


class Manifest:
    def __init__(self, path, config):
        self.path = Path(path).resolve()
        self.dir = self.path.parent
        self.cfg = config
        self.m = read_json(self.path)
        self.validate()

    # ---------- paths ----------
    def resolve(self, ref):
        if ref is None:
            return None
        ref = str(ref)
        if ref.startswith("root:"):
            name, _, rel = ref[5:].partition("/")
            base = self.cfg.root(name).resolve()
        else:
            base, rel = self.dir, ref
        if Path(rel).is_absolute():
            raise ManifestError(f"path {ref!r} is absolute; use a project-relative path or root:<name>/...")
        p = (base / rel).resolve()
        if p != base and base not in p.parents:      # also catches ../ and symlinks that leave the folder
            raise ManifestError(f"path {ref!r} leaves {'root ' + name if ref.startswith('root:') else 'the project folder'}")
        return p

    # ---------- validation ----------
    def validate(self):
        m, errs = self.m, []
        if m.get("schema") == "uc.manifest/1":
            errs.append("manifest uc.manifest/1 must be migrated to uc.manifest/1.1 "
                        "(add niche_id, reference_profile; audio as {path, policy, tolerance_s})")
        elif m.get("schema") != CONTRACT_VERSIONS["manifest"]:
            errs.append(f"schema must be {CONTRACT_VERSIONS['manifest']}")
        # Phase B scope binding: every project declares exactly one niche and one reference profile
        if not isinstance(m.get("niche_id"), str) or not NICHE_ID.match(m.get("niche_id", "")):
            errs.append("niche_id is required ([a-z0-9_-])")
        if not isinstance(m.get("reference_profile"), str) or not PROFILE_REF.match(m.get("reference_profile", "")):
            errs.append("reference_profile is required as '<profile_id>@v<N>'")
        if "reference_profiles" in m:
            refs = m["reference_profiles"]
            if not (isinstance(refs, list) and all(isinstance(r, str) and PROFILE_REF.match(r) for r in refs)):
                errs.append("reference_profiles must be a list of '<profile_id>@v<N>'")
            elif not isinstance(m.get("user_combination"), dict):
                errs.append("using more than one reference profile requires an explicit user_combination record")
        mode = m.get("mode", "fixture")
        if mode not in ("fixture", "production"):
            errs.append("mode must be 'fixture' or 'production'")
        purpose = m.get("purpose", "production" if mode == "production" else "infrastructure")
        if purpose not in PURPOSES:
            errs.append(f"purpose must be one of {list(PURPOSES)}")
        elif purpose == "production" and mode != "production":
            errs.append("purpose 'production' needs mode 'production' (reference requirements enforced)")
        elif purpose == "infrastructure" and mode != "fixture":
            errs.append("purpose 'infrastructure' is for fixture-mode projects")
        if mode == "production" and not isinstance(m.get("requirement_bindings"), list):
            errs.append("production mode needs requirement_bindings (a list; may be empty only if the profile has no mandatory requirement)")
        pid = m.get("project_id", "")
        if not pid or not all(c.isalnum() or c in "-_" for c in pid):
            errs.append("project_id must be non-empty [A-Za-z0-9-_]")
        out = m.get("output", {})
        for k in ("width", "height", "fps"):
            if not isinstance(out.get(k), (int, float)) or out.get(k) <= 0:
                errs.append(f"output.{k} must be a positive number")
        for k in ("width", "height"):          # candidate: yuv420p delivery needs even integer sizes
            if isinstance(out.get(k), (int, float)) and (not isinstance(out.get(k), int) or out[k] % 2):
                errs.append(f"output.{k} must be an even integer")
        drv = m.get("timing", {}).get("driver", "fixed")
        if drv not in TIMING_DRIVERS_IMPLEMENTED:
            errs.append(f"timing driver '{drv}' not implemented in Phase A"
                        + (" (reserved)" if drv in TIMING_DRIVERS_RESERVED else ""))
        engines = m.get("engines", {})
        if not engines:
            errs.append("engines must declare at least one engine profile")
        for name, e in engines.items():
            if "adapter" not in e:
                errs.append(f"engine {name}: adapter missing")
        tiers = m.get("tiers", {})
        if "final" not in tiers:
            errs.append("tiers.final is required")
        for tn, t in tiers.items():
            if not isinstance(t, dict):
                errs.append(f"tier {tn} must be an object"); continue
            sc, fs = t.get("scale", 1.0), t.get("frame_step", 1)
            if not isinstance(sc, (int, float)) or not (0 < sc <= 1):
                errs.append(f"tier {tn}: scale must be in (0, 1]")
            if not isinstance(fs, int) or isinstance(fs, bool) or fs < 1:
                errs.append(f"tier {tn}: frame_step must be an integer >= 1")
            elif isinstance(sc, (int, float)) and isinstance(out.get("width"), int) and isinstance(out.get("height"), int) and (
                    int(out["width"] * sc) % 2 or int(out["height"] * sc) % 2):
                errs.append(f"tier {tn}: scaled size must be even integers")
            if tn == "final":
                # the final tier IS the authorized spec: no reduction of any kind is accepted
                if sc != 1:
                    errs.append(f"final tier refused: scale={sc} (must be 1; final must match the authorized output)")
                if fs != 1:
                    errs.append(f"final tier refused: frame_step={fs} (must be 1; final must contain every frame)")
                for k in ("width", "height", "fps"):
                    if k in t and t[k] != out.get(k):
                        errs.append(f"final tier refused: {k}={t[k]} differs from authorized output.{k}={out.get(k)}")
        ids, last_end = set(), None
        shots = m.get("shots", [])
        if not shots:
            errs.append("shots must not be empty")
        for s in shots:
            sid = s.get("id")
            if not sid or sid in ids:
                errs.append(f"shot id missing or duplicate: {sid}")
            ids.add(sid)
            fr = s.get("frames")
            if not (isinstance(fr, list) and len(fr) == 2 and fr[0] <= fr[1]):
                errs.append(f"shot {sid}: frames must be [first, last] inclusive")
            elif last_end is not None and fr[0] != last_end + 1:
                errs.append(f"shot {sid}: frames must continue from previous shot (expected {last_end+1})")
            else:
                last_end = fr[1]
            if s.get("engine") not in engines and s.get("engine") != "auto":
                errs.append(f"shot {sid}: engine '{s.get('engine')}' not declared")
        for a in m.get("assets", []):
            for k in ("id", "path", "sha256", "license", "source"):
                if k not in a:
                    errs.append(f"asset {a.get('id')}: '{k}' required (provenance)")
        a = m.get("audio")
        if a is not None:
            if not isinstance(a, dict):
                errs.append("audio must be null or {path, policy, tolerance_s, required} (uc.manifest/1.1)")
            else:
                if not isinstance(a.get("path"), str) or not a["path"]:
                    errs.append("audio.path is required")
                if AUDIO_POLICY_ALIASES.get(a.get("policy"), a.get("policy")) not in AUDIO_POLICIES:
                    errs.append(f"audio.policy must be one of {sorted(AUDIO_POLICIES)} (explicit; no implicit -shortest)")
                tol = a.get("tolerance_s", 0.05)
                if not isinstance(tol, (int, float)) or tol < 0:
                    errs.append("audio.tolerance_s must be >= 0")
                if not isinstance(a.get("required", True), bool):
                    errs.append("audio.required must be boolean")
        if not errs:
            from .jsonschema_lite import check
            errs += [f"schema: {e}" for e in check(m, "manifest.v1.schema.json")]
        if errs:
            raise ManifestError("; ".join(errs))

    # ---------- accessors ----------
    @property
    def project_id(self): return self.m["project_id"]
    @property
    def output(self): return self.m["output"]
    @property
    def shots(self): return self.m["shots"]
    @property
    def engines(self): return self.m["engines"]
    def tier(self, name):
        if name not in self.m["tiers"]:
            raise ManifestError(f"tier '{name}' not defined")
        return self.m["tiers"][name]
    @property
    def finishing(self): return self.m.get("finishing", {})
    @property
    def chunking(self): return self.m.get("chunking", {"mode": "fixed", "frames": 60})
    @property
    def captions(self): return self.m.get("captions")
    @property
    def audio(self):
        """Normalised audio spec or None."""
        a = self.m.get("audio")
        if a is None:
            return None
        return {"path": a["path"], "policy": AUDIO_POLICY_ALIASES.get(a["policy"], a["policy"]), "tolerance_s": float(a.get("tolerance_s", 0.05)),
                "required": bool(a.get("required", True))}
    @property
    def mode(self): return self.m.get("mode", "fixture")
    @property
    def purpose(self): return self.m.get("purpose", "production" if self.mode == "production" else "infrastructure")
    @property
    def niche_id(self): return self.m["niche_id"]
    @property
    def reference_profile(self): return self.m["reference_profile"]
    def expected_frames(self):
        return self.shots[-1]["frames"][1] - self.shots[0]["frames"][0] + 1

    def asset_checksums(self, ids):
        """Verify and return checksums of the assets a shot references."""
        out = {}
        for a in self.m.get("assets", []):
            if a["id"] in ids:
                actual = sha256_file(self.resolve(a["path"]))
                if actual != a["sha256"]:
                    raise ManifestError(f"asset {a['id']} checksum mismatch: manifest {a['sha256'][:12]} actual {actual[:12]}")
                out[a["id"]] = actual
        missing = set(ids) - set(out)
        if missing:
            raise ManifestError(f"assets not declared: {sorted(missing)}")
        return out
