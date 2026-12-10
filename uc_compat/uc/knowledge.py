"""Phase B minimal foundation: scoped knowledge with isolation.

Five scopes (config `knowledge_root`, default ./knowledge):
  1 universal/            technical mechanisms only; entries arrive via an evidenced promotion record
      mechanisms/<id>.json, promotions/<id>.json
  2 niches/<niche_id>/niche.json                         niche creative knowledge
  3 niches/<niche_id>/references/<profile_id>/v<N>/profile.json (+ profile.sha256)
                                                          immutable once written; new version = new dir
  4 <project dir>/creative/                               project creative assets and decisions
  5 execution state                                       the existing store (data_root), unchanged

Isolation: a project sees exactly one niche and the reference profile(s) its manifest declares.
Anything else requested through its context raises IsolationError. Profiles are never merged
automatically; merge_profiles() requires an explicit user_combination record.
A profile documents a reference; it does not prove that it can be reproduced.

Evidence artifact checks reuse the logic of v0.6.2 tools/evidence_gate_v060.py `artifact()`
(relative path inside the root, non-empty file, exact SHA-256)."""
import json, math, os, re, shutil, stat, subprocess
from pathlib import Path
from .jsonschema_lite import check
from .util import sha256_file, now_iso, hash_obj, canonical

ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
STYLE_KEYS = {"style", "palette", "color_grade", "colour_grade", "grade", "mood", "tone", "aesthetic", "look",
              "vibe", "composition", "composition_style", "typography", "font", "fonts", "branding", "brand",
              "narrative", "story", "script", "voice", "voiceover", "music", "music_choice", "lighting_style",
              "camera_style", "pacing", "reference", "reference_profile", "reference_profiles", "niche",
              "niche_id", "creative", "taste", "art_direction", "shot_list"}


class KnowledgeError(Exception):
    pass


class IsolationError(KnowledgeError):
    pass


class PromotionRejected(KnowledgeError):
    pass


def _parse_ref(ref):
    pid, _, v = ref.partition("@")
    if not ID.match(pid) or not v.lstrip("v").isdigit():
        raise KnowledgeError(f"bad profile reference '{ref}' (expected <profile_id>@v<N>)")
    return pid, int(v.lstrip("v"))


def evidence_artifact(root, item, where):
    """Port of evidence_gate_v060.artifact(): returns (path, problem)."""
    if not isinstance(item, dict):
        return None, f"{where}: missing evidence descriptor"
    rel, digest = item.get("path"), item.get("sha256")
    if not isinstance(rel, str) or not rel.strip() or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest.lower()):
        return None, f"{where}: requires real relative path and SHA-256"
    root = Path(root).resolve()
    dest = (root / rel).resolve()
    if not dest.is_relative_to(root) or not dest.is_file():
        return None, f"{where}: missing file or path outside evidence root"
    if dest.stat().st_size == 0:
        return None, f"{where}: evidence file empty"
    if sha256_file(dest) != digest.lower():
        return None, f"{where}: artifact digest mismatch"
    return dest, None


