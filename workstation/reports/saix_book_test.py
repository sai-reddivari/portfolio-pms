"""Offline regression tests for SAIX book extensions and the policy comparison."""
from contextlib import ExitStack
from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import MagicMock, patch

from . import saix_book as book
from ..strategies.saix import OPENING, START, replay
from ..web import routes


class SaixExtensionTests(TestCase):
    def setUp(self):
        self.ids = 1, 2, 3
        self.symbols = {k: f"EQ{k}" for k in range(1, 11)}
        self.closes = {day: {k: Decimal(100 + k) for k in self.symbols} for day in (START, OPENING)}
        self.opens = self.closes.copy()
        self.prefix = replay(self.symbols, {START: self.closes[START]}, opens=self.opens)
        self.full = replay(self.symbols, self.closes, opens=self.opens)
        self.db = MagicMock()
        self.db.execute.return_value.fetchone.return_value = (1,)
        self.db.execute.return_value.__iter__.side_effect = lambda: iter(
            (k, symbol, 20, self.closes[START][k]) for k, symbol in self.symbols.items()
        )

    def model_at(self, day, model):
        return (*self.ids, 4, "Benchmark 1", date.fromisoformat(START), date.fromisoformat(day),
                book._decision(model))

    def extension(self, saved, previous_model):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(book, "read_open_close_inputs",
                                         return_value=(self.symbols, self.opens, self.closes)))
        stack.enter_context(patch.object(book, "_booked_run", return_value=self.model_at(saved, previous_model)))
        stack.enter_context(patch.object(book, "booked_report", side_effect=[previous_model, self.full]))
        verify = stack.enter_context(patch.object(book, "_verify_replay"))
        fill = stack.enter_context(patch.object(book, "book_listed_fill", return_value=123))
        return verify, fill

    def writes(self):
        return [(sql, params) for (sql, params), _ in self.db.execute.call_args_list
                if sql.startswith(("INSERT", "UPDATE"))]

    def test_pending_orders_book_only_at_the_new_session(self):
        verify, fill = self.extension(START, self.prefix)
        result = book.extend_reference(self.db, date.fromisoformat(OPENING))

        self.assertEqual(result, self.full)
        self.assertEqual(verify.call_args_list[0].args[3], self.prefix)
        self.assertEqual(verify.call_args_list[1].args[3], self.full)
        self.assertEqual(fill.call_count, len(self.full["fills"]))
        self.assertGreater(fill.call_count, 0)
        self.assertTrue(all(call.args[6] == date.fromisoformat(OPENING) for call in fill.call_args_list))
        self.assertEqual(len(self.writes()), fill.call_count + 2)
        self.assertEqual(self.writes()[-2][1][1], OPENING)
        cutoff, decision, portfolio = self.writes()[-1][1]
        self.assertEqual((cutoff, portfolio), (OPENING, self.ids[0]))
        self.assertEqual(decision.obj, book._decision(self.full))

    def test_retry_verifies_published_cutoff_without_writes(self):
        verify, fill = self.extension(OPENING, self.full)
        self.assertEqual(book.extend_reference(self.db, OPENING), self.full)
        verify.assert_called_once()
        fill.assert_not_called()
        self.assertEqual(self.writes(), [])

    def test_post_append_verification_failure_escapes_transaction(self):
        verify, _ = self.extension(START, self.prefix)
        verify.side_effect = [None, ValueError("SAIX booked snapshots differ from replay.")]
        with self.assertRaisesRegex(ValueError, "snapshots differ"):
            book.extend_reference(self.db, OPENING)
        self.assertTrue(self.writes())
        self.assertIs(self.db.transaction.return_value.__exit__.call_args.args[0], ValueError)

    def test_revised_historical_close_fails_before_append(self):
        _, fill = self.extension(START, self.prefix)
        self.closes[START][1] *= 2
        self.db.execute.return_value.__iter__.side_effect = lambda: iter(
            (k, symbol, 20, Decimal(100 + k)) for k, symbol in self.symbols.items()
        )
        with self.assertRaisesRegex(ValueError, "benchmark members do not match"):
            book.extend_reference(self.db, OPENING)
        fill.assert_not_called()
        self.assertEqual(self.writes(), [])

    def test_stored_decision_mismatch_fails_before_append(self):
        verify, fill = self.extension(START, self.prefix)
        *identity, decision = book._booked_run.return_value
        decision["orders"] = []
        book._booked_run.return_value = (*identity, decision)
        with self.assertRaisesRegex(ValueError, "booked decisions differ"):
            book.extend_reference(self.db, OPENING)
        verify.assert_not_called()
        fill.assert_not_called()
        self.assertEqual(self.writes(), [])

    def test_unexpected_booking_is_rejected_even_if_snapshots_match(self):
        report = dict(self.prefix, snapshots=book._json_record(self.prefix["snapshots"]))
        seed = self.prefix["capital_events"][0]
        funding = (book.SOURCE, seed["external_id"], date.fromisoformat(START), None, "FUNDING", seed["cash_delta"])
        self.db.execute.return_value.__iter__.side_effect = lambda: iter([funding])
        book._verify_replay(self.db, self.ids, report, self.prefix)
        self.db.execute.return_value.__iter__.side_effect = lambda: iter(
            [funding, ("UNRELATED", "missing-detail", date.fromisoformat(START), None, None, None)]
        )
        with self.assertRaisesRegex(ValueError, "account bookings or cash entries differ"):
            book._verify_replay(self.db, self.ids, report, self.prefix)

    def test_alternate_replay_uses_same_booked_sessions(self):
        db = MagicMock()
        model = dict(self.full, booking_portfolio_id=self.ids[0])
        with (patch.object(book, "_booked_run", return_value=self.model_at(OPENING, self.full)),
              patch.object(book, "booked_report", return_value=model),
              patch.object(routes, "position_report", return_value={"positions": []}),
              patch("workstation.strategies.saix.read_open_close_inputs",
                    return_value=(self.symbols, self.opens, self.closes)) as native_prices):
            official = routes.saix_report(db, "full-replication")
            alternate = routes.saix_report(db, "cash-first")
        self.assertEqual(alternate["policy"], "cash-first")
        self.assertEqual([s["date"] for s in alternate["snapshots"]], [s["date"] for s in official["snapshots"]])
        self.assertEqual(native_prices.call_args.args[1], OPENING)
