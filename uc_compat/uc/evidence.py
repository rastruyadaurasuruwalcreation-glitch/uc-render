"""Promotion evidence verification against real records (Phase B, B2).

A promotion evidence item {adapter, adapter_version, test_id, scene_or_recipe, evidence_level, artifact} is
accepted only when ALL of these hold:
  1. the adapter is registered (built-in or configured plugin) and its implementation version equals adapter_version;
  2. recorded test results (uc.test_results/1, written by tests/run_tests.py --out) contain test_id with pass=true,
     and those results were recorded with that adapter at that version (results.impl_versions);
  3. a capability-registry evidence record exists for adapter + adapter_version + scene_or_recipe
     (and covers every capability id the promotion claims);
  4. the artifact (path + sha256 inside the evidence root, checked by knowledge.evidence_artifact) is referenced
     by that test result's recorded artifacts (same sha256).
  5. (Phase B2) that passing result NAMES what it demonstrates: its `demonstrates` list contains
     {capability, adapter, adapter_version, recipe} for every claimed capability with this adapter/version/recipe.
     A test id that passed but demonstrated something else (another adapter, recipe or capability) is refused.
The same rule (confirmed()) gates production eligibility in uc/production.py.
And the promotion must cite an approval record (kind 'promotion', subject = mechanism_id) written by
`uc approve --user-decision`. The free-text `approved_by` is ignored."""
import json
from pathlib import Path
from .capabilities import Registry
from . import adapters as A
from .approvals import Approvals, ApprovalError
from .jsonschema_lite import check

RESULTS_SCHEMA = {"type": "object", "required": ["schema", "impl_versions", "results"],
                  "properties": {"schema": {"const": "uc.test_results/1"}, "impl_versions": {"type": "object"},
                                 "results": {"type": "object"}}}


def load_results(paths):
    docs, errors = [], []
    for p in paths:
        try:
            d = json.loads(Path(p).read_text())
            errs = check(d, RESULTS_SCHEMA)
            if errs:
                errors.append(f"test results {p}: not uc.test_results/1 ({errs[:2]})")
            else:
                docs.append(d)
        except (OSError, ValueError) as e:
            errors.append(f"test results {p}: {e}")
    if not paths:
        errors.append("no recorded test results configured")
    return docs, errors


def _hits(docs, test_id):
    for d in docs:
        for name, r in d["results"].items():
            if name == test_id or name.split("_")[0] == test_id:
                yield d, name, r


def names(result, capability, adapter, version, recipe):
    return any(x.get("capability") == capability and x.get("adapter") == adapter and x.get("adapter_version") == version
               and x.get("recipe") == recipe for x in (result.get("demonstrates") or []))


def confirmed(docs, rec):
    """Capability-registry evidence record -> True when a passing recorded result of its test id, recorded with that
    adapter version, names the record's capability/adapter/version/recipe."""
    return any(r.get("pass") is True and d["impl_versions"].get(rec["adapter"]) == rec["adapter_version"]
               and names(r, rec["capability"], rec["adapter"], rec["adapter_version"], rec["scene_or_recipe"])
               for d, _, r in _hits(docs, rec["test_id"]))


class EvidenceVerifier:
    def __init__(self, cfg, test_results=(), approvals=None):
        self.cfg = cfg
        self.registry = Registry(cfg)
        A._load_plugins(cfg)
        self.adapters = {n: k.version for n, k in A.REGISTRY.items()}
        self.docs, self.load_errors = [], []
        for p in test_results:
            try:
                d = json.loads(Path(p).read_text())
                errs = check(d, RESULTS_SCHEMA)
                if errs:
                    self.load_errors.append(f"test results {p}: not uc.test_results/1 ({errs[:2]})")
                else:
                    self.docs.append(d)
            except (OSError, ValueError) as e:
                self.load_errors.append(f"test results {p}: {e}")
        self.approvals = approvals or Approvals.from_config(cfg)

    def _result(self, test_id):
        for d in self.docs:
            for name, r in d["results"].items():
                if name == test_id or name.split("_")[0] == test_id:
                    yield d, name, r

    def verify_promotion(self, record):
        problems = list(self.load_errors)
        if not self.docs:
            problems.append("no recorded test results given (uc.test_results/1)")
        aid = record.get("approval_id")
        try:
            self.approvals.load(aid, kind="promotion", subject=record.get("mechanism_id"))
        except ApprovalError as e:
            problems.append(f"user authorization: {e}")
        claimed = set(record.get("capability_ids", []))
        for i, e in enumerate(record.get("evidence", [])):
            w = f"evidence[{i}]"
            ad, ver, tid, rec = e.get("adapter"), e.get("adapter_version"), e.get("test_id"), e.get("scene_or_recipe")
            if ad not in self.adapters:
                problems.append(f"{w}: adapter {ad!r} is not registered (known: {sorted(self.adapters)})")
            elif self.adapters[ad] != ver:
                problems.append(f"{w}: adapter {ad} is registered at version {self.adapters[ad]}, not {ver!r}")
            hits = list(self._result(tid))
            good = [(d, n, r) for d, n, r in hits if r.get("pass") is True and d["impl_versions"].get(ad) == ver]
            if not hits:
                problems.append(f"{w}: test {tid!r} does not exist in the recorded test results")
            elif not good:
                problems.append(f"{w}: test {tid!r} has no passing result recorded with adapter {ad} {ver}")
            caps = [c for c in self.registry.evidence if c["adapter"] == ad and c["adapter_version"] == ver
                    and c["scene_or_recipe"] == rec and c.get("evidence_level") in ("measured", "observed")]
            if good:
                if claimed:
                    undemo = sorted(c for c in claimed if not any(names(r, c, ad, ver, rec) for _, _, r in good))
                else:
                    undemo = [] if any(x.get("adapter") == ad and x.get("adapter_version") == ver and x.get("recipe") == rec
                                       for _, _, r in good for x in (r.get("demonstrates") or [])) else ["(anything)"]
                if undemo:
                    problems.append(f"{w}: recorded result of {tid} does not name {undemo} for {ad} {ver} recipe {rec!r} "
                                    f"in its `demonstrates` (the test does not demonstrate the claim)")
            if not caps:
                problems.append(f"{w}: no capability record for {ad} {ver} recipe {rec!r}")
            elif claimed - {c["capability"] for c in caps}:
                problems.append(f"{w}: capability ids {sorted(claimed - {c['capability'] for c in caps})} have no record for {ad} {ver} {rec!r}")
            sha = (e.get("artifact") or {}).get("sha256", "").lower()
            if good and not any(sha == a.get("sha256") for _, _, r in good for a in r.get("artifacts", [])):
                problems.append(f"{w}: artifact {sha[:12]}... is not referenced by the recorded result of {tid}")
        return problems
