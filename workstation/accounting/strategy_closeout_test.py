"""One-shot scheduled close-outs are fail-closed and replay-safe."""
from datetime import datetime
from unittest.mock import patch
import os
import unittest
import psycopg

from .institutional import refresh_book
from .strategy_proposals import EASTERN,EXECUTION_SESSION,book_verified
from .strategy_closeout_worker import receipts
from ..storage.postgres import PRIVATE


class AfterClose(datetime):
    @classmethod
    def now(cls,tz=None):
        return cls(2026,12,10,16,6,tzinfo=EASTERN).astimezone(tz)


@unittest.skipUnless(os.getenv("PMS_TEST_PAPER_DB")=="1","Requires seeded local proposals")
class ApprovedCloseOuts(unittest.TestCase):
    def test_eligible_next_session_exactly_once(self):
        with psycopg.connect(host=str(PRIVATE),dbname="postgres",user="saix_owner",autocommit=True) as db:
            with db.transaction(force_rollback=True), patch("workstation.accounting.strategy_proposals.datetime",AfterClose):
                # Entire fixture and both hypothetical fills are rolled back. No external API call.
                before=receipts(db)
                if any(r["booking_id"] for r in before):
                    self.skipTest("Approved close-outs are already posted in this local book")
                self.assertEqual({r["symbol"] for r in before},{"TLT","HYG"})
                db.execute("""INSERT INTO paper_ref.daily_price_data
                    SELECT instrument_id,%s,provider,price_basis,open,high,low,close,volume,vwap,currency,
                    units,'rollback fixture',now() FROM paper_ref.daily_price_data WHERE
                    session=date '2026-12-09' AND provider='FMP' AND price_basis='AS_TRADED'
                    ON CONFLICT DO NOTHING""",(EXECUTION_SESSION,))
                db.execute("""INSERT INTO paper_ref.action_coverage
                    SELECT instrument_id,date '2026-10-01',%s,'FMP',now() FROM paper_ref.action_coverage
                    WHERE through_date=date '2026-12-09' GROUP BY instrument_id ON CONFLICT DO NOTHING""",(EXECUTION_SESSION,))
                refresh_book(db,EXECUTION_SESSION)
                filled=receipts(db)
                self.assertTrue(all(r["booking_id"] for r in filled))
                self.assertEqual({r['symbol']:r['quantity'] for r in filled},{'HYG':-3205,'TLT':-814})
                self.assertTrue(all(row.status=="already_booked" for row in book_verified(db)))
                self.assertEqual(filled,receipts(db))
                qty=dict(db.execute("""SELECT i.symbol,h.quantity FROM paper_book.position_performance_eod h
                    JOIN paper_book.listed_instrument i USING(instrument_id) WHERE h.session=%s
                    AND i.symbol IN ('HYG','TLT')""",(EXECUTION_SESSION,)))
                self.assertEqual(qty,{"HYG":0,"TLT":7332})
