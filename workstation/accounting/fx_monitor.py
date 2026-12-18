"""Observe the frozen USD/JPY replay and screen supplied forward evidence without trading."""

import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from zoneinfo import ZoneInfo

from ..reports.positions_common import rows, table_exists
from ..reports.usdjpy_research import model_research
from .strategy import FX_PORTFOLIO
from .usdjpy import FORWARD_START, SOURCE, SUMMARY

NY = ZoneInfo("America/New_York")
MODEL = "nw_catboost"
SIZE = Decimal(1000)
FEE = Decimal(10)
MAX_ENTRY_SPREAD = Decimal("0.10")
MAX_QUOTE_AGE = timedelta(seconds=60)
ZERO = Decimal(0)

# Read both accounts in one statement so a concurrent append cannot change
# their relative cutoffs between queries.
LEDGER = """
    SELECT r.*, a.account_id, a.currency, b.booking_id, b.source, b.event_date,
        f.instrument_id AS fill_instrument, f.filled_at, f.usd_quantity,
        f.jpy_per_usd, f.fee_jpy, f.opening_booking_id,
        c.funding, c.principal, c.fee
    FROM paper_book.fx_replay r
    JOIN paper_book.portfolio p USING (portfolio_id)
    JOIN paper_book.account a ON a.portfolio_id = r.portfolio_id
        AND a.account_id IN (r.historical_account_id, r.forward_account_id)
    LEFT JOIN paper_book.booking b ON b.account_id = a.account_id
        AND b.event_date <= %(day)s AND b.recorded_at <= %(now)s
    LEFT JOIN paper_book.fx_spot_fill f USING (booking_id)
    LEFT JOIN LATERAL (
        SELECT max(amount) FILTER (WHERE kind = 'FUNDING') AS funding,
            max(amount) FILTER (WHERE kind = 'PRINCIPAL') AS principal,
            max(amount) FILTER (WHERE kind = 'FEE') AS fee
        FROM paper_book.cash_entry WHERE booking_id = b.booking_id
    ) c ON true
    WHERE p.name = %(portfolio)s
    ORDER BY f.filled_at NULLS FIRST, b.booking_id
"""


@lru_cache(maxsize=1)
def _frozen():
    return json.loads(SUMMARY.read_text())


@lru_cache(maxsize=1)
def _features():
    catalog = model_research()
    inputs = [field for family in catalog["families"] for field in family["features"]]
    return tuple(item["name"] for item in sorted(inputs, key=lambda item: item["order"]))


def _timestamp(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, datetime) and value.utcoffset() is not None:
        return value.astimezone(UTC)
    return None


def _decimal(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        value = Decimal(str(value))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def _clock(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), NY)


def _audit_account(bookings, now, *, historical):
    cash = funding = units = ZERO
    fill_count = round_trips = funding_count = 0
    opening = last_exit = None
    errors = set()
    for leg in bookings:
        if leg["currency"] != "JPY":
            errors.add("unexpected_currency")
        if leg["booking_id"] is None:
            continue
        if historical and leg["source"] != SOURCE:
            errors.add("unexpected_replay_source")
        for amount in (leg["funding"], leg["principal"], leg["fee"]):
            cash += amount if amount is not None else ZERO
        if leg["funding"] is not None:
            funding_count += 1
            funding += leg["funding"]
        filled = leg["filled_at"]
        if filled is None:
            if leg["funding"] is None or leg["principal"] is not None or leg["fee"] is not None:
                errors.add("cash_without_matching_fx_fill")
            if leg["funding"] is not None and not historical and leg["event_date"] != FORWARD_START:
                errors.add("unexpected_funding_date")
            continue
        fill_count += 1
        quantity = leg["usd_quantity"]
        units += quantity
        if (filled > now or filled.astimezone(NY).date() != leg["event_date"]
                or leg["fill_instrument"] != leg["instrument_id"]):
            errors.add("fill_outside_ledger_cutoff_or_instrument")
        if (leg["funding"] is not None or leg["principal"] != -quantity * leg["jpy_per_usd"]
                or leg["fee"] != -leg["fee_jpy"] or leg["fee_jpy"] != FEE):
            errors.add("fill_cash_or_fee_mismatch")
        if not historical and leg["source"] == SOURCE:
            errors.add("replay_source_in_forward_account")
        if quantity > ZERO:
            if opening is not None or quantity != SIZE or last_exit == leg["event_date"]:
                errors.add("overlapping_or_ineligible_entry")
            opening = leg["booking_id"]
        else:
            if opening is None or leg["opening_booking_id"] != opening or quantity != -SIZE:
                errors.add("exit_without_matching_full_entry")
            else:
                round_trips += 1
                opening = None
            last_exit = leg["event_date"]
    if funding_count != 1 or funding != Decimal(_frozen()["cases"]["signal"]["starting_jpy"]):
        errors.add("seed_funding_mismatch")
    if cash < ZERO:
        errors.add("negative_cash")
    return dict(
        account_id=bookings[0]["account_id"] if bookings else None,
        reconciled=not errors,
        issues=sorted(errors),
        cash_jpy=format(cash.normalize(), "f"),
        funding_jpy=format(funding.normalize(), "f"),
        net_usd_units=format(units.normalize(), "f"),
        fill_count=fill_count,
        round_trips=round_trips,
        last_exit_session=last_exit.isoformat() if last_exit else None,
    )


