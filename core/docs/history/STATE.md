# STATE — Universal Creator OS (2026-12-10, end of Phase B2)

- v0.4.0-phaseB2. Architecture and the 4 contracts unchanged; manifest gains optional `purpose`; adapter versions
  unchanged (threejs/ffcard 1.1.0), so task ids are unchanged.
- ChatGPT's v0.3.0 review: all four defects reproduced, fixed, regression-tested (P01-P04); evidence test ids must
  name what they demonstrate (P05); project purpose added (docs/PHASE_B2_REPORT.md).
- Production renders now need an authorized execution plan (`uc approve --kind execution_plan`); creative
  acceptance needs a verified final master + inspection record (`uc inspect`).
- Long references: `uc analyze-segments` (cached, resumable, global merge). Semantic layer: `uc semantic
  select|validate` (agent/person fills a slot file from a bounded image selection).
- GitHub: compatibility runner ready (`tools/github_compat_run.py`, `templates/github_compat_workflow.yml`), tested
  only against a local fake API (G01). Never run against GitHub. Needs the user's written authorization + token.
- Tests: 55/55 (docs/test_results.json), audit_regression 11/11, candidate D1/D2 reproduced.
- Machine-local only (not packaged): private profile v1-v3 (v3 adds semantic observations of 7 shots and advisory
  requirements), the requirement->mechanism map and the proposed hardest-scene plan (not rendered).
- Checkpoints: pre_phaseA, pre_phaseA1, pre_phaseB, pre_phaseB2 (+ .sha256).
- Awaiting: review of v0.4.0; the user's choice of reference for the hardest-scene test; GitHub authorization.
