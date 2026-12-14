"""Run with python3 -B -m unittest workstation.saix_replay_test."""
import unittest
from decimal import Decimal as D

from .strategies.saix import (
    OPENING, REDEMPTION, START, SUBSCRIPTION, cap_purchases,
    basket_cost, fees, next_session, read_inputs, replay,
)


class LegacyCloseFixtureTests(unittest.TestCase):
    """Frozen comparison for the original close-only, prior-close opening convention."""
    @classmethod
    def setUpClass(cls):
        cls.symbols, cls.history = read_inputs()
        cls.run_data = replay(cls.symbols, cls.history)
        cls.by_day = {s["date"]: s for s in cls.run_data["snapshots"]}

    def test_seed_and_opening_cash(self):
        opening = self.by_day[OPENING]
        self.assertEqual(self.by_day[START]["nav_per_share"], 25)
        self.assertEqual(opening["fund_shares"], 400000)
        self.assertEqual(opening["cash"], D("807.18"))
        self.assertEqual(opening["fees_to_date"], D("373.72"))
        self.assertTrue(all(p["quantity"] == 7470 for p in opening["positions"]))
        opening_fills = self.run_data["fills"][:10]
        self.assertEqual(sum(f["quantity"] * f["price"] for f in opening_fills), D("9998819.10"))
        self.assertTrue(all(f["price_date"] == START for f in opening_fills))
        self.assertTrue(all(f["settle_on"] == "2026-10-02" for f in opening_fills))

    def test_subscription_and_redemption_preserve_unit_nav_within_one_cent_of_fund_cash(self):
        for flow in self.run_data["capital_events"]:
            if flow["kind"] not in ("subscription", "redemption"):
                continue
            day = flow["effective_at"][:10]
            s = self.by_day[day]
            price_difference = abs(s["nav_per_share"] - flow["nav_per_share"])
            self.assertLessEqual(price_difference * s["fund_shares"], D(".005"))
            if flow["kind"] == "subscription":
                self.assertEqual(flow["cash_delta"] + flow["cash_returned"], 1000000)
                self.assertEqual(flow["fund_shares_delta"], 43902)
        self.assertEqual(self.by_day[REDEMPTION]["fund_shares"], 433902)
        self.assertEqual(self.by_day[REDEMPTION]["payable"], D("209664.14"))

    def test_settlement_cash_and_execution_shortfall(self):
        self.assertEqual(self.by_day["2026-11-19"]["cash"], D("202336.41"))
        self.assertEqual(self.by_day["2026-11-19"]["payable"], D("209664.14"))
        self.assertTrue(any(e["reason"] == "redemption-reserve-short-after-fills"
                            and e["date"] == "2026-11-19" for e in self.run_data["exceptions"]))
        payouts = [e for e in self.run_data["capital_events"] if e["kind"] == "redemption_payment"]
        self.assertEqual(len(payouts), 1)
        self.assertEqual(payouts[0]["effective_at"][:10], "2026-11-24")
        self.assertEqual(self.by_day["2026-11-24"]["payable"], 0)
        self.assertEqual(self.by_day["2026-11-24"]["flow"], 0)

    def test_all_snapshots_reconcile_from_exported_activity(self):
        from collections import defaultdict
        quantities = defaultdict(int)
        units = 0
        cash = D(0)
        for s in self.run_data["snapshots"]:
            day = s["date"]
            for fill in self.run_data["fills"]:
                if fill["effective_at"][:10] == day:
                    cash += fill["trade_cash"]
                    quantities[fill["instrument_id"]] += fill["quantity"]
            for event in self.run_data["capital_events"]:
                if event["effective_at"][:10] == day:
                    cash += event["cash_delta"]
                    units += event["fund_shares_delta"]
            self.assertEqual([p["quantity"] for p in s["positions"]],
                             [quantities[p["instrument_id"]] for p in s["positions"]])
            self.assertGreaterEqual(min(quantities.values()), 0)
            self.assertEqual(units, s["fund_shares"])
            self.assertEqual(cash, s["cash"])
            self.assertEqual(cash, s["settled_cash"] + s["unsettled_cash"])
            self.assertGreaterEqual(cash, 0)
            self.assertEqual(s["nav"], cash - s["payable"] + sum(p["value"] for p in s["positions"]))
        self.assertEqual(len({f["external_id"] for f in self.run_data["fills"]}),
                         len(self.run_data["fills"]))

    def test_future_prices_cannot_change_decisions(self):
        through_flow = {d: v for d, v in self.history.items() if d <= SUBSCRIPTION}
        partial = replay(self.symbols, through_flow)
        pending = [o for o in partial["orders"] if o["decision_date"] == SUBSCRIPTION]
        completed = [o for o in self.run_data["orders"] if o["decision_date"] == SUBSCRIPTION]
        self.assertTrue(all(o["status"] == "pending" for o in pending))
        self.assertEqual([(o["quantity"],o["priority"]) for o in pending],
                         [(o["quantity"],o["priority"]) for o in completed])
        self.assertEqual(partial["snapshots"][-1], self.by_day[SUBSCRIPTION])

    def test_whole_share_cash_limit_and_tie_break(self):
        prices = {1:D("100"), 2:D("100")}
        proposed = {1:10, 2:10}
        result = cap_purchases(proposed, prices, D("1502"), [1,2])
        self.assertEqual(result, {1:10, 2:5})
        self.assertLessEqual(basket_cost(result, prices), D("1502"))
        self.assertEqual(next_session("2026-11-25"), "2026-11-27")
        self.assertEqual(fees({1:7470,2:7470}, prices)[1]["cat"], D(".02"))

    def test_policies_replay_deterministically(self):
        self.assertEqual(self.run_data, replay(self.symbols, self.history))
        alternate = replay(self.symbols, self.history, "cash-first")
        self.assertEqual(alternate["capital_events"][2]["fund_shares_delta"], -10000)
        self.assertNotEqual(alternate["summary"]["fees_usd"], self.run_data["summary"]["fees_usd"])
        self.assertEqual(len(alternate["snapshots"]), 45)


class NextOpenExecutionTests(unittest.TestCase):
    def test_prior_close_decision_next_open_fill_and_eod_mark(self):
        symbols = {1:"A",2:"B"}
        closes = {START:{1:D(10),2:D(15)},OPENING:{1:D(14),2:D(21)}}
        opens = {START:{1:D(9),2:D(14)},OPENING:{1:D(12),2:D(18)}}
        r = replay(symbols,closes,opens=opens)
        self.assertEqual([f["price"] for f in r["fills"]],[D(12),D(18)])
        self.assertEqual(r["fills"][0]["quantity"],r["fills"][1]["quantity"])
        self.assertTrue(all(f["price_date"]==OPENING and f["effective_at"][11:16]=="09:30"
                            for f in r["fills"]))
        self.assertTrue(all(o["decision_date"]==START for o in r["orders"] if o["reason"]=="seed"))
        snap=r["snapshots"][-1]
        self.assertEqual(snap["positions"][0]["close"],14)
        self.assertEqual(snap["pnl"],sum(f["quantity"]*(closes[OPENING][f["instrument_id"]]-f["price"])-f["fee"]
                                          for f in r["fills"]))

if __name__ == "__main__":
    unittest.main()