def _forward_gate(now, account, session, forecast, quotes):
    """Screen structured evidence only. An eligible quote never represents a fill."""
    now = now.astimezone(UTC)
    session_day = now.astimezone(NY).date()
    if Decimal(account["net_usd_units"]) != ZERO:
        return "open_position_requires_exit_review", None
    if account["last_exit_session"] == session_day.isoformat():
        return "same_session_exit_cooldown", None
    if not isinstance(session, dict) or not session:
        return "no_predeclared_supervised_session", None
    if session.get("session") != session_day.isoformat():
        return "session_not_covered", None
    try:
        horizon_day = date.fromisoformat(session.get("next_session", ""))
    except (TypeError, ValueError):
        return "unproven_exit_horizon", None
    observed_at = _clock(session_day, 17)
    decision_at = _clock(session_day, 17, 5)
    entry_end = min(_clock(session_day, 17, 10), _clock(horizon_day, 17))
    declaration = _timestamp(session.get("declared_at"))
    recovery_end = _timestamp(session.get("exit_recovery_through"))
    if (horizon_day <= session_day or recovery_end is None or recovery_end <= _clock(horizon_day, 17)):
        return "unproven_exit_horizon", None
    if (declaration is None or declaration >= observed_at or declaration > now
            or session.get("approved") is not True or session.get("supervised") is not True
            or not session.get("quote_venue")):
        return "no_predeclared_supervised_session", None

    if not isinstance(forecast, dict) or not forecast:
        return "no_forward_forecast", None
    pinned = _frozen()
    if (forecast.get("model") != MODEL or forecast.get("model_sha256") != pinned["source_sha256"]["model"]
            or forecast.get("manifest_sha256") != pinned["source_sha256"]["manifest"]):
        return "unverified_model_identity", None
    if forecast.get("session") != session_day.isoformat() or forecast.get("next_session") != horizon_day.isoformat():
        return "forecast_session_mismatch", None
    score = _decimal(forecast.get("score"))
    if score is None or not ZERO <= score <= 1 or forecast.get("original_eligibility_passed") is not True:
        return "ineligible_forecast", None
    snapshot = _timestamp(forecast.get("snapshot_at"))
    completed = _timestamp(forecast.get("completed_at"))
    delivered = _timestamp(forecast.get("received_at"))
    if not all((snapshot, completed, delivered)):
        return "missing_forecast_clock", None
    if not observed_at <= snapshot <= completed <= delivered <= decision_at or delivered > now:
        return "late_or_future_forecast", None
    close = forecast.get("fmp_close") or {}
    if not isinstance(close, dict):
        return "missing_or_late_daily_close_receipt", None
    close_received = _timestamp(close.get("received_at"))
    if (close.get("session") != session_day.isoformat() or close.get("series") != "fmp.usdjpy.close"
            or not close.get("receipt_id") or close_received is None
            or not observed_at <= close_received <= snapshot):
        return "missing_or_late_daily_close_receipt", None
    inputs = forecast.get("input_evidence")
    if not isinstance(inputs, list) or any(not isinstance(item, dict) for item in inputs):
        return "missing_frozen_input_evidence", None
    if tuple(item.get("field") for item in inputs) != _features():
        return "missing_frozen_input_evidence", None
    for item in inputs:
        published = _timestamp(item.get("available_at"))
        received = _timestamp(item.get("received_at"))
        if (item.get("eligible") is not True or not item.get("receipt_id")
                or published is None or received is None or not published <= received <= snapshot):
            return "unproven_or_late_input", None
    if score < Decimal(pinned["threshold"]):
        return "below_frozen_threshold", None
    if now < decision_at:
        return "decision_window_pending", None
    if now >= entry_end:
        return "entry_window_closed", None

    eligible = []
    for quote in quotes:
        if not isinstance(quote, dict):
            continue
        quoted = _timestamp(quote.get("quoted_at"))
        received = _timestamp(quote.get("received_at"))
        bid, ask, bid_size, ask_size = (_decimal(quote.get(key)) for key in
                                      ("bid", "ask", "bid_size_usd", "ask_size_usd"))
        if (quote.get("instrument") != "USD_JPY" or quote.get("venue") != session["quote_venue"]
                or not isinstance(quote.get("receipt_id"), str) or not quote["receipt_id"]
                or quote.get("entitled") is not True or quote.get("tradeable") is not True
                or quoted is None or received is None or not decision_at <= quoted <= received <= now
                or now - quoted > MAX_QUOTE_AGE or None in (bid, ask, bid_size, ask_size)
                or not ZERO < bid < ask or ask-bid > MAX_ENTRY_SPREAD
                or min(bid_size, ask_size) < SIZE):
            continue
        eligible.append((received, quote["receipt_id"], ask))
    if not eligible:
        return "no_verified_executable_quote", None
    received, receipt, ask = min(eligible)
    if Decimal(account["cash_jpy"]) < SIZE * ask + FEE:
        return "insufficient_jpy_funding", None
    return "entry_evidence_qualified", dict(
        receipt_id=receipt, received_at=received.isoformat(), ask_jpy_per_usd=str(ask),
        session=session_day.isoformat(), decision_at=decision_at.isoformat(),
        entry_deadline=entry_end.isoformat(), exit_horizon=_clock(horizon_day, 17).isoformat(),
    )


