"""Units and missing marks in book-level and filtered subtotals."""
import unittest
from decimal import Decimal

from .book import aggregate_rows, grid


class BookTotalsTest(unittest.TestCase):
    def test_distinct_funds_and_missing_mark(self):
        rows = [
            dict(portfolio_id=1, instrument_id=1, weight=.5, market_value=100, quantity=2),
            dict(portfolio_id=2, instrument_id=2, weight=.2, market_value=None, quantity=3),
        ]
        totals = aggregate_rows(rows, trades=False)
        self.assertNotIn("weight", totals)
        self.assertNotIn("quantity", totals)
        self.assertEqual(totals["market_value"], "Pending")

    def test_same_fund_filtered_weight(self):
        rows = [dict(portfolio_id=1, instrument_id=i, weight=Decimal(".22"), market_value=20,
                     accrued_interest=None, interest_status="N/A") for i in (1,2)]
        result = aggregate_rows(rows, trades=False)
        self.assertEqual(result["weight"], "44.00%")
        self.assertEqual(result["market_value"], "$40.00")
        self.assertNotIn("accrued_interest", result)

    def test_trade_fees_keep_native_currency(self):
        rows = [dict(currency="JPY", fee=180, principal=-1000, instrument_id=1, quantity=10),
                dict(currency="USD", fee=2, principal=-20, instrument_id=2, quantity=1)]
        result = grid(rows, trades=True, offline=True)
        self.assertIn("Filtered total · JPY", result)
        self.assertIn("Filtered total · USD", result)
        self.assertIn('class="num">¥180.00</td>', result)
        self.assertIn('class="num">$2.00</td>', result)
