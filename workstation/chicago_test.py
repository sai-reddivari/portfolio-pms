"""Checkpoint 1 checks. No market requests or accounting writes."""
from datetime import date, datetime, timedelta, UTC
import os
from unittest import TestCase
from unittest.mock import patch

import psycopg

from . import chicago
from .storage import event_store, ledger_stream
from .web.shell import page


class ClockAndRouteTests(TestCase):
    def test_dst_and_late_record(self):
        for day, utc_hour in ((date(2026,12,16),22), (date(2026,6,16),21)):
            deadline = ledger_stream.decision_clock(day, 'usdjpy_inputs')
            self.assertEqual(deadline.hour, utc_hour)
            late = deadline + timedelta(seconds=1)
            eligible = ledger_stream.available_at_cutoff
            self.assertTrue(eligible(day,'usdjpy_inputs',deadline,deadline))
            self.assertFalse(eligible(day,'usdjpy_inputs',deadline,late))
            self.assertFalse(eligible(day,'usdjpy_inputs',deadline,None))
            self.assertFalse(eligible(day,'usdjpy_inputs',deadline,deadline,event_at=late))

    def test_local_navigation(self):
        local = page("Investment Team","")
        offline = page("Workstation Guide","",offline=True)
        for route in ('/chicago','/investment-team'):
            self.assertIn(route,local)
            self.assertNotIn(route,offline)


class CheckpointTests(TestCase):
    def test_capture_restart_and_source_failure(self):
        dsn = os.getenv("SAIFI_LEDGER_TEST_DSN")
        if not dsn:
            self.skipTest("Use a restored SaiFi scratch database with no stream schema")
        with psycopg.connect(dsn,autocommit=True) as db, db.transaction(force_rollback=True):
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            self.assertIsNone(db.execute("SELECT to_regnamespace('paper_stream')").fetchone()[0])
            event_store.install(db)
            ledger_stream.install(db)
            self.assertGreater(ledger_stream.capture(db),0)
            self.assertEqual(ledger_stream.capture(db),0)
            self.assertEqual(ledger_stream.audit(db)["mismatched_ids"],[])
            self.assertEqual(db.execute("""
                SELECT a.currency,sum(c.amount) FROM paper_book.cash_entry c JOIN paper_book.booking b
                USING(booking_id) JOIN paper_book.account a USING(account_id) GROUP BY 1 ORDER BY 1""").fetchall(),
                db.execute("""SELECT payload->>'currency',sum((payload->>'amount')::numeric)
                    FROM paper_stream.event WHERE source='ledger' AND kind='cash'
                    GROUP BY 1 ORDER BY 1""").fetchall())
            day = date(2026,12,17)
            def sample(fail=False):
                return [dict(kind="health" if fail else "quote",source=s,key=s,
                       event_at=None,received_at=datetime.now(UTC).isoformat(),session=day.isoformat(),
                       payload={"error":"source unavailable"} if fail else {"bid":0.25})
                       for s in sorted(chicago.SOURCES)]
            with patch.object(chicago,"collect",side_effect=[sample(),sample(True)]):
                chicago.poll(db,day)
                first = chicago.report(db)
                self.assertEqual(len(first["events"]),4)
                event_store.restore(db)
                self.assertEqual(first,chicago.report(db) | {"as_of":first["as_of"]})
                chicago.poll(db,day)
                latest=chicago.report(db)
                self.assertTrue(all(r["kind"]=="health" for r in latest["events"]))
                self.assertEqual(len(latest["events"]),4)
                self.assertFalse(latest["breaks"])