def assess(db, now, *, session=None, forecast=None, quotes=()):
    """Return a read-only scheduler status as of an explicit aware timestamp.

    The default observer has no forward evidence adapter. Optional records let
    callers screen received artifacts without persisting a decision or a trade.
    """
    now = _timestamp(now) if isinstance(now, datetime) else None
    if now is None:
        raise ValueError("USD/JPY assessment requires an aware datetime")
    local_day = now.astimezone(NY).date()
    frozen = _frozen()
    expected = frozen["cases"]["signal"]
    periods = [dict(
        kind="historical_live_quote_and_delivery_coverage",
        from_session=frozen["first_decision"],
        through_session=frozen["last_observed_exit_endpoint"],
        reason="reserved_year_reference_replay_only",
    )]
    historical_end = date.fromisoformat(frozen["last_observed_exit_endpoint"])
    if local_day > historical_end:
        periods.append(dict(
            kind="post_holdout_to_forward_funding",
            from_session=(historical_end + timedelta(days=1)).isoformat(),
            through_session=min(local_day, FORWARD_START - timedelta(days=1)).isoformat(),
            reason="no_replay_or_forward_evidence",
        ))
    if local_day >= FORWARD_START and not session:
        periods.append(dict(
            kind="forward_observation",
            from_session=FORWARD_START.isoformat(),
            through_as_of=now.isoformat(),
            reason="no_supervised_calendar_or_forward_evidence_connected",
        ))

    result = dict(
        instrument="USD/JPY", mode="observe_only", as_of=now.isoformat(),
        market_session=local_day.isoformat(), status="abstain", reason="replay_ledger_unavailable",
        historical_replay=None, forward_account=None, uncovered_periods=periods,
        forward_evidence=dict(session_supplied=bool(session), forecast_supplied=bool(forecast),
                              quote_count=len(quotes)),
    )
    ledger = rows(db, LEDGER, dict(day=local_day, now=now, portfolio=FX_PORTFOLIO)) if table_exists(
        db, "paper_book.fx_replay") else []
    if not ledger:
        return result
    metadata = ledger[0]
    historical = _audit_account(
        [leg for leg in ledger if leg["account_id"] == metadata["historical_account_id"]],
        now, historical=True,
    )
    forward = _audit_account(
        [leg for leg in ledger if leg["account_id"] == metadata["forward_account_id"]],
        now, historical=False,
    )
    verified = (
        historical["reconciled"]
        and historical["round_trips"] == expected["trades"]
        and historical["fill_count"] == 2 * expected["trades"]
        and Decimal(historical["cash_jpy"]) == Decimal(expected["ending_jpy"])
        and Decimal(historical["net_usd_units"]) == ZERO
        and metadata["model"] == MODEL
        and metadata["threshold"] == Decimal(frozen["threshold"])
        and metadata["provenance"] == frozen["source_sha256"]
        and metadata["first_session"].isoformat() == frozen["first_decision"]
        and metadata["last_session"] == historical_end
    )
    if historical["reconciled"] and not verified:
        historical["issues"].append("frozen_replay_totals_or_metadata_mismatch")
    historical.update(reconciled=verified, policy="delayed_reference_price_simulation",
                      model=MODEL, threshold=frozen["threshold"], verified_live_fills=0,
                      expected_round_trips=expected["trades"], expected_fill_count=2*expected["trades"],
                      expected_ending_cash_jpy=format(Decimal(expected["ending_jpy"]).normalize(), "f"))
    result.update(historical_replay=historical, forward_account=forward)
    if local_day <= historical_end:
        result["reason"] = "frozen_replay_endpoint_not_elapsed"
    elif not verified:
        result["reason"] = "frozen_replay_mismatch"
    elif local_day < FORWARD_START:
        result["reason"] = "forward_account_not_yet_funded"
    elif not forward["reconciled"]:
        result["reason"] = "forward_account_mismatch"
    else:
        reason, evidence = _forward_gate(now, forward, session, forecast, quotes)
        result["reason"] = reason
        if evidence:
            result.update(status="observation_qualified", quote_evidence=evidence)
        elif session:
            periods.append(dict(kind="forward_decision_or_execution", session=local_day.isoformat(),
                                through_as_of=now.isoformat(), reason=reason))
    return result
