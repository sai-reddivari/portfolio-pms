"""Run with python -m unittest workstation.accounting.desk_test on a prepared paper desk."""

import unittest
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import psycopg

from .desk import execute
from .desk_report import report
from .desk_setup import CONFIG

DAY = "2026-12-15"
NEXT = "2026-12-16"


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(**CONFIG)
        self.addCleanup(self.db.close)
        self.db.execute("SELECT 1")
        self.addCleanup(self.db.rollback)
        self.fund = self.new()
        self.dest = self.fund["destination"]
        self.fill(self.submit(shares=50), 50, 190)

    def send(self, action, **kw):
        return execute(self.db, dict(action=action, request_id=str(uuid4()), **kw))

    def new(self, mode="Blank", **args):
        return self.send(
            "create",
            mode=mode,
            day=None if mode == "CSV" else DAY,
            cash="500000",
            account="B",
            name=str(uuid4()),
            **args,
        )

    def submit(self, side="BUY", shares=100, legs=None, **kw):
        return self.send(
            "submit",
            side=side,
            symbol="AAPL",
            price="202" if side == "BUY" else "195",
            day=DAY,
            allocations=legs or [dict(destination=self.dest, shares=shares)],
            **kw,
        )["order"]

    def fill(self, oid, n, px=200, day=DAY):
        self.send("fill", day=day, order=oid, price=px, shares=n)

    def position(self):
        return next(p for p in report(self.db)["positions"] if p["destination"] == self.dest)

    def test_partial_average_cash_trace(self):
        oid = self.submit()
        self.fill(oid, 75)
        p = self.position()
        self.assertEqual(
            (p["held"], p["working"], p["projected"], len(p["lots"])), (125, 25, 150, 2)
        )
        self.fill(oid, 25, 202)
        s = report(self.db)
        t = [x for x in s["trades"] if x["order_id"] == oid]
        self.assertEqual(len(t), 1)
        self.assertEqual((t[0]["qty"], t[0]["average"], t[0]["fills"]), (100, Decimal("200.50"), 2))
        self.assertEqual(len([x for x in s["executions"] if x["trade_id"] == t[0]["trade_id"]]), 2)
        p = self.position()
        self.assertEqual((p["held"], p["basis"], len(p["lots"])), (150, 29550, 2))
        self.assertEqual(
            next(
                c["closing"]
                for c in s["cash"]["balances"]
                if c["portfolio_id"] == self.fund["portfolio"]
            ),
            470450,
        )
        self.fill(self.submit("SELL", 60), 60)
        self.assertEqual(self.position()["basis"], 18045)
        self.assertEqual(self.position()["realized"], 495)

    def test_new_session_new_trade_and_missing_price(self):
        oid = self.submit()
        self.fill(oid, 75)
        with self.assertRaisesRegex(ValueError, "mark"):
            self.fill(oid, 25, 202, "2026-12-17")
        self.assertEqual(self.position()["held"], 125)
        self.fill(oid, 25, 202, NEXT)
        self.assertEqual(len(self.position()["lots"]), 3)

    def test_cancel_and_late_retry(self):
        oid = self.submit()
        self.fill(oid, 75)
        self.send("cancel", order=oid, day=DAY)
        self.assertEqual(self.position()["working"], 25)
        body = dict(
            action="fill", request_id=str(uuid4()), day=DAY, price=200, shares=25, order=oid
        )
        execute(self.db, body)
        execute(self.db, body)
        with self.assertRaises(ValueError):
            execute(self.db, dict(body, price=201))
        self.assertEqual(self.position()["held"], 150)
        with self.assertRaises(ValueError):
            self.send("ack", order=oid, day=DAY)
        oid = self.submit()
        self.send("cancel", order=oid, day=DAY)
        self.send("ack", order=oid, day=DAY)
        with self.assertRaises(ValueError):
            self.fill(oid, 1)
        self.assertEqual(self.position()["projected"], 150)

    def test_four_allocations(self):
        destinations = [self.dest] + [
            self.send(
                "destination",
                portfolio=self.fund["portfolio"],
                account=str(i),
                strategy="Y",
                sub="Z",
                cash=6000,
            )["destination"]
            for i in range(3)
        ]
        oid = self.submit(legs=[dict(destination=d, shares=25) for d in destinations])
        self.fill(oid, 75)
        self.fill(oid, 25, 202)
        trades = [t for t in report(self.db)["trades"] if t["order_id"] == oid]
        self.assertEqual(len({t["trade_id"] for t in trades}), 4)
        self.assertEqual([t["qty"] for t in trades], [25] * 4)
        self.assertEqual(sum(t["principal"] for t in trades), 20050)

    def test_reservations(self):
        self.submit("SELL", 49)
        with self.assertRaises(ValueError):
            self.submit("SELL", 2)
        self.submit(shares=2000)
        with self.assertRaises(ValueError):
            self.submit(shares=500)

    def test_templates_and_csv_atomicity(self):
        for model in ("Multi-Strategy", "SAIX"):
            pid = self.new(model)["portfolio"]
            state = report(self.db)
            fills = [x for x in state["executions"] if x["portfolio_id"] == pid]
            self.assertGreaterEqual(len(fills), 10)
            self.assertLessEqual(sum(-x["principal"] for x in fills), 500000)
        csv = "external_id,trade_date,sleeve,symbol,quantity\nx,2026-12-15,Core,AAPL,5\n"
        self.new("CSV", csv=csv)
        count = len(report(self.db)["funds"])
        with self.assertRaises(ValueError):
            self.new("CSV", csv=csv + "y,2026-12-16,Core,AAPL,-8")
        self.assertEqual(len(report(self.db)["funds"]), count)

    def test_mandates_and_no_manual_links(self):
        other = self.new(mandate="balanced")
        by_id = {f["portfolio_id"]: f["mandate"] for f in report(self.db)["funds"]}
        self.assertEqual(by_id[self.fund["portfolio"]], "No mandate")
        self.assertIn("Balanced", by_id[other["portfolio"]])
        with self.assertRaises(ValueError):
            self.new(mandate="arbitrary text")
        with self.assertRaises(ValueError):
            self.submit(idea=7)
        with self.assertRaises(ValueError):
            self.send("idea")

    def test_partial_fills_across_instruments(self):
        oid = self.send(
            "submit",
            side="BUY",
            symbol="MSFT",
            price="500",
            day=DAY,
            allocations=[dict(destination=self.dest, shares=19)],
        )["order"]
        self.fill(oid, 7, 413)

        def holding():
            return next(
                p
                for p in report(self.db)["positions"]
                if p["destination"] == self.dest and p["symbol"] == "MSFT"
            )

        p = holding()
        self.assertEqual((p["held"], p["working"], p["projected"]), (7, 12, 19))
        self.fill(oid, 12, 415)
        p = holding()
        self.assertEqual((p["held"], p["working"], len(p["lots"]), p["basis"]), (19, 0, 1, 7871))

    def test_misposted_cash_rolls_back_entire_execution(self):
        from .listed import book_listed_fill

        oid = self.submit()

        def wrong(*args, **kwargs):
            revised = list(args)
            revised[8] = Decimal(201)
            return book_listed_fill(*revised, **kwargs)

        with patch("workstation.accounting.desk.book_listed_fill", wrong):
            with self.assertRaisesRegex(ValueError, "do not match"):
                self.fill(oid, 10)
        self.assertEqual(self.position()["held"], 50)
        self.assertEqual(self.position()["working"], 100)
        self.assertFalse(
            self.db.execute("SELECT 1 FROM desk.event WHERE ticket=%s", (oid,)).fetchone()
        )
