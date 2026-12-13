# What remains outside this repository (Hark sandbox inventory, 13 Dec 2026)

Rule: anything authoritative for the shared system is in this repository; what stays outside is private niche/project
material (by design never public) or superseded working copies. Sizes measured with `du` on 13 Dec 2026.

| Sandbox location | Size | What it is | Status |
|---|---|---|---|
| `/workspace/uc_os` | 1.6 MB (excl. node_modules) | Pre-Step-1 core | **Superseded** by `core/` (docs/RECONCILIATION.md). Not authoritative |
| `uc_os_local/private/` | 143 MB | Reference videos, private profiles and analysis, REC01 manifests | **Private by design** (owner rule): never on GitHub |
| `uc_os_local/knowledge/` | 5.6 MB | Niche folders (mechanism-explainer, tech-incident-explainer, example-private), approvals, mechanism notes derived from private references | **Private niche learning**; exported per niche with the operator's own backup, not to the public repo |
| `uc_os_local/projects/`, `data/`, `data_bench2/` | 310 MB | Project manifests, render store and chunks (watch-escapement and fixtures) | Project data and outputs; rebuildable from manifests + core |
| `uc_os_local/registry/` | 12 KB | Machine-local evidence (production_profiles, sorting_station_evidence) | Project evidence; a copy is on the archive branch (`uc_prod/registry_local/`) |
| `uc_os_local/kit/audio_stage.py`, `escapement.*` | 5 KB | Watch-project audio mix and lock times | Project-coupled; a generic audio stage is a template gap (not built) |
| `uc_os_local/tools/asr_words.py` | 1 KB | whisper.cpp word timing (local model) | Replaced later by faster-whisper (docs/THIRD_PARTY.md) |
| `uc_os_local/github_runs/`, `sorting_station/`, `semantic/`, `reviews/`, bench files | 33 MB | Downloaded run evidence, Sorting Station scene and evidence, review notes | Historical evidence; decisions recorded in the archive branch's ARCHIVE_INDEX.md |
| `/workspace/work/` | 1.9 GB | Eighth Server and watch working files, renders, sound library | Frozen creative work (Eighth Server V2 approved look, frozen); private outputs |
| `/workspace/checkpoints/` | 96 MB | Tarball snapshots (Sorting Station V1, Eighth V2, pre-phase checkpoints) | Backups of frozen states |

UNVERIFIED: that no file in the private or working folders contains reusable, niche-neutral code that belongs in `core/`.
The items found (kit modules, ref_deep.py) were moved; the rest was classified by folder, not file by file.
