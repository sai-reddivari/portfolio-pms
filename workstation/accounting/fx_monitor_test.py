"""Offline admission and reconciliation tests for the USD/JPY observer."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

from . import fx_monitor


def _clock(minute):
    return datetime(2026, 12, 16, 22, minute, tzinfo=UTC)


class ForwardObservationTest(TestCase):
    def setUp(self):
        frozen = fx_monitor._frozen()
        self.account = dict(cash_jpy="1500000", net_usd_units="0", last_exit_session=None)
        self.plan = dict(
            session="2026-12-16", next_session="2026-12-17", declared_at="2026-12-15T17:00:00Z",
            exit_recovery_through="2026-12-17T22:10:00Z", approved=True, supervised=True, quote_venue="OANDA",
        )
        self.forecast = dict(
            session="2026-12-16", next_session="2026-12-17", model="nw_catboost",
            model_sha256=frozen["source_sha256"]["model"], manifest_sha256=frozen["source_sha256"]["manifest"],
            score=frozen["threshold"], original_eligibility_passed=True,
            snapshot_at=_clock(2), completed_at=_clock(3), received_at=_clock(5),
            fmp_close=dict(session="2026-12-16", series="fmp.usdjpy.close", receipt_id="close", received_at=_clock(1)),
            input_evidence=[dict(field=field, receipt_id=field, available_at=_clock(0), received_at=_clock(1),
                                 eligible=True) for field in fx_monitor._features()],
        )
        self.quote = dict(
            instrument="USD_JPY", venue="OANDA", receipt_id="first", quoted_at=_clock(5),
            received_at=_clock(5), bid="150.00", ask="150.10", bid_size_usd="1000",
            ask_size_usd="1000", entitled=True, tradeable=True,
        )

    def test_forward_evidence_is_observation_only(self):
        reason, evidence = fx_monitor._forward_gate(_clock(5), self.account, self.plan, self.forecast, [self.quote])
        self.assertEqual(reason, "entry_evidence_qualified")
        self.assertEqual(evidence["receipt_id"], "first")
        self.assertEqual(evidence["ask_jpy_per_usd"], "150.10")
        self.assertNotIn("fill", evidence)

    def test_missing_or_late_forecast_and_daily_close(self):
        for forecast, reason in (
            (None, "no_forward_forecast"),
            (dict(self.forecast, received_at=_clock(6)), "late_or_future_forecast"),
            (dict(self.forecast, received_at=None), "missing_forecast_clock"),
            (dict(self.forecast, model_sha256="unknown"), "unverified_model_identity"),
            (dict(self.forecast, fmp_close=dict(self.forecast["fmp_close"], received_at=_clock(3))),
             "missing_or_late_daily_close_receipt"),
            (dict(self.forecast, input_evidence=self.forecast["input_evidence"][:-1]), "missing_frozen_input_evidence"),
            (dict(self.forecast, score="0.1"), "below_frozen_threshold"),
        ):
            with self.subTest(reason=reason):
                self.assertEqual(fx_monitor._forward_gate(_clock(6), self.account, self.plan, forecast,
                                                         [self.quote]), (reason, None))

    def test_quote_admission_fails_closed(self):
        for changes in (
            dict(tradeable=False), dict(entitled=False), dict(venue="other"), dict(quoted_at=_clock(4)),
            dict(received_at=_clock(7)), dict(ask_size_usd="999"), dict(ask="150.101"), dict(ask="NaN"),
            dict(bid="150.11"), dict(receipt_id=None),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(fx_monitor._forward_gate(
                    _clock(6), self.account, self.plan, self.forecast, [dict(self.quote, **changes)]),
                    ("no_verified_executable_quote", None))

    def test_session_window_and_cooldown(self):
        for clock, account, plan, reason in (
            (_clock(5), self.account, None, "no_predeclared_supervised_session"),
            (_clock(5), self.account, dict(self.plan, declared_at=_clock(0)), "no_predeclared_supervised_session"),
            (_clock(5), dict(self.account, net_usd_units="1000"), self.plan, "open_position_requires_exit_review"),
            (_clock(5), dict(self.account, last_exit_session=self.plan["session"]), self.plan,
             "same_session_exit_cooldown"),
            (_clock(7), self.account, self.plan, "no_verified_executable_quote"),
            (_clock(10), self.account, self.plan, "entry_window_closed"),
        ):
            with self.subTest(reason=reason):
                self.assertEqual(fx_monitor._forward_gate(clock, account, plan, self.forecast, [self.quote]),
                                 (reason, None))

    def test_absent_replay_preserves_explicit_coverage_and_requires_aware_now(self):
        with self.assertRaisesRegex(ValueError, "aware datetime"):
            fx_monitor.assess(None, datetime(2026, 12, 16, 22, 5))
        with patch.object(fx_monitor, "table_exists", return_value=False):
            status = fx_monitor.assess(None, _clock(5))
        self.assertEqual(status["reason"], "replay_ledger_unavailable")
        self.assertEqual(status["status"], "abstain")
        self.assertEqual([p["from_session"] for p in status["uncovered_periods"]],
                         ["2025-10-22", "2026-10-22", "2026-12-10"])
        self.assertEqual(len(json.loads(json.dumps(status))["uncovered_periods"]), 3)

    def test_funded_book_mismatch_blocks_forward_gate(self):
        frozen = fx_monitor._frozen()
        seed = dict(
            account_id=36, currency="JPY", booking_id=1, source=fx_monitor.SOURCE,
            event_date=date(2026, 12, 10), filled_at=None, funding=Decimal(1500000),
            principal=None, fee=None, historical_account_id=35, forward_account_id=36,
            instrument_id=11, model=fx_monitor.MODEL, threshold=Decimal(frozen["threshold"]),
            provenance=frozen["source_sha256"], first_session=date(2025, 10, 22), last_session=date(2026, 10, 21),
        )
        with (patch.object(fx_monitor, "table_exists", return_value=True),
              patch.object(fx_monitor, "rows", return_value=[seed])):
            status = fx_monitor.assess(None, _clock(5), session=self.plan, forecast=self.forecast, quotes=[self.quote])
        self.assertTrue(status["forward_account"]["reconciled"])
        self.assertEqual(status["forward_account"]["fill_count"], 0)
        self.assertEqual(status["forward_account"]["cash_jpy"], "1500000")
        self.assertEqual(status["reason"], "frozen_replay_mismatch")
        self.assertNotIn("quote_evidence", status)
