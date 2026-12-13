# uc-render: Universal Creator

A free, shareable video-creation system. **Hark learns** a niche from reference videos (deeply, never reusing their frames); **GitHub makes** original videos from that learning, daily and in bulk; the operator's like or dislike is the final proof.

| Where | What |
|---|---|
| `core/` | The one canonical core: planner, adapters, store/cache, finishing, analyzer, schemas, capability registry, kit, tests |
| `package/` | Sources of the Hark export package (4 skills, niche template, settings example, install check) |
| `.github/workflows/` | `ci.yml` (tests + repo checks on every push), `package.yml` (builds and verifies the Hark package), `uc_render.yml` (authorized production renders) |
| `docs/` | `GUIDE.md` (how it works), `SETUP.md` (fresh-account setup), `THIRD_PARTY.md`, `RECONCILIATION.md`, `SANDBOX_INVENTORY.md` |
| `AGENTS.md` | Rules for every AI working here |
| `STATUS.md` | What is proven, what is not, what is next |

Start: read `docs/SETUP.md`. Run the tests: `cd core && python3 tests/run_tests.py uc.config.ci.json`.
Private material (references, niche learning, masters) never goes in this repository.
Earlier experiments are frozen on branch `archive/2026-12-13-pre-consolidation` (see its `ARCHIVE_INDEX.md`).
