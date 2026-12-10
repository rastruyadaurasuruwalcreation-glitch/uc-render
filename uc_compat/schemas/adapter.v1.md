# uc.adapter/1 — engine adapter contract (implementation rules updated in Phase A.1)
Class attributes: `name`, `version` (implementation version; part of every render key — bump it when
pixel-affecting code changes, enforced by T37/`tests/impl_versions.py`), `engine_capabilities`
(THEORETICAL set, informational only), `default_recipe`, `temporal` (bool).
Eligibility (planner): only DEMONSTRATED capabilities count — evidence records in the capability registry
(`registry/capability_registry.json` + machine-local `capability_registries`) matching adapter, adapter version,
scene/recipe id (and the scene checksum when pinned) at level measured/observed. A profile may narrow
(`restrict_to`) or claim (`provides`) only registered + evidenced capabilities; anything else refuses.
Temporal adapters are refused by the planner until overlap/state baking exists.
Methods:
- `eligible(profile, requires, tier, output, demonstrated, errors) -> (ok, reasons)`; `output_reasons()` must refuse rather than silently change resolution/fps/motion.
- `fingerprint(profile, manifest) -> dict`: every engine fact that changes pixels (versions, scene checksum with normalised line endings). No machine paths, host names or full tool banners (task ids must match across machines; T24).
- `task_inputs(shot, frames, profile, manifest) -> dict`; `prepare(task, data_dir, manifest)`.
- `open_session(profile, manifest, tier) -> Session`; `Session.render(task, data_dir, frames_dir) -> {setup_s, frame_wall_s}`; `Session.close()`; `Session.kill()` (hard stop, whole process tree). The backend sets `Session.timeout_s` and also runs a watchdog.
A session is reused for many chunks (no engine restart per chunk). Sessions owning processes register and are killed at interpreter exit.
New adapters load from config `plugins: ["module:Class"]` without editing the core; their capabilities count only after a machine-local evidence record.
