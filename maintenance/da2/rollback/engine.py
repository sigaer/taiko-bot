"""Temporary guard for 0.51.1 only. Never installed in a normal release."""
from .ledger import Ledger


class GrowthEngine:
    settlement_paused = True

    def __init__(self, db_path, rules=None, *, policy=None):
        self.ledger = Ledger(db_path)

    def _paused(self, *args, **kwargs):
        # Fail even if an old timer, repair command or other process bypasses
        # the interactive maintenance response.
        raise RuntimeError("Makina settlement paused during protected rollback")

    execute = sync_sheet_delivery = rebuild = repair_profile = _paused