class KnowledgeBase:
    def __init__(self, root):
        self.root = Path(root)
        self.universal = self.root / "universal"
        self.niches = self.root / "niches"

    @classmethod
    def from_config(cls, cfg):
        return cls(cfg.p(cfg.raw.get("knowledge_root", "knowledge")))

    def init(self):
        for p in (self.universal / "mechanisms", self.universal / "promotions", self.niches):
            p.mkdir(parents=True, exist_ok=True)
        return self

    # ---------- scope 2: niche ----------
    def niche_dir(self, niche_id):
        if not ID.match(niche_id or ""):
            raise KnowledgeError(f"bad niche id '{niche_id}'")
        return self.niches / niche_id

    def create_niche(self, niche):
        errs = check(niche, "niche.v1.schema.json")
        if errs:
            raise KnowledgeError(f"niche invalid: {errs[:5]}")
        d = self.niche_dir(niche["niche_id"])
        (d / "references").mkdir(parents=True, exist_ok=True)
        p = d / "niche.json"
        if p.exists():
            raise KnowledgeError(f"niche {niche['niche_id']} already exists")
        p.write_text(json.dumps(niche, indent=1, sort_keys=True))
        return p

    def load_niche(self, niche_id):
        p = self.niche_dir(niche_id) / "niche.json"
        if not p.exists():
            raise KnowledgeError(f"niche '{niche_id}' not found in {self.niches}")
        n = json.loads(p.read_text())
        errs = check(n, "niche.v1.schema.json")
        if errs or n.get("niche_id") != niche_id:
            raise KnowledgeError(f"niche '{niche_id}' invalid: {errs[:5] or 'niche_id mismatch'}")
        return n

    # ---------- scope 3: reference profiles (immutable versions) ----------
    def profile_dir(self, niche_id, profile_id, version):
        if not ID.match(profile_id or ""):
            raise KnowledgeError(f"bad profile id '{profile_id}'")
        return self.niche_dir(niche_id) / "references" / profile_id / f"v{int(version)}"

    def versions(self, niche_id, profile_id):
        d = self.niche_dir(niche_id) / "references" / profile_id
        return sorted(int(p.name[1:]) for p in d.glob("v*") if p.name[1:].isdigit()) if d.exists() else []

    def write_profile(self, profile, artifacts_dir=None, media=None):
        """Write a new profile version. Refuses to touch an existing version; the next version
        must be max+1. Declared artifacts are copied from `artifacts_dir` and checked (path, sha256).
        The profile, its checksum and every artifact are made read-only."""
        if profile.get("artifacts") and artifacts_dir is None:
            raise KnowledgeError("reference profile declares artifacts; artifacts_dir is required to write it")
        errs = validate_profile(profile, artifact_root=artifacts_dir, media=media)
        if errs:
            raise KnowledgeError(f"reference profile invalid: {errs[:8]}")
        nid, pid, ver = profile["niche_id"], profile["profile_id"], profile["version"]
        self.load_niche(nid)
        have = self.versions(nid, pid)
        if ver in have:
            raise KnowledgeError(f"profile {pid}@v{ver} already exists and is immutable; write v{max(have)+1} instead")
        if ver != (max(have) + 1 if have else 1):
            raise KnowledgeError(f"profile {pid}: next version must be v{(max(have)+1) if have else 1}, got v{ver}")
        d = self.profile_dir(nid, pid, ver)
        d.parent.mkdir(parents=True, exist_ok=True)
        os.mkdir(d)                                   # atomic: fails if a concurrent writer won
        written = []
        for a in profile.get("artifacts", []):
            dst = d / a["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(artifacts_dir) / a["path"], dst)
            if sha256_file(dst) != a["sha256"]:
                raise KnowledgeError(f"artifact {a['id']} changed while copying")
            written.append(dst)
        body = json.dumps(profile, indent=1, sort_keys=True)
        (d / "profile.json").write_text(body)
        (d / "profile.sha256").write_text(sha256_file(d / "profile.json") + "\n")
        for f in written + [d / "profile.json", d / "profile.sha256"]:
            os.chmod(f, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        return d

    def load_profile(self, niche_id, ref):
        pid, ver = _parse_ref(ref)
        d = self.profile_dir(niche_id, pid, ver)
        p = d / "profile.json"
        if not p.exists():
            raise KnowledgeError(f"reference profile {ref} not found in niche '{niche_id}'")
        want = (d / "profile.sha256").read_text().strip() if (d / "profile.sha256").exists() else None
        if want != sha256_file(p):
            raise KnowledgeError(f"reference profile {ref} was modified after writing (checksum mismatch); "
                                 "profiles are immutable - write a new version")
        prof = json.loads(p.read_text())
        errs = validate_profile(prof, artifact_root=d)
        if errs or prof["niche_id"] != niche_id or prof["profile_id"] != pid or prof["version"] != ver:
            raise KnowledgeError(f"reference profile {ref} invalid or misplaced: {errs[:5]}")
        return prof

    # ---------- scope 1: universal (promotion with evidence) ----------
    def promote(self, record, evidence_root, verifier=None):
        """Accept only an evidenced technical mechanism. Creative/style/reference content is refused.
        Phase B (B2): every evidence item is verified against real records by `verifier`
        (uc.evidence.EvidenceVerifier): adapter registered at that version, test id passed in recorded
        test results for that adapter version, a capability record for adapter+version+recipe, and the
        artifact referenced by that test result. User authorization comes only from an approval record
        written by `uc approve --user-decision`; the free-text `approved_by` is never trusted.
        Without a verifier nothing is promoted."""
        errs = check(record, "promotion_record.v1.schema.json")
        problems = [f"schema: {e}" for e in errs]
        if verifier is None:
            problems.append("no evidence verifier: promotion needs recorded test results, the capability registry and "
                            "an approval record (use `uc promote --test-results ...`)")
        if record.get("kind") != "technical_mechanism":
            problems.append(f"only technical_mechanism can be promoted to universal (got {record.get('kind')!r})")
        bad = sorted(_style_keys(record.get("mechanism", {})))
        if bad:
            problems.append(f"creative/style keys are not promotable: {bad}")
        if record.get("source_scope", {}).get("reference_profile") is not None and bad:
            problems.append("reference-derived creative content stays in its niche")
        ev = record.get("evidence", [])
        if not ev:
            problems.append("evidence required (adapter + version + test id + scene/recipe + artifact)")
        for i, e in enumerate(ev):
            if e.get("evidence_level") not in ("measured", "observed"):
                problems.append(f"evidence[{i}]: level must be measured or observed")
            _, prob = evidence_artifact(evidence_root, e.get("artifact"), f"evidence[{i}].artifact")
            if prob:
                problems.append(prob)
        if verifier is not None and not errs:
            problems += verifier.verify_promotion(record)
        if problems:
            raise PromotionRejected("; ".join(problems))
        mid = record["mechanism_id"]
        self.init()
        mp = self.universal / "mechanisms" / f"{mid}.json"
        if mp.exists():
            raise PromotionRejected(f"mechanism {mid} already promoted (write a new id/version)")
        entry = {"schema": "uc.universal_mechanism/1", "mechanism_id": mid, "description": record["description"],
                 "mechanism": record["mechanism"], "capability_ids": record.get("capability_ids", []),
                 "evidence": ev, "promoted_at": now_iso(), "promotion_sha": hash_obj(record),
                 "approval_id": record.get("approval_id")}
        errs = check(entry, "universal_mechanism.v1.schema.json")
        if errs:
            raise PromotionRejected(f"universal entry invalid: {errs[:5]}")
        mp.write_text(json.dumps(entry, indent=1, sort_keys=True))
        (self.universal / "promotions" / f"{mid}.json").write_text(json.dumps(record, indent=1, sort_keys=True))
        return mp

    def universal_mechanisms(self):
        d = self.universal / "mechanisms"
        return {p.stem: json.loads(p.read_text()) for p in sorted(d.glob("*.json"))} if d.exists() else {}


def _style_keys(obj, prefix=""):
    found = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in STYLE_KEYS:
                found.add(prefix + k)
            found |= _style_keys(v, prefix + k + ".")
    elif isinstance(obj, list):
        for v in obj:
            found |= _style_keys(v, prefix)
    return found


OBS_SECTIONS = ("motion_articulation", "camera", "lighting_materials", "geometry_composition",
                "physics_interactions", "timing_transitions_pacing", "typography_design", "narration_sound_music")


SOURCE_KINDS_NEED_ARTIFACT = {"measurement", "file", "transcript", "artifact"}
CONSTRAINT_KINDS = {"audio_track", "output_fps", "output_aspect", "min_duration_s", "shot_count_min"}


def _probe_duration(media):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(media)],
                       capture_output=True, text=True)
    return float(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def validate_profile(p, artifact_root=None, media=None):
    """Schema + rules the schema subset cannot express (Phase B, B3):
    - unique shot ids, unique observation/requirement ids, unique artifact ids;
    - shot and keyframe times inside the source duration, frames inside the frame count, shots ordered;
    - every source pointer resolves: shot -> existing shot id; frame -> frame index in range and, when it names
      an artifact, a frame that artifact contains; time/audio ranges inside the duration; measurement/file/
      transcript/artifact -> a declared artifact (that exists with a matching sha256 when artifact_root is given);
    - evidence levels are honest: measured = value + method + a measurement-artifact pointer; observed = a frame
      or contact-sheet pointer; inferred = at least one source; unknown = no claim;
    - requirements: reference_shots exist; candidate techniques address existing ids.
    `media` (optional): the analysed file; its probed duration must cover source.start_s + duration_s."""
    errs = check(p, "reference_profile.v1.schema.json")
    if errs:
        return errs
    src = p["source"]
    dur = src.get("duration_s"); fps = src.get("fps")
    nframes = src.get("frame_count")
    if nframes is None and dur is not None and fps:
        nframes = int(math.floor(dur * fps + 1e-6))
    tol = (1.0 / fps if fps else 0.0) + 1e-3
    shots = p["frame_shot_evidence"]["shots"]
    shot_ids = [s["id"] for s in shots]
    for d in sorted({x for x in shot_ids if shot_ids.count(x) > 1}):
        errs.append(f"duplicate shot id {d}")
    arts = {}
    for a in p.get("artifacts", []):
        if a["id"] in arts:
            errs.append(f"duplicate artifact id {a['id']}")
        arts[a["id"]] = a
        rel = Path(a["path"])
        if rel.is_absolute() or ".." in rel.parts:
            errs.append(f"artifact {a['id']}: path must be relative inside the profile")
        elif artifact_root is not None:
            f = Path(artifact_root) / rel
            if not f.is_file():
                errs.append(f"artifact {a['id']}: file missing ({a['path']})")
            elif sha256_file(f) != a["sha256"]:
                errs.append(f"artifact {a['id']}: sha256 mismatch")
        if a.get("frames") and nframes is not None and any(fr >= nframes for fr in a["frames"]):
            errs.append(f"artifact {a['id']}: frames outside the source frame count {nframes}")
    if dur is None and (shots or p["frame_shot_evidence"]["keyframes"]):
        errs.append("source.duration_s is required when shots or keyframes carry timestamps")
    if media is not None:
        pd = _probe_duration(media)
        need = (src.get("start_s") or 0) + (dur or 0)
        if pd is None:
            errs.append(f"source media could not be probed: {media}")
        elif need > pd + tol:
            errs.append(f"profile covers {need:.3f}s but the probed media lasts {pd:.3f}s")
        if src.get("sha256") and sha256_file(media) != src["sha256"]:
            errs.append("source media sha256 differs from source.sha256")
    last_end = None
    for i, s in enumerate(shots):
        w = f"shots[{i}] {s['id']}"
        if s["t_end_s"] <= s["t_start_s"]:
            errs.append(f"{w}: t_end_s must be > t_start_s")
        if dur is not None and s["t_end_s"] > dur + tol:
            errs.append(f"{w}: t_end_s {s['t_end_s']} beyond source duration {dur}")
        if dur is not None and s["t_start_s"] > dur:
            errs.append(f"{w}: t_start_s beyond source duration")
        if last_end is not None and s["t_start_s"] < last_end - tol:
            errs.append(f"{w}: overlaps or precedes the previous shot")
        last_end = s["t_end_s"]
        fs, fe = s.get("frame_start"), s.get("frame_end")
        if fs is not None and fe is not None and fe < fs:
            errs.append(f"{w}: frame_end < frame_start")
        for fr in (fs, fe):
            if fr is not None and nframes is not None and not (0 <= fr < nframes):
                errs.append(f"{w}: frame {fr} outside 0..{nframes - 1}")
    for i, k in enumerate(p["frame_shot_evidence"]["keyframes"]):
        if dur is not None and k["t_s"] > dur + tol:
            errs.append(f"keyframes[{i}]: t_s beyond source duration")
        if k.get("frame") is not None and nframes is not None and not (0 <= k["frame"] < nframes):
            errs.append(f"keyframes[{i}]: frame outside the frame count")
        errs += _source_rules(k["source"], f"keyframes[{i}].source", shot_ids, arts, dur, nframes, tol)

    def obs_rules(o, where):
        e = []
        lvl, srcs = o["evidence_level"], o.get("sources", [])
        for j, sp in enumerate(srcs):
            e += _source_rules(sp, f"{where}.sources[{j}]", shot_ids, arts, dur, nframes, tol)
        if lvl != "unknown" and not srcs:
            e.append(f"{where}: evidence_level {lvl} needs at least one source pointer")
        if lvl == "measured":
            if "value" not in o or not o.get("method"):
                e.append(f"{where}: measured observation needs value and method")
            if not any(sp["kind"] == "measurement" and arts.get(sp["ref"], {}).get("kind") in ("measurement", "runtime") for sp in srcs):
                e.append(f"{where}: measured needs a pointer to a measurement artifact (kind 'measurement')")
        if lvl == "observed":
            if not any(sp["kind"] == "frame" or (sp["kind"] in ("artifact", "file") and arts.get(sp["ref"], {}).get("kind") in
                                                  ("contact_sheet", "frame_sequence", "frame")) for sp in srcs):
                e.append(f"{where}: observed needs a frame or contact-sheet pointer")
        return e

    seen = {}
    def note_id(i, where):
        if i in seen:
            errs.append(f"duplicate observation id {i} ({seen[i]} and {where})")
        seen.setdefault(i, where)
    for sec in OBS_SECTIONS:
        for i, o in enumerate(p[sec]):
            note_id(o["id"], f"{sec}[{i}]"); errs.extend(obs_rules(o, f"{sec}[{i}]"))
    for i, s in enumerate(shots):
        for j, o in enumerate(s.get("observations", [])):
            note_id(o["id"], f"shots[{i}].observations[{j}]")
            errs.extend(obs_rules(o, f"frame_shot_evidence.shots[{i}].observations[{j}]"))
    for i, r in enumerate(p["mandatory_production_requirements"]):
        w = f"mandatory_production_requirements[{i}]"
        note_id(r["id"], w); errs.extend(obs_rules(r, w))
        for sid in r.get("reference_shots", []):
            if sid not in shot_ids:
                errs.append(f"{w}: reference_shots names unknown shot {sid}")
        if r.get("scope") == "shot" and not r.get("reference_shots"):
            errs.append(f"{w}: scope 'shot' needs reference_shots")
    for i, c in enumerate(p["candidate_techniques_tools"]):
        bad = [x for x in c["addresses"] if x not in seen]
        if bad:
            errs.append(f"candidate_techniques_tools[{i}]: addresses unknown ids {bad}")
    return errs


def _source_rules(sp, where, shot_ids, arts, dur, nframes, tol):
    e = []
    k = sp["kind"]
    if k == "shot" and sp["ref"] not in shot_ids:
        e.append(f"{where}: shot '{sp['ref']}' does not exist")
    if k in SOURCE_KINDS_NEED_ARTIFACT and sp["ref"] not in arts:
        e.append(f"{where}: {k} pointer '{sp['ref']}' is not a declared artifact")
    if k == "frame":
        if sp.get("frame") is None:
            e.append(f"{where}: frame pointer needs a frame index")
        else:
            if nframes is not None and not (0 <= sp["frame"] < nframes):
                e.append(f"{where}: frame {sp['frame']} outside 0..{nframes - 1}")
            a = arts.get(sp["ref"])
            if a is not None and a.get("frames") is not None and sp["frame"] not in a["frames"]:
                e.append(f"{where}: artifact {sp['ref']} does not contain frame {sp['frame']}")
            if a is None and sp["ref"] != "source":
                e.append(f"{where}: frame pointer ref must be 'source' or a declared artifact id")
    if k in ("time_range", "audio_range") or "t_start_s" in sp or "t_end_s" in sp:
        a0, a1 = sp.get("t_start_s"), sp.get("t_end_s")
        if k in ("time_range", "audio_range") and (a0 is None or a1 is None):
            e.append(f"{where}: {k} needs t_start_s and t_end_s")
        if a0 is not None and a1 is not None and a1 < a0:
            e.append(f"{where}: t_end_s < t_start_s")
        for t in (a0, a1):
            if t is not None and dur is not None and t > dur + tol:
                e.append(f"{where}: time {t} beyond source duration {dur}")
    return e


class ProjectContext:
    """What a project may read: its niche and its declared profile(s). Nothing else."""
    def __init__(self, kb, manifest_dict, project_dir):
        self.kb = kb
        m = manifest_dict
        self.niche_id = m.get("niche_id")
        ref = m.get("reference_profile")
        if not self.niche_id or not ref:
            raise KnowledgeError("project must declare niche_id and reference_profile")
        refs = [ref] + [r for r in m.get("reference_profiles", []) if r != ref]
        self.combination = None
        if len(refs) > 1:
            self.combination = validate_combination(m.get("user_combination"), refs, self.niche_id)
        self.niche = kb.load_niche(self.niche_id)
        self.allowed = {}
        for r in refs:
            nid = self.niche_id
            if self.combination and r in self.combination.get("cross_niche", {}):
                nid = self.combination["cross_niche"][r]
            self.allowed[r] = (nid, kb.load_profile(nid, r))
        self.primary_ref = ref
        self.creative_dir = Path(project_dir) / "creative"
        self._check_creative(m)

    def _check_creative(self, m):
        """Scope 4: decisions may cite only the declared niche/profile and its own observation ids."""
        f = self.creative_dir / "decisions.json"
        if not f.exists():
            return
        d = json.loads(f.read_text())
        errs = check(d, "project_creative.v1.schema.json")
        if errs:
            raise KnowledgeError(f"creative/decisions.json invalid: {errs[:5]}")
        if d["niche_id"] != self.niche_id or d["reference_profile"] not in self.allowed or d["project_id"] != m.get("project_id"):
            raise IsolationError("creative/decisions.json refers to a niche/profile/project this project is not bound to")
        ids = set()
        for _, p in self.allowed.values():
            for sec in OBS_SECTIONS:
                ids |= {o["id"] for o in p[sec]}
            ids |= {r["id"] for r in p["mandatory_production_requirements"]}
        for dec in d["decisions"]:
            bad = [x for x in dec.get("based_on", []) if x not in ids]
            if bad:
                raise IsolationError(f"decision {dec['id']} cites ids outside the declared profile(s): {bad}")

    @property
    def profile(self):
        return self.allowed[self.primary_ref][1]

    def get_niche(self, niche_id):
        if niche_id != self.niche_id:
            raise IsolationError(f"project is bound to niche '{self.niche_id}'; access to niche '{niche_id}' refused")
        return self.niche

    def get_profile(self, ref, niche_id=None):
        nid = niche_id or self.niche_id
        if ref not in self.allowed or self.allowed[ref][0] != nid:
            raise IsolationError(f"project may read only {sorted(self.allowed)} (niche '{self.niche_id}'); "
                                 f"access to {nid}/{ref} refused")
        return self.allowed[ref][1]

    def profiles(self):
        """Declared profiles, kept separate (never merged)."""
        return {r: p for r, (_, p) in self.allowed.items()}

    def merged_view(self):
        if not self.combination:
            raise IsolationError("profiles are never merged without an explicit user_combination record")
        return merge_profiles([p for _, p in self.allowed.values()], self.combination)

    def ensure_creative_dir(self):
        self.creative_dir.mkdir(parents=True, exist_ok=True)
        return self.creative_dir


def validate_combination(rec, refs, niche_id):
    if not isinstance(rec, dict):
        raise IsolationError("more than one reference profile requires an explicit user_combination record")
    errs = check(rec, "user_combination.v1.schema.json")
    if errs:
        raise IsolationError(f"user_combination invalid: {errs[:5]}")
    if sorted(rec["profiles"]) != sorted(refs):
        raise IsolationError(f"user_combination lists {sorted(rec['profiles'])}, project declares {sorted(refs)}")
    if rec["niche_id"] != niche_id:
        raise IsolationError("user_combination niche differs from the project niche")
    return rec


def merge_profiles(profiles, combination):
    """Explicit, provenance-preserving combination: every item keeps the profile it came from."""
    if not combination or combination.get("requested_by") != "user":
        raise IsolationError("merge refused: no explicit user_combination record")
    out = {"schema": "uc.combined_view/1", "combination": combination, "sections": {}}
    for p in profiles:
        src = f"{p['profile_id']}@v{p['version']}"
        for sec in OBS_SECTIONS + ("mandatory_production_requirements", "candidate_techniques_tools", "unknowns_unsupported"):
            for item in p[sec]:
                out["sections"].setdefault(sec, []).append({**item, "from_profile": src})
    return out


def load_context(cfg, manifest):
    return ProjectContext(KnowledgeBase.from_config(cfg), manifest.m, manifest.dir)
