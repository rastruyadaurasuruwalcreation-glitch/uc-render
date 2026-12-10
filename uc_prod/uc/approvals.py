"""User-decision records (Phase B, B2).

Creative approval and user authorization are never inferred from a string in a record (such as a
promotion's `approved_by`). They exist only as approval records written by the CLI:

    uc approve --kind promotion|creative_acceptance|requirement_waiver|execution_plan --subject ID --statement TEXT --user-decision

`--user-decision` is the explicit flag: whoever runs the command states that the decision is the user's own.
Records live in <knowledge_root>/approvals/<approval_id>.json (write-once, read-only) and are chained in
approvals/log.jsonl (each entry = sha256 of the record + sha256(previous chain + record sha)). A file that
was hand-written, edited or removed from the log fails `load()`.

Limit (documented): this is an audit trail on a machine the user controls, not cryptographic proof. A
person or agent with write access could run the CLI without the user's decision; the agent rule is to run
`uc approve` only after the user said so in their own words, and to quote them in --statement."""
import json, os, platform, stat
from pathlib import Path
from .jsonschema_lite import check
from .util import sha256_file, now_iso, new_id, hash_obj
from . import __version__

KINDS = ("promotion", "creative_acceptance", "requirement_waiver", "execution_plan")
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["schema", "approval_id", "kind", "subject", "statement", "decided_by", "provenance", "created"],
    "properties": {
        "schema": {"const": "uc.approval/1"}, "approval_id": {"type": "string", "pattern": "^ap_[0-9a-f]{16,}$"},
        "kind": {"enum": list(KINDS)}, "subject": {"type": "string", "minLength": 1},
        "project_id": {"type": ["string", "null"]}, "niche_id": {"type": ["string", "null"]},
        "reference_profile": {"type": ["string", "null"]},
        "statement": {"type": "string", "minLength": 3}, "decided_by": {"const": "user"}, "created": {"type": "string"},
        "context": {"type": "object"},
        "provenance": {"type": "object", "additionalProperties": False,
                       "required": ["written_by", "flag", "uc_version", "host"],
                       "properties": {"written_by": {"const": "uc approve"}, "flag": {"const": "--user-decision"},
                                      "uc_version": {"type": "string"}, "host": {"type": "string"}}}}}


class ApprovalError(Exception):
    pass


class Approvals:
    def __init__(self, root):
        self.dir = Path(root) / "approvals"
        self.log = self.dir / "log.jsonl"

    @classmethod
    def from_config(cls, cfg):
        return cls(cfg.p(cfg.raw.get("knowledge_root", "knowledge")))

    def _entries(self):
        if not self.log.exists():
            return []
        out, prev = [], "0" * 64
        for n, line in enumerate(self.log.read_text().splitlines()):
            e = json.loads(line)
            if e.get("prev") != prev or e.get("chain") != hash_obj({"prev": prev, "record_sha": e.get("record_sha")}):
                raise ApprovalError(f"approval log chain broken at line {n + 1}")
            prev = e["chain"]; out.append(e)
        return out

    def write(self, kind, subject, statement, user_decision, project_id=None, niche_id=None, reference_profile=None, context=None):
        if user_decision is not True:
            raise ApprovalError("refused: an approval needs the explicit --user-decision flag (the user's own decision)")
        if kind not in KINDS:
            raise ApprovalError(f"unknown approval kind {kind}")
        entries = self._entries()
        aid = "ap_" + hash_obj([now_iso(), new_id(), kind, subject])[:20]
        rec = {"schema": "uc.approval/1", "approval_id": aid, "kind": kind, "subject": subject, "statement": statement,
               "decided_by": "user", "created": now_iso(), "project_id": project_id, "niche_id": niche_id,
               "reference_profile": reference_profile, "context": context or {},
               "provenance": {"written_by": "uc approve", "flag": "--user-decision", "uc_version": __version__, "host": platform.node()}}
        errs = check(rec, SCHEMA)
        if errs:
            raise ApprovalError(f"approval invalid: {errs[:5]}")
        self.dir.mkdir(parents=True, exist_ok=True)
        p = self.dir / f"{aid}.json"
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(rec, indent=1, sort_keys=True))
        prev = entries[-1]["chain"] if entries else "0" * 64
        rs = sha256_file(p)
        with open(self.log, "a") as f:
            f.write(json.dumps({"approval_id": aid, "record_sha": rs, "prev": prev,
                                "chain": hash_obj({"prev": prev, "record_sha": rs})}) + "\n")
        return rec

    def load(self, aid, kind=None, subject=None, project_id=None):
        p = self.dir / f"{aid}.json"
        if not p.exists():
            raise ApprovalError(f"approval {aid} not found")
        ent = [e for e in self._entries() if e["approval_id"] == aid]
        if not ent:
            raise ApprovalError(f"approval {aid} is not in the approval log (not written by `uc approve`)")
        if sha256_file(p) != ent[-1]["record_sha"]:
            raise ApprovalError(f"approval {aid} was modified after it was written")
        rec = json.loads(p.read_text())
        errs = check(rec, SCHEMA)
        if errs or rec["approval_id"] != aid:
            raise ApprovalError(f"approval {aid} invalid: {errs[:5]}")
        if kind and rec["kind"] != kind:
            raise ApprovalError(f"approval {aid} is a {rec['kind']} approval, not {kind}")
        if subject and rec["subject"] != subject:
            raise ApprovalError(f"approval {aid} is for subject {rec['subject']!r}, not {subject!r}")
        if project_id and rec.get("project_id") != project_id:
            raise ApprovalError(f"approval {aid} is for project {rec.get('project_id')!r}, not {project_id!r}")
        return rec
