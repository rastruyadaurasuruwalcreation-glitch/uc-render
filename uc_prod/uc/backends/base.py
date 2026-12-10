"""Contract 3: execution backend (uc.backend/1).
submit(tasks) -> runs or schedules render tasks; collect() -> imports finished results into
the project store (verifying checksums); report() -> what exists, derived from the store."""

class Backend:
    name = "base"
    def __init__(self, cfg, manifest, store):
        self.cfg, self.m, self.store = cfg, manifest, store
    def submit(self, tasks, tier, **kw):
        raise NotImplementedError
    def collect(self, **kw):
        return []
    def report(self, tasks, deep=False):
        return {t["task_id"]: self.store.state(t["task_id"], deep=deep) for t in tasks}
