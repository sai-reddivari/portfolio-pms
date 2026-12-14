"""Isolated institutional ledger for integration checks against the seeded price catalog."""
from contextlib import contextmanager
from unittest.mock import patch

from . import institutional, strategy, trade_import


@contextmanager
def institutional_book(db, cutoff, name):
    mappings = strategy.ALLOCATIONS[strategy.INSTITUTIONAL]
    with (db.transaction(force_rollback=True),
          patch.object(institutional, "NAME", name),
          patch.object(trade_import, "NAME", name),
          patch.dict(strategy.ALLOCATIONS, {name: mappings})):
        pid, aid, sleeves = institutional.book_opening(db)
        institutional.publish_eod(db, pid, aid, sleeves, cutoff)
        yield pid, aid, sleeves
