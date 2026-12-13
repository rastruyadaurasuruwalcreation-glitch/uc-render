"""Capability registry and evidence (Phase A.1).

- engine_capabilities: what an adapter could do in theory (class attribute). NEVER used for eligibility.
- demonstrated capabilities: capabilities with an evidence record that matches the adapter id,
  the adapter implementation version, and the scene/recipe id (and the scene checksum when the
  record pins one). Only these satisfy a shot's mandatory `requires`.
- a profile may NARROW (`restrict_to`), or CLAIM (`provides`) only capabilities that are listed
  in the registry and evidenced for that adapter+version+recipe. Unknown or unevidenced claims refuse.

Registries: the package registry (registry/capability_registry.json) plus machine-local
registries named in the config (`capability_registries`), e.g. for plugins after their own
evidence tests. A project manifest can never add evidence."""
import json
from pathlib import Path
from .util import sha256_text, tree_sha
from .jsonschema_lite import check

PACKAGE_REGISTRY = Path(__file__).resolve().parents[1] / "registry" / "capability_registry.json"
COUNTING_LEVELS = {"measured", "observed"}


class CapabilityError(Exception):
    pass


class Registry:
    def __init__(self, cfg):
        self.caps, self.evidence, self.sources = {}, [], []
        paths = [PACKAGE_REGISTRY] + [cfg.p(p) for p in cfg.raw.get("capability_registries", [])]
        for p in paths:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
            errs = check(data, "capability_registry.v1.schema.json")
            if errs:
                raise CapabilityError(f"capability registry {p} invalid: {errs[:5]}")
            self.caps.update(data.get("capabilities", {}))
            self.evidence += data.get("evidence", [])
            self.sources.append(str(p))

    def recipe_of(self, adapter, profile):
        return profile.get("recipe") or getattr(adapter, "default_recipe", None) or f"{adapter.name}:default"

    def _matches(self, rec, adapter, profile, manifest):
        if rec["adapter"] != adapter.name or rec["adapter_version"] != adapter.version:
            return False
        if rec["scene_or_recipe"] != self.recipe_of(adapter, profile):
            return False
        if rec.get("evidence_level") not in COUNTING_LEVELS:
            return False
        if rec.get("scene_sha256"):
            scene = profile.get("scene")
            if not scene:
                return False
            try:
                if sha256_text(manifest.resolve(scene)) != rec["scene_sha256"]:
                    return False
            except OSError:
                return False
        if rec.get("scene_tree_sha256"):     # pins the scene's whole folder (imported modules, assets), not only its html
            scene = profile.get("scene")
            try:
                if not scene or tree_sha(manifest.resolve(scene).parent) != rec["scene_tree_sha256"]:
                    return False
            except OSError:
                return False
        return True

    @staticmethod
    def limit_reasons(rec, manifest, shot):
        """Why a record's demonstrated limits do not cover this shot ([] = covered). Undeclared shot facts fail closed."""
        lim, out, why = rec.get("limits") or {}, manifest.output, []
        if "max_width" in lim and out["width"] > lim["max_width"] or "max_height" in lim and out["height"] > lim["max_height"]:
            why.append(f"output {out['width']}x{out['height']} exceeds demonstrated {lim.get('max_width')}x{lim.get('max_height')}")
        if "max_fps" in lim and out["fps"] > lim["max_fps"]:
            why.append(f"fps {out['fps']} exceeds demonstrated {lim['max_fps']}")
        if "max_motion_w_per_frame" in lim:
            mv = (shot or {}).get("motion_w_per_frame")
            if mv is None or mv > lim["max_motion_w_per_frame"]:
                why.append(f"shot motion {mv} W/frame not within demonstrated {lim['max_motion_w_per_frame']} (undeclared = refused)")
        if lim.get("excludes_features"):
            feats = (shot or {}).get("features")
            bad = sorted(set(feats or []) & set(lim["excludes_features"])) if feats is not None else ["<features undeclared>"]
            if bad:
                why.append(f"shot features {bad} are outside the demonstrated scope")
        return why

    def demonstrated(self, adapter, profile, manifest, shot=None):
        """{capability: [evidence records]} demonstrated for this adapter+version+recipe(+scene), within each record's limits."""
        out = {}
        for rec in self.evidence:
            if self._matches(rec, adapter, profile, manifest) and not self.limit_reasons(rec, manifest, shot):
                out.setdefault(rec["capability"], []).append(rec)
        return out

    def limit_report(self, adapter, profile, manifest, shot, caps):
        """For capabilities in caps: why evidence that matches this adapter/recipe does not cover the shot."""
        return [f"{r['capability']} ({r['test_id']}): {w}" for r in self.evidence if r["capability"] in caps
                and self._matches(r, adapter, profile, manifest) for w in self.limit_reasons(r, manifest, shot)]

    def cost(self, adapter, profile, manifest, shot=None):
        """Measured seconds/frame for this profile (max over its matching records that carry one), or None if unmeasured."""
        v = [r["s_per_frame"] for recs in self.demonstrated(adapter, profile, manifest, shot).values() for r in recs if "s_per_frame" in r]
        return max(v) if v else None

    def effective(self, adapter, profile, manifest, shot=None):
        """Returns (capabilities usable for eligibility, errors). Errors refuse the profile."""
        errors = []
        demo = self.demonstrated(adapter, profile, manifest, shot)
        for c in profile.get("provides", []):
            if c not in self.caps:
                errors.append(f"unknown capability declared in profile: {c} (not in any capability registry)")
            elif c not in demo:
                errors.append(f"unevidenced capability declaration: {c} has no evidence record for adapter "
                              f"{adapter.name} {adapter.version} recipe {self.recipe_of(adapter, profile)}")
        caps = set(demo)
        if "restrict_to" in profile:
            for c in profile["restrict_to"]:
                if c not in self.caps:
                    errors.append(f"unknown capability in restrict_to: {c}")
            caps &= set(profile["restrict_to"])
        return caps, errors
