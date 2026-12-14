"""Integration checks against a published local PostgreSQL workstation."""
from datetime import timedelta
import os
import unittest

import psycopg
from psycopg.conninfo import make_conninfo

from ..storage.postgres import PRIVATE
from ..web.reference import dispatch


class ReferenceReports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dsn=os.getenv("WORKSTATION_TEST_READER_DSN",make_conninfo(host=str(PRIVATE),dbname="postgres",user="saix_reader"))
        try:
            cls.db=psycopg.connect(dsn,connect_timeout=2,autocommit=True)
        except psycopg.OperationalError as e:
            raise unittest.SkipTest("Local PostgreSQL not running") from e
        if cls.db.execute("SELECT to_regclass('paper_ref.resolved_price')").fetchone()[0] is None:
            cls.db.close()
            raise unittest.SkipTest("Publish workstation.storage.reference_sync first")
        cls.addClassCleanup(cls.db.close)

    def test_one_price_cell_per_instrument_and_calendar_date(self):
        r=dispatch(self.db,"/prices","",True)
        keys={(p["instrument_id"],p["session"]) for p in r["prices"]}
        self.assertEqual(len(keys),len(r["prices"]))
        self.assertEqual(len(keys),30*len(r["securities"]))
        self.assertEqual((max(r["dates"])-min(r["dates"])).days,29)
        beyond=(min(r["dates"])-timedelta(days=1)).isoformat()
        with self.assertRaises(ValueError):
            dispatch(self.db,"/prices",f"start={beyond}&end={max(r['dates'])}",True)
        for row in r["prices"]:
            if row["coverage"]=="No mark":
                self.assertIsNone(row.get("close"))

    def test_revisions_have_one_resolved_yes_mark(self):
        row=self.db.execute("""SELECT instrument_id,((period_end AT TIME ZONE 'America/New_York')-interval '1 microsecond')::date,
            CASE WHEN yes_bid<=yes_ask THEN (yes_bid+yes_ask)/2 ELSE last_trade END,revision
            FROM paper_market.latest_daily_bars ORDER BY period_end DESC,revision DESC LIMIT 1""").fetchone()
        if row is None:
            self.skipTest("No Kalshi observations loaded")
        iid,session,mark,revision=row
        data=dispatch(self.db,"/prices",f"instrument_id={iid}&date={session}",True)
        self.assertEqual(len(data["prices"]),1)
        price,=data["prices"]
        self.assertEqual((price["close"],price["revision"]),(mark,revision))

    def test_native_and_adjusted_are_kept_separate(self):
        row=self.db.execute("""SELECT instrument_id,session,close,adjusted_close FROM paper_ref.resolved_price
            WHERE close<>adjusted_close AND adjusted_close IS NOT NULL LIMIT 1""").fetchone()
        if row is None:
            self.skipTest("No differing adjusted mark in local history")
        iid,session,close,adjusted=row
        data=dispatch(self.db,"/prices",f"instrument_id={iid}&date={session}",True)
        price,=data["prices"]
        self.assertEqual((price["close"],price["adjusted_close"]),(close,adjusted))

    def test_entitlements_show_receivable_before_pay(self):
        row=self.db.execute("""SELECT a.action_id,e.accrued_on,e.accrued,e.paid_on FROM paper_ref.action_entitlement e
            JOIN paper_ref.corporate_action a USING(action_id) WHERE e.accrued_on<e.paid_on AND e.accrued>0 LIMIT 1""").fetchone()
        if row is None:
            self.skipTest("No paid dividend has been booked")
        action_id,ex,_,pay=row
        before,=dispatch(self.db,"/corporate-actions",f"action_id={action_id}&date={ex}",True)["actions"]
        after,=dispatch(self.db,"/corporate-actions",f"action_id={action_id}&date={pay}",True)["actions"]
        self.assertGreater(before["receivable"],0)
        self.assertEqual(before["paid"],0)
        self.assertEqual(after["receivable"],0)
        self.assertEqual(after["paid"],after["accrued"])
