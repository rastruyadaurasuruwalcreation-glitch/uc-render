"""Contract 2: engine adapter (uc.adapter/1, implementation rules of Phase A.1).
An adapter declares what it could do (engine_capabilities, theoretical); what it has been shown
to do comes only from evidence records in the capability registry (uc/capabilities.py)."""
import atexit, threading


class AdapterError(Exception):
    pass


class TaskTimeout(AdapterError):
    pass


class EngineAdapter:
    name = "base"
    version = "0"                    # implementation version: part of every render key
    engine_capabilities = frozenset()  # THEORETICAL; never used for eligibility
    default_recipe = None            # scene/recipe id used when a profile names none
    temporal = False                 # True if a frame depends on earlier frames (refused by the planner)

    def __init__(self, config):
        self.cfg = config

    @property
    def capabilities(self):          # backward-compatible alias (theoretical set)
        return self.engine_capabilities

    # -- eligibility (mandatory-capability filter over DEMONSTRATED capabilities) --
    def eligible(self, profile, requires, tier, output, demonstrated=frozenset(), errors=()):
        reasons = list(errors)
        missing = set(requires) - set(demonstrated)
        reasons += [f"missing capability: {c} (not demonstrated for this adapter/version/recipe)" for c in sorted(missing)]
        reasons += self.output_reasons(profile, tier, output)
        return (not reasons), reasons

    def output_reasons(self, profile, tier, output):
        return []

    # -- identity --
    def fingerprint(self, profile, manifest):
        """Everything about the engine that changes pixels: versions, scene code checksum.
        Must contain no machine paths, hostnames or full tool banners (task ids must be portable)."""
        raise NotImplementedError

    def task_inputs(self, shot, frames, profile, manifest):
        raise NotImplementedError

    def prepare(self, task, data_dir, manifest):
        """Write task-local input files (e.g. a timeline slice) to data_dir."""

    # -- execution --
    def open_session(self, profile, manifest, tier):
        raise NotImplementedError


_LIVE = set()
_LIVE_LOCK = threading.Lock()


class Session:
    timeout_s = None                 # per-task wall-clock limit, set by the backend

    def render(self, task, data_dir, frames_dir):
        """Render task['frames'] to frames_dir/f_000000.png... Return stats dict."""
        raise NotImplementedError

    def close(self):
        pass

    def kill(self):
        """Hard stop (timeout / interpreter exit). Default: close()."""
        self.close()

    # sessions owning processes register so they are killed at interpreter exit
    def _register(self):
        with _LIVE_LOCK: _LIVE.add(self)

    def _unregister(self):
        with _LIVE_LOCK: _LIVE.discard(self)


@atexit.register
def _kill_all_live():
    for s in list(_LIVE):
        try:
            s.kill()
        except Exception:
            pass
