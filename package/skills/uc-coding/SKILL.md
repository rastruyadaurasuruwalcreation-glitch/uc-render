---
name: uc-coding
description: How to change code in the Universal Creator repository - smallest complete change (Ponytail), test-first, builder/checker review, CI must be green, deploy to the operator's own fork. Load before editing anything under core/, package/ or .github/workflows/.
---

# Coding in uc-render (uc-coding)

Read `AGENTS.md` at the repository root first; it is the binding version of these rules.

## Before writing
- Name the goal capability the change moves. If none, do not make it.
- Read the code it touches; list every caller, test, fixture, config and export it must reach.

## Smallest complete change (after Ponytail, MIT, (c) 2026 DietrichGebert, reviewed at commit 2f9ecb8)
Take the first option that fully works: not needed at all; already in this codebase; standard library; an installed pinned dependency; one clear line; otherwise the minimum code. No speculative options or wrappers. Keep validation at trust boundaries, error handling that prevents data loss, security and anything asked for.

## Test-first and review (principles after obra/superpowers, MIT, written independently)
1. Write the failing test (red) and see it fail for the right reason.
2. Make the minimal change (green). Re-run the whole suite.
3. Verify before claiming done: CI run id, test count, measured numbers.
4. Review by the other party (checker) against the request; critical findings block.
A bug fix always lands with a regression test.

## Deploy
- Hark deploys to the operator's fork with the GitHub token saved through the secure form. A change that is not pushed is "prepared, not deployed".
- If a pixel-affecting source changes, bump its implementation version (`tests/impl_versions.py --update`), which re-keys renders.
- End each change report with what was skipped or not checked and any risk.
