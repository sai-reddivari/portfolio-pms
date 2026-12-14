"""Checks on the actual contract identities, preview sizing and event-state payoffs."""
from decimal import Decimal as D
import unittest

from .related_contracts import FEB, MAR, fee, holdings, preview_base, related


class RelatedContractsTest(unittest.TestCase):
    def test_snapshot_definitions_show_identical_departure_period_start(self):
        book={"positions":[{"ticker":t,"quantity":100,"cost_basis":"43","outcome":"YES"} for t in (FEB,MAR)],"fills":[]}
        data=related(book)
        idea=data["ideas"][0]
        self.assertEqual(idea["legs"],[(FEB,"SELL YES"),(FEB,"BUY NO")])
        self.assertEqual(data["quotes"][FEB]["opens_at"],data["quotes"][MAR]["opens_at"])
        rows=[(sum(100*s for s in anchors),delta*100) for _,anchors,delta in idea["scenarios"]]
        self.assertEqual([(p,p+d) for p,d in rows],[(200,100),(100,200),(0,100)])
        self.assertEqual(fee(100,D(".34"),D(1)),D("1.58"))

    def test_actual_positions_override_previews_and_closed_positions_stay_closed(self):
        book={"positions":[{"ticker":"KXNCAAF-27-WAKE","quantity":335,"outcome":"YES","cost_basis":"24.9800"}],
              "fills":[{"ticker":"KXNCAAF-27-ND"}]}
        data=related(book)
        self.assertEqual([i["id"] for i in data["ideas"]],["wake-field","wake-opponent"])
        field,opponent=data["ideas"]
        self.assertEqual(field["holdings"],[{"units":335,"basis":"24.9800"}])
        self.assertEqual(field["scenarios"][1][-1],1)
        self.assertEqual(opponent["scenarios"][1][-1],0)

    def test_preview_reserves_fee_and_depth(self):
        quote={"no_bid":["0.93","500.4"],"fee_multiplier":1}
        self.assertEqual(preview_base(quote,"25"),{"units":335,"basis":"24.98"})
        quote["no_bid"][1]="3.5"
        self.assertEqual(preview_base(quote,"25")["units"],3)
        self.assertIsNone(preview_base(dict(quote,no_bid=None),"25"))

