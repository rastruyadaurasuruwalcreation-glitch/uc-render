"""SYNTHETIC test data for the Phase B knowledge scopes. No real reference, no real niche.
Usage: python synthetic.py <knowledge_root>   (writes niche 'synthetic-test' with profile 'synthetic-ref@v1')"""
import sys
from pathlib import Path


def niche(niche_id="synthetic-test"):
    return {"schema": "uc.niche/1", "niche_id": niche_id, "title": f"SYNTHETIC test niche {niche_id}",
            "created": "2026-12-10", "synthetic": True, "description": "test data only",
            "creative_knowledge": {"note": "synthetic"}}


def obs(i, statement, level="observed", value=None):
    """Synthetic items carry no measurement artifacts, so they use only 'observed' (frame pointer into the
    synthetic source), 'inferred' (time range) or 'unknown'. Phase B B3 refuses 'measured' without a
    measurement artifact; the analyzer's packaged example profile exercises measured items."""
    src = {"observed": [{"kind": "frame", "ref": "source", "frame": 0}],
           "inferred": [{"kind": "time_range", "ref": "synthetic", "t_start_s": 0.0, "t_end_s": 1.0}], "unknown": []}[level]
    o = {"id": i, "statement": statement, "evidence_level": level, "sources": src}
    if value is not None:
        o["value"] = value
    return o


def profile(niche_id="synthetic-test", profile_id="synthetic-ref", version=1, tag="A"):
    return {
        "schema": "uc.reference_profile/1", "profile_id": profile_id, "niche_id": niche_id, "version": version,
        "created": "2026-12-10", "supersedes": None if version == 1 else f"{profile_id}@v{version-1}", "synthetic": True,
        "disclaimer": "profile documents a reference; it does not prove reproduction",
        "source": {"kind": "synthetic", "label": f"synthetic generator {tag}", "duration_s": 4.5, "fps": 30, "width": 640, "height": 360, "frame_count": 135},
        "frame_shot_evidence": {"shots": [{"id": "S1", "t_start_s": 0.0, "t_end_s": 2.0, "observations": [obs("s1o1", f"synthetic shot {tag}")]}],
                                "keyframes": [{"t_s": 0.0, "frame": 0, "source": {"kind": "frame", "ref": "source", "frame": 0}}]},
        "motion_articulation": [obs("mo1", f"orbit speed {tag}", "inferred", 0.05)],
        "camera": [obs("ca1", "slow orbit", "observed")],
        "lighting_materials": [obs("li1", "single key light", "inferred")],
        "geometry_composition": [obs("ge1", "centered plinth", "observed")],
        "physics_interactions": [obs("ph1", "none known", "unknown")],
        "timing_transitions_pacing": [obs("ti1", "hard cut at 2 s", "inferred", 2.0)],
        "typography_design": [],
        "narration_sound_music": [obs("na1", "no narration", "observed")],
        "mandatory_production_requirements": [{"id": "req1", "statement": "3D orbit render required", "mandatory": True,
                                               "evidence_level": "observed", "sources": [{"kind": "shot", "ref": "S1"}, {"kind": "frame", "ref": "source", "frame": 0}],
                                               "required_capabilities": ["webgl3d"]}],
        "confidence": {"overall": 0.5, "basis": "synthetic"},
        "candidate_techniques_tools": [{"technique": "threejs orbit fixture", "tool": "threejs", "addresses": ["req1"],
                                        "capability_ids": ["webgl3d"], "demonstrated": True, "evidence_level": "measured"}],
        "unknowns_unsupported": [{"item": "physics", "kind": "unknown", "reason": "synthetic"}]}


def install(root, niche_id="synthetic-test", profile_id="synthetic-ref"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from uc.knowledge import KnowledgeBase
    kb = KnowledgeBase(root).init()
    if not (kb.niche_dir(niche_id) / "niche.json").exists():
        kb.create_niche(niche(niche_id))
    if 1 not in kb.versions(niche_id, profile_id):
        kb.write_profile(profile(niche_id, profile_id, 1))
    return kb


if __name__ == "__main__":
    install(sys.argv[1])
