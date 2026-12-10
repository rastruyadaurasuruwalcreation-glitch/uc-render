"""Optional GitHub Actions backend. PREPARES files only. It never creates repositories,
requests credentials, or triggers workflows; that needs separate user authorization.
- submit(): writes a matrix (task batches) the workflow template consumes.
- collect(): imports downloaded artifact folders, but only after every integrity check passes;
  anything else is moved to quarantine with a reason and never published."""
import json, re, shutil
from pathlib import Path
from .base import Backend
from ..util import read_json, new_id, sha256_file, content_hash, hash_obj, now_iso
from ..jsonschema_lite import check
from .. import media
from .. import CONTRACT_VERSIONS
from ..store import OK_STATES

TASK_ID = re.compile(r"^r_[0-9a-f]{24}$")


class GitHubBackend(Backend):
    name = "github"

    def submit(self, tasks, tier, workers=4, out_dir=None, **kw):
        pending = [t for t in tasks if self.store.state(t["task_id"]) not in OK_STATES + ("flagged",)]
        batches = [[] for _ in range(max(1, workers))]
        for i, t in enumerate(pending):
            batches[i % len(batches)].append(t["task_id"])
        matrix = {"include": [{"batch": i, "task_ids": ",".join(b)} for i, b in enumerate(batches) if b]}
        out_dir = Path(out_dir or (self.store.root / "github"))
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "matrix.json").write_text(json.dumps(matrix, indent=1))
        tpl = Path(__file__).resolve().parents[2] / "templates" / "github_workflow.yml"
        shutil.copy(tpl, out_dir / "uc-render.yml")
        return {"prepared": str(out_dir), "batches": len(matrix["include"]), "tasks": len(pending),
                "ready": False, "note": "not submitted: requires the user's separate authorization (docs/GITHUB_READINESS.md)"}

    def _check(self, d, expected):
        """Return (task, record, problems)."""
        name = d.name
        if not TASK_ID.match(name) or name not in expected:
            return None, None, [f"unexpected task id '{name}' (not a render task of the current plan)"]
        t = expected[name]
        f, r = d / "chunk.mkv", d / "record.json"
        if not (f.is_file() and r.is_file()):
            return t, None, ["incomplete artifact: chunk.mkv and record.json required"]
        try:
            rec = read_json(r)
        except Exception as e:
            return t, None, [f"record.json unreadable: {e}"]
        probs = [f"record schema: {e}" for e in check(rec, "result_record.v1.schema.json")[:5]]
        if rec.get("schema") != CONTRACT_VERSIONS["result"]:
            probs.append(f"record schema version {rec.get('schema')} != {CONTRACT_VERSIONS['result']}")
        if rec.get("task_id") != name:
            probs.append(f"record task_id {rec.get('task_id')} != artifact dir {name}")
        if rec.get("stage") != "render" or rec.get("outcome") not in ("published", "duplicate_identical"):
            probs.append(f"record is not a successful render attempt (stage={rec.get('stage')}, outcome={rec.get('outcome')})")
        if rec.get("task_key_sha") != hash_obj(t["_key"]):
            probs.append("record task key does not match the planned task key")
        if rec.get("engine_fp_sha") != t["engine_fp_sha"] or rec.get("adapter_version") != t["adapter_version"]:
            probs.append("environment fingerprint incompatible (engine fingerprint or adapter version differs)")
        actual = sha256_file(f)
        if rec.get("sha256") != actual:
            probs.append(f"declared sha256 {str(rec.get('sha256'))[:12]} != actual {actual[:12]}")
        return t, rec, probs

    def _quarantine(self, d, reasons):
        q = self.store.root / "quarantine" / f"collect_{d.name}_{new_id()}"
        q.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d), str(q))
        (q / "reason.json").write_text(json.dumps({"artifact": d.name, "reasons": reasons, "at": now_iso()}, indent=1))
        return q

    def collect(self, from_dir, tasks=None, tier=None, **kw):
        """from_dir contains <task_id>/chunk.mkv + <task_id>/record.json downloaded from artifacts.
        Only render tasks of the current plan are accepted; every check must pass."""
        if tasks is None:
            raise ValueError("collect needs the current plan's render tasks (expected task ids)")
        expected = {t["task_id"]: t for t in tasks}
        report = {"imported": [], "rejected": []}
        for d in sorted(Path(from_dir).iterdir()):
            if not d.is_dir():
                continue
            t, rec, probs = self._check(d, expected)
            aid = new_id(); sc = self.store.scratch(aid); tmp = sc / "chunk.mkv"
            try:
                if not probs:
                    shutil.copy2(d / "chunk.mkv", tmp)
                    if sha256_file(tmp) != rec["sha256"]:
                        probs.append("copy checksum mismatch")
                if not probs:
                    try:
                        actual = media.verify(tmp, t["expect"])
                    except ValueError as e:
                        probs.append(f"media mismatch vs task spec: {e}")
                if not probs:
                    ch, n = content_hash(tmp)
                    if (ch, n) != (rec.get("content_hash"), rec.get("frames")):
                        probs.append("decoded content hash/frame count differs from the record")
                if probs:
                    q = self._quarantine(d, probs)
                    report["rejected"].append({"artifact": d.name, "reasons": probs, "quarantine": str(q)})
                    continue
                res = self.store.publish(d.name, aid, tmp, {**rec, "media": actual, "remote_attempt": rec.get("attempt_id"),
                                                           "collected_by": "github.collect"})
                report["imported"].append({"task_id": d.name, "outcome": res["outcome"],
                                           "state": self.store.state(d.name)})
            finally:
                shutil.rmtree(sc, ignore_errors=True)
        return report
