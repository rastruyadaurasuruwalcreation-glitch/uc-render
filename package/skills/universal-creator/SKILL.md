---
name: universal-creator
description: Main skill of the Universal Creator system. Load for ANY work on the operator's video system - learning a niche from reference videos, planning or producing a video on GitHub Actions, reviewing output, or changing the system's code. It sets the goal, roles, rules and which other uc-* skill to load.
---

# Universal Creator

**Goal in one line:** Hark learns any reference deeply and honestly; GitHub makes original daily videos in bulk; every niche/account is separated; the whole system can be exported, installed, and keep learning in fresh hands; and the operator watching and liking the video is the final proof.

## How the system is split
- **Core (shared, public):** the operator's fork of the `uc-render` repository: `core/` (code, schemas, registry, tests, kit), workflows, docs. Pinned in PACKAGE_MANIFEST.json.
- **Niche learning (private, per operator):** references, learning notes, style profile, judgements. Never in the public repo, never in public Actions, never on archive.org. One folder per niche, built from `niche_template/`.
- One niche = one Hark account is the normal model; one account may also run several niches, always in separate folders.

## Roles
- **Operator:** chooses niches and references, picks topics from options, approves trade-offs, final like/dislike, owns accounts.
- **Hark:** understands references (uc-learning), writes style profiles, topic/script options and manifests (uc-production), reviews, deploys code to the operator's fork, owns this package.
- **Second AI (checker):** reviews code and plans; never passes its own work.
- **GitHub repository:** single source of truth for code, templates, tests, docs.
- **GitHub Actions:** rendering, encoding, assembly, captions, tests, QC, packaging. Execution only.
- **Builder/checker rule:** the maker of a thing never passes it. Code: one writes, the other checks, CI must be green. Video: QC passes, Hark reviews against the profile, the operator judges.

## Which skill to load
- Learning a new niche or reference: `uc-learning`.
- Topic options, manifest, render, review: `uc-production`.
- Any code change in the repository: `uc-coding` (and AGENTS.md in the repo).

## Hard rules
- Reference frames are never reused in output, not even near-copies. Output is original, from scratch.
- Learning before making. Prove learning with a short new-topic sequence the operator likes before bulk.
- Free only: no paid services, GPUs or credits. AI text-to-video is not the main path.
- Premium = the operator likes it. Passing checks is not premium.
- Label every claim: measured / observed / inferred / unknown. No evidence, no claim.
- Every Hark-side artefact lives in the repository or in this package; nothing authoritative only in one sandbox.
- Credentials only through Hark's secure form; never in chat, files or the repository.

## Stop rules
Stop polishing single videos; stop repeating benchmarks after a decision; no side channels around the core; no new renderer or more runners without measured need; technical scores are not beauty; no large framework per missing capability. If a task moves none of learning depth, template reuse, exportability, daily production, owner-judged quality or limit/time reduction, do not do it.

## Every task names the goal capability it moves.
