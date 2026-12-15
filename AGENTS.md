# AGENTS.md: rules for every AI working in this repository

Format after agentsmd/agents.md (MIT). Binding for Hark, ChatGPT and any coding agent.

## Goal
Hark learns any reference video deeply and honestly; GitHub makes original daily videos in bulk; every niche/account is separated; the whole system can be exported (fork + Hark package), installed, and keep learning in fresh hands; the operator watching and liking the video is the final proof. Reference frames are never reused in output. Free tools only.

## Roles
- **Operator (owner):** chooses niches, references and topics; final like/dislike; decides trade-offs.
- **Hark:** reference learning, style profiles, manifests, creative review, export package; **builder and deployer** of repository changes (holds the push token).
- **ChatGPT:** **checker**: code review, failure analysis, independent verification. If it cannot push, its work is "prepared, not deployed".
- **GitHub repository:** the single source of truth. **GitHub Actions:** execution only (tests, renders, packaging).

## Builder/checker rule
The maker of a change never passes it. Every change: tests written first, CI green, reviewed by the other party. Every video: QC gates pass, Hark reviews against the niche profile, the operator judges.

## Repository layout
- `core/`: the ONE canonical core (code `uc/`, `schemas/`, `registry/`, `tests/`, `fixtures/`, `kit/`, `tools/`, `templates/`, `engine_env/` pins, `stages/` (asset stage: `stages/asset_blender`), `specs/` (original public asset specs)).
- `package/`: Hark export package sources (built by `.github/workflows/package.yml`).
- `docs/`: GUIDE, SETUP, THIRD_PARTY, RECONCILIATION. `STATUS.md`: current state.
- Never add a second copy of the core, a side-channel workflow, private references, credentials or unlicensed assets.

## Dev environment and testing
- Python 3.12 (core stdlib only; analyzer: `core/engine_env/requirements-analyzer.txt`), Node 22 (`npm ci --prefix core/engine_env`), pinned ffmpeg (`bash core/tools/gh_setup_ffmpeg.sh core/engine_env/ffmpeg_pin.json DEST`).
- Repo checks: `cd core && python3 tools/check_repo.py`
- Full suite: `cd core && python3 tests/run_tests.py uc.config.ci.json` (one test: `--only R03`).
- CI runs both on every push (`.github/workflows/ci.yml`). Fix every failure until the whole suite is green.
- A pixel-affecting source change must bump its implementation version: `python3 tests/impl_versions.py --update`.

## How to change code
**Smallest complete change** (after DietrichGebert/ponytail, MIT): take the first option that fully works: not needed; already in this codebase; standard library; an installed pinned dependency; one clear line; otherwise the minimum code. No speculative options, wrappers or "for later" code. Never cut validation at trust boundaries, error handling that prevents data loss, security, or anything requested. Known-limit shortcuts are marked `shortcut: <limit>, <when to upgrade>`.

**Test-first and review** (principles after obra/superpowers, MIT, written independently): plan the exact files and the verification; write the failing test and watch it fail for the right reason; minimal change; whole suite green; verify with evidence (CI run id, counts, measured numbers) before saying done; the checker reviews and critical findings block. Every bug fix lands with a regression test.

End every change report with what was skipped or not checked and any risk.

## Stop rules
No polishing of single videos; no repeated benchmarks after a decision; no renderer probes, new renderer or more runners without measured need; no side channels around the core; technical scores are not beauty; no large framework for each missing capability. If a task moves none of learning depth, template reuse, exportability, daily production, owner-judged quality or limit/time reduction, do not do it.

## Privacy
References, frames, niche learning, narration and masters stay out of this public repository and out of public Actions. Credentials only via Hark's secure form. `core/tools/check_repo.py` fails CI on credential-like strings, private markers and stray media.
