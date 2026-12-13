# Setup: Universal Creator in a fresh Hark + GitHub account

For an operator (you, or a friend running their own niche in their own accounts). About 15 minutes. Free.

## 1. Get your own copy of the repository
- **Fork (preferred):** open `https://github.com/rastruyadaurasuruwalcreation-glitch/uc-render`, press **Fork**, keep the name `uc-render`. Later, **Sync fork** pulls updates.
- **Zip (backup):** Code -> Download ZIP, create an empty public repository in your account, upload the files.
- In your copy: **Actions** tab -> enable workflows. The `ci` workflow runs on your next push.

## 2. Install the Hark package
1. Download `uc-hark-package-v<version>.zip` (the `package` workflow's artifact on the main repository, or your fork's own run).
2. In a new Hark project, upload the zip and ask: "Install the Universal Creator package from this zip."
3. Hark unzips it and runs, before anything else:
   `python3 verify_install.py --package-dir <unzipped folder> --repo-dir <checkout of your fork>`
   It stops at the first problem and names the exact missing, changed or added file, both in the package and in your fork's executable core (`core/` and workflows, all pinned by sha256). Do not continue until it passes.
4. Hark creates the four skills from `skills/` (universal-creator, uc-learning, uc-production, uc-coding) and re-checks their hashes.

## 3. Connect Hark to your GitHub
1. GitHub -> Settings -> Developer settings -> Fine-grained tokens -> new token, only for your `uc-render` copy, permissions: Contents read/write, Actions read/write, Metadata read.
2. Give it to Hark **only through Hark's secure form** (never in chat). Hark connects it as a service for `api.github.com`.
3. Hark runs `verify_install.py --package-dir <pkg> --repo-dir <fork checkout> --repo <you>/uc-render` **with your GitHub connection as the shell credentials** (no token is passed to or stored by the script). The report must say `package_ok: true` **and** `ready: true` (authenticated, push permission, the 3 pinned workflows active). Exit code 3 means the package is fine but production is not ready (for example no connection); a skipped GitHub stage never counts as ready.

## 4. Create your niche (private)
- Hark copies `niche_template/` into your private folder as `<niche_id>/` and fills `niche.json`.
- References, learning notes, profiles and judgements stay there: never in the public repository, never in public Actions, never on archive.org.
- Several niches in one account: one folder each, never mixed.

## 5. First work
Give Hark 3-6 reference videos for the niche. Hark follows `uc-learning` (deep learning, then a short from-scratch sequence for your judgement) before any bulk production.

## Notes
- Settings: copy `settings/uc.settings.example.json` to your private folder; it holds no secrets.
- The narration voice's commercial-use rights must be checked before monetised publication.
