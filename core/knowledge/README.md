# Knowledge scopes (Phase B, v0.3.0)

Ships with ONE synthetic example profile only: `niches/synthetic-example/references/synthetic-clip/v1/`, produced by
`uc analyze` from the original clip `fixtures/analyze/make_clip.py` generates (the clip itself is not shipped; tests
generate it). Real niches and reference profiles live in a machine-local `knowledge_root` (config) and are never packaged.

| Scope | Location | Written by | Rules |
|---|---|---|---|
| 1 universal technical mechanisms | `universal/mechanisms/<id>.json` (+ `promotions/<id>.json`) | `uc promote` only | technical mechanisms only; every evidence item verified against real records (registered adapter+version, passing recorded test result for that version, capability record, artifact referenced by that result) and a `uc approve --user-decision` approval record (uc/evidence.py) |
| 2 niche creative knowledge | `niches/<niche_id>/niche.json` | `uc niche-init`, user/agent per niche | never promoted to universal |
| 3 reference profiles | `niches/<niche_id>/references/<profile_id>/v<N>/profile.json` + `profile.sha256` + artifacts (measurements/, sheets/, sequences/, frames/, annotations/) | `uc analyze` / `KnowledgeBase.write_profile` | immutable: profile and every artifact read-only and sha256-checked on load; a change is `v<N+1>`; B3 validation (ids, times, frames, pointers, honest evidence levels) |
| 4 project creative | `<project dir>/creative/` | per project | may cite only the declared niche/profile |
| 5 execution state | `data_root/<project_id>/` | uc run | unchanged |
| approvals | `approvals/<ap_id>.json` + hash-chained `approvals/log.jsonl` | `uc approve --user-decision` only | the only source of user authorization / creative acceptance; free text is never trusted |

A project declares `niche_id`, `reference_profile: <id>@v<N>` and `mode` (`fixture` default, or `production`).
In production mode every mandatory requirement of the profile must be bound to shots or the project and be satisfiable
with demonstrated capabilities (uc/production.py). A profile documents a reference; it does not prove reproduction.
