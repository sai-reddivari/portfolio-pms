"""Regression checks for listed fills, realized P&L and split-adjusted FIFO basis."""
from datetime import date
from decimal import Decimal as D
import unittest

from .corporate_actions import Action
from .institutional import Holding, fee_for, read_targets


class ListedTests(unittest.TestCase):
    def test_partial_sale_across_lots_then_flat(self):
        h = Holding()
        h.fill(100,D("10"),D("1"))
        h.fill(50,D("12"),D("1"))
        h.fill(-120,D("15"),D("1"))
        self.assertEqual((h.quantity,h.basis,h.realized),(30,D("360.6"),D("557.6")))
        h.fill(-30,D("13"),D("1"))
        self.assertEqual((h.quantity,h.basis,h.realized),(0,0,D("586")))
        with self.assertRaises(ValueError):
            h.fill(-1,D("1"),D("1"))

    def test_split_and_ex_date_income(self):
        day = date(2026,10,2)
        split = Action("example:split","ABC","SPLIT",day,numerator=D(2),denominator=D(1))
        self.assertEqual(split.split_lot(10,D("100.00")),(20,D(100)))
        dividend = Action("example:div","ABC","DIVIDEND",day,day,dividend=D(".25"))
        self.assertEqual(dividend.entitlement(20),D(5))
        self.assertEqual(dividend.entitlement(0),D(0))

    def test_targets_and_opening_cost_assumptions(self):
        targets,capital = read_targets()
        self.assertEqual(len(targets),27)
        self.assertEqual(sum(capital.values()),10000000)
        self.assertEqual(fee_for(100,D("10.20")),D(1))
        self.assertEqual(fee_for(1000,D("10.20")),D(5))


if __name__=="__main__":
    unittest.main()
