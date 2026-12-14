"""Deterministic SAIX simulator. Reads workshop prices and exports proposals, fills and flows.

    python3 -m workstation.saix_replay --output /tmp/saix-replay.json

The settlement and position state in this module is temporary. Importers book the exported
economic events in their own transaction; the simulator never writes to a ledger.
"""
import argparse
import json
import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo
from statistics import stdev

from ..market_data.price_history import DATABASE, trading_days

D = Decimal
CENT = D("0.01")
START = "2026-09-30"
SUBSCRIPTION = "2026-11-02"
REDEMPTION = "2026-11-18"
OPENING = "2026-10-01"
CORRECTION_BAND = D("0.0005")
US_EASTERN = ZoneInfo("America/New_York")


def cents(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def next_session(day):
    d = date.fromisoformat(day) + timedelta(days=1)
    while not trading_days(d.isoformat(), d.isoformat()):
        d += timedelta(days=1)
    return d.isoformat()


def timestamp(day, phase):
    hour, minute = (9, 30) if phase == "open" else (16, 0)
    if phase == "close" and day in {"2026-11-27", "2026-12-24"}:
        hour = 13
    return datetime.combine(date.fromisoformat(day), time(hour, minute), US_EASTERN).isoformat()


def read_inputs(path=DATABASE, end="2026-12-02"):
    """Load the fixed ten-member inception basket and require the entire requested grid."""
    days = sorted(trading_days(START, end))
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        members = db.execute("""
            SELECT instrument_id, s.fmp_symbol, m.reference_shares, m.reference_close
            FROM benchmark_members m JOIN securities s USING(instrument_id)
            WHERE benchmark_id='Benchmark 1' AND reference_date=? AND m.currency='USD'
            ORDER BY instrument_id""", (START,)).fetchall()
        if len(members) != 10 or len({m[1] for m in members}) != 10 or any(m[2] != 20 for m in members):
            raise ValueError("Expected ten distinct USD equities with 20 reference shares each.")
        rows = db.execute("""
            SELECT p.price_date, p.instrument_id, p.price FROM closing_prices p
            JOIN benchmark_members m USING(instrument_id) WHERE m.benchmark_id='Benchmark 1'
            AND m.reference_date=? AND p.price_source='FMP' AND p.currency='USD'
            AND p.price_date BETWEEN ? AND ?""", (START, START, end))
        prices = {day: {} for day in days}
        for day, instrument, value in rows:
            price = D(str(value))
            if day not in prices or not price.is_finite() or price <= 0 or instrument in prices[day]:
                raise ValueError(f"Invalid dated price for {instrument} on {day}.")
            prices[day][instrument] = price
    symbols = {k: symbol for k, symbol, _, _ in members}
    for day, marks in prices.items():
        if marks.keys() != symbols.keys():
            raise ValueError(f"Incomplete closing prices for {day}.")
    if any(prices[START][k] != D(str(ref)) for k, _, _, ref in members):
        raise ValueError("Inception closes differ from the saved benchmark.")
    return symbols, prices


def read_open_close_inputs(path=DATABASE, end="2026-12-02", prices_database=None):
    """Validate each as-traded open and close against the dated fixed benchmark membership."""
    if prices_database is None:
        from ..market_data.daily_prices import PRICE_DATABASE
        prices_database = PRICE_DATABASE
    price_path = Path(prices_database)
    if not price_path.is_file():
        raise FileNotFoundError(f"SAIX requires locally loaded as-traded prices at {price_path}")
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        members = db.execute("""SELECT m.instrument_id,s.provider_symbol,m.reference_close,m.reference_shares
            FROM benchmark_members m JOIN securities s USING(instrument_id) WHERE m.benchmark_id='Benchmark 1'
            AND m.reference_date=? AND m.currency='USD' ORDER BY m.instrument_id""", (START,)).fetchall()
    symbols = {i:s for i,s,_,_ in members}
    if len(members) != 10 or len(set(symbols.values())) != 10 or any(q != 20 for _,_,_,q in members):
        raise ValueError("Expected ten unique members and 20 reference shares in the saved benchmark.")
    days = sorted(trading_days(START, end))
    opens, closes = {d:{} for d in days}, {d:{} for d in days}
    with closing(sqlite3.connect(price_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for k,sym,d,o,c in db.execute("""SELECT instrument_id,symbol,session,open,close FROM daily_price_data
                WHERE provider='FMP' AND price_basis='AS_TRADED' AND session BETWEEN ? AND ?""", (START, end)):
            if k not in symbols:
                continue
            if sym != symbols[k] or d not in opens or k in opens[d] or o is None or c is None:
                raise ValueError(f"Invalid SAIX as-traded price for {sym} on {d}")
            o,c = D(str(o)),D(str(c))
            if not o.is_finite() or not c.is_finite() or min(o,c) <= 0:
                raise ValueError(f"Invalid open or close for {sym} on {d}")
            opens[d][k], closes[d][k] = o,c
    if any(d.keys() != symbols.keys() for d in closes.values()):
        raise ValueError("Incomplete native open/close history for SAIX.")
    if any(closes[START][k] != D(str(ref)) for k,_,ref,_ in members):
        raise ValueError("As-traded inception closes do not reconcile to the saved benchmark.")
    return symbols, opens, closes


def fees(orders, prices):
    """Allocate each rounded daily fee component to orders by largest cent remainder."""
    raw = {}
    for k in sorted(orders):
        n = orders[k]
        if not n:
            continue
        qty = abs(n)
        value = prices[k] * qty
        raw[k] = {
            "commission": min(value * D(".01"), max(D(1), qty * D(".005"))),
            "cat": qty * D(".000003"),
            "sec": value * D(".0000206") if n < 0 else D(0),
            "taf": D(0),
        }
    result = {k: {} for k in raw}
    for component in ("commission", "cat", "sec", "taf"):
        amounts = {k: row[component] for k, row in raw.items()}
        floored = {k: (v // CENT) * CENT for k, v in amounts.items()}
        extras = int((cents(sum(amounts.values(), D(0))) - sum(floored.values(), D(0))) / CENT)
        by_remainder = sorted(amounts, key=lambda k: (floored[k] - amounts[k], k))
        for k in by_remainder[:extras]:
            floored[k] += CENT
        for k, value in floored.items():
            result[k][component] = value
    return result


def basket_cost(orders, marks):
    charges = fees(orders, marks)
    return sum((n * marks[k] for k, n in orders.items()), D(0)) + sum(
        (sum(parts.values()) for parts in charges.values()), D(0)
    )


def cap_purchases(proposed, marks, buying_power, priority):
    """Apply sales in full, then trim the least urgent buys to whole affordable units."""
    orders = dict(proposed)
    for k in reversed(priority):
        gap = basket_cost(orders, marks) - buying_power
        if gap <= 0:
            break
        if orders.get(k, 0) > 0:
            orders[k] -= min(orders[k], math.ceil(gap / marks[k]))
    return {k: n for k, n in orders.items() if n}


@dataclass
class State:
    holdings: dict
    settled: Decimal = D(0)
    unsettled: dict = field(default_factory=dict)  # settlement day -> signed trade cash
    payable: Decimal = D(0)
    shares: int = 0

    def trade_cash(self):
        return self.settled + sum(self.unsettled.values(), D(0))

    def free_cash(self):
        return self.trade_cash() - self.payable

    def nav(self, prices):
        return self.free_cash() + sum(n * prices[k] for k, n in self.holdings.items())


def deviations(state, prices):
    nav = state.nav(prices)
    basket = sum(prices.values())
    return {k: state.holdings[k] * p / nav - p / basket for k, p in prices.items()}


def plan(state, prices, policy):
    """Full replication targets the midpoint; cash-first trades to a 5 bp band."""
    nav = state.nav(prices)
    cash = state.free_cash()
    differences = deviations(state, prices)
    priority = sorted(prices, key=lambda k: (-abs(differences[k]), k))
    target = nav / sum(prices.values())
    midpoint = math.floor(target)
    orders = {k: midpoint - n for k, n in state.holdings.items()}
    if policy == "cash-first":
        # Preserve feasible holdings inside the band and deal first with the cash flow.
        for k, n in state.holdings.items():
            tolerance = nav * CORRECTION_BAND / prices[k]
            minimum = max(0, math.ceil(target - tolerance))
            maximum = math.floor(target + tolerance)
            desired = min(max(n, minimum), maximum) if minimum <= maximum else midpoint
            orders[k] = desired - n
        for k in priority:
            residual = cash - basket_cost(orders, prices)
            if residual <= nav * D(".0025"):
                break
            unused = midpoint - (state.holdings[k] + orders[k])
            orders[k] += max(0, min(unused, math.floor(residual / prices[k])))
    # Cover a redemption reserve including modeled fees. Use the decision-time ranking.
    for k in priority:
        deficit = basket_cost(orders, prices) - cash
        if deficit <= 0:
            break
        if cash < 0:
            available = state.holdings[k] + orders[k]
            orders[k] -= min(available, math.ceil(deficit / prices[k]))
    return cap_purchases(orders, prices, cash, priority), priority


def opening_plan(state, marks):
    q = math.floor(state.free_cash() / sum(marks.values()))
    while q > 0 and basket_cost(dict.fromkeys(marks, q), marks) > state.free_cash():
        q -= 1
    return dict.fromkeys(marks, q), sorted(marks)


def replay(symbols, history, policy="full-replication", *, opens=None, mark_source="FMP"):
    if policy not in {"full-replication", "cash-first"}:
        raise ValueError("Unknown SAIX policy.")
    prefix = f"SAIX:{policy}"
    state = State(dict.fromkeys(symbols, 0))
    output = {"version": 1, "portfolio_id": "SAIX", "source": "saix-paper", "mark_source": mark_source,
              "execution_basis": "next-session as-traded open" if opens is not None else "legacy close-only fixture",
              "account": "SAIX-USD", "sleeve": "replication", "policy": policy,
              "orders": [], "fills": [], "capital_events": [], "settlements": [],
              "snapshots": [], "exceptions": []}
    pending = None
    cumulative_fees = D(0)
    prior_nav = D(0)
    prior_unit_nav = None
    prior_basket = None
    cumulative_pnl = D(0)
    payable_earliest = "9999-12-31"
    opening_marks = history[START]

    def capital(day, kind, cash, units, debt, unit_price, **extra):
        state.settled += cash
        state.shares += units
        state.payable += debt
        output["capital_events"].append({
            "external_id": f"{prefix}:{day}:{kind}", "kind": kind,
            "effective_at": timestamp(day, "open" if kind == "redemption_payment" else "close"),
            "cash_delta": cash, "fund_shares_delta": units, "payable_delta": debt,
            "nav_per_share": unit_price, **extra})

    def proposal(day, fill_day, quantities, priority, reason, phase):
        result = []
        for rank, k in enumerate(priority):
            if quantities.get(k, 0):
                result.append({"external_id": f"{prefix}:{day}:{phase}:{k}:order", "decision_date": day,
                               "decision_at": timestamp(day, "close"), "eligible_date": fill_day,
                               "eligible_phase": phase, "reason": reason, "instrument_id": k,
                               "symbol": symbols[k], "quantity": quantities[k], "priority": rank,
                               "status": "pending"})
        output["orders"].extend(result)
        return result

    def execute(day, orders, marks, mark_day, phase):
        by_id = {o["instrument_id"]: o for o in orders}
        offered = {k: o["quantity"] for k, o in by_id.items()}
        if opens is not None and all(o["reason"] == "seed" for o in orders):
            # Opening orders were capped at the prior close. Scale the equal-share basket
            # down together if a higher opening auction leaves the original basket unfunded.
            affordable, _ = opening_plan(state, marks)
            accepted = {k:min(n, affordable[k]) for k,n in offered.items() if min(n, affordable[k]) > 0}
        else:
            accepted = cap_purchases(offered, marks, state.free_cash(), list(by_id))
        fee_lines = fees(accepted, marks)
        settle = next_session(day)
        total_fee = D(0)
        for k in sorted(by_id, key=lambda k: (offered[k] > 0, by_id[k]["priority"])):
            order = by_id[k]
            filled = accepted.get(k, 0)
            order.update(status="filled" if filled == offered[k] else "trimmed",
                         filled_quantity=filled, unfilled_quantity=offered[k]-filled)
            if not filled:
                continue
            parts = fee_lines[k]
            fee = sum(parts.values())
            total_fee += fee
            state.holdings[k] += filled
            if state.holdings[k] < 0:
                raise ValueError("Paper account cannot sell beyond its position.")
            trade_cash = -(filled * marks[k] + fee)
            state.unsettled[settle] = state.unsettled.get(settle, D(0)) + trade_cash
            output["fills"].append({"external_id": order["external_id"].replace(":order", ":fill"),
                                    "order_id": order["external_id"], "instrument_id": k,
                                    "symbol": symbols[k], "effective_at": timestamp(day, phase),
                                    "price_date": mark_day, "price_source": "FMP_AS_TRADED_OPEN" if opens is not None else mark_source,
                                    "quantity": filled, "price": marks[k], "fee": fee,
                                    "fees": parts, "trade_cash": trade_cash, "settle_on": settle})
        return total_fee

    for day in sorted(history):
        prices = history[day]
        flow = D(0)
        if day in state.unsettled:
            settled = state.unsettled.pop(day)
            state.settled += settled
            output["settlements"].append({"external_id":f"{prefix}:{day}:settlement",
                                          "effective_at":timestamp(day, "open"), "cash_delta":settled})
        if state.payable and day >= payable_earliest and state.settled >= state.payable:
            capital(day, "redemption_payment", -state.payable, 0, -state.payable, None)
        if pending:
            phase = pending[0]["eligible_phase"]
            if opens is None:
                mark_day = START if phase == "open" else day
                execution_marks = history[mark_day]
            else:
                mark_day, execution_marks = day, opens[day]
            cumulative_fees += execute(day, pending, execution_marks, mark_day, phase)
            if state.payable > 0 and state.free_cash() < 0:
                output["exceptions"].append({
                    "date": day, "reason": "redemption-reserve-short-after-fills",
                    "cash_shortfall": -state.free_cash(),
                    "action": "Queue further sales; pay only after enough cash settles."})
            pending = None
        if day == START:
            flow = D("10000000")
            capital(day, "seed", flow, 400000, D(0), D(25))
            qs, rank = opening_plan(state, opening_marks)
            pending = proposal(day, OPENING, qs, rank, "seed", "open")
        elif day == SUBSCRIPTION:
            before = state.nav(prices) / state.shares
            quantity = int(D("1000000") / before)
            flow = cents(before * quantity)
            capital(day, "subscription", flow, quantity, D(0), before,
                    cash_requested=D("1000000"), cash_returned=D("1000000") - flow)
        elif day == REDEMPTION:
            before = state.nav(prices) / state.shares
            amount = cents(before * 10000)
            flow = -amount
            capital(day, "redemption", D(0), -10000, amount, before)
            payable_earliest = next_session(next_session(day))
        nav = state.nav(prices)
        unit_nav = nav / state.shares
        dev = deviations(state, prices)
        nav_cash = state.trade_cash()
        free_cash = state.free_cash()
        if day != START:
            triggers = []
            if flow:
                triggers.append("capital-event")
            if max(abs(x) for x in dev.values()) >= D(".001"):
                triggers.append("10bp-weight-gap")
            if free_cash >= nav * D(".0025"):
                triggers.append("25bp-cash")
            if free_cash < 0:
                triggers.append("unfunded-redemption")
            if triggers:
                qs, rank = plan(state, prices, policy)
                projected_nav = nav - sum((sum(p.values()) for p in fees(qs, prices).values()), D(0))
                residual = max(abs((state.holdings[k] + qs.get(k, 0)) * prices[k] / projected_nav
                                   - prices[k] / sum(prices.values())) for k in prices)
                if residual > CORRECTION_BAND:
                    output["exceptions"].append({"date": day, "reason": "proposal-exceeds-5bp-band",
                                                 "max_active_bp": residual*10000})
                pending = proposal(day, next_session(day), qs, rank, "+".join(triggers), "open" if opens is not None else "close")
        pnl = nav - prior_nav - flow
        cumulative_pnl += pnl
        basket = sum(prices.values()) * 20
        output["snapshots"].append({
            "date": day, "portfolio_id": "SAIX", "nav": nav, "fund_shares": state.shares,
            "nav_per_share": unit_nav, "settled_cash": state.settled, "unsettled_cash": nav_cash-state.settled,
            "cash": nav_cash, "payable": state.payable, "free_cash": free_cash, "flow": flow,
            "pnl": pnl, "cumulative_pnl": cumulative_pnl, "fees_to_date": cumulative_fees,
            "benchmark_value": basket, "portfolio_return": unit_nav / prior_unit_nav - 1 if prior_unit_nav else None,
            "benchmark_return": basket / prior_basket - 1 if prior_basket else None,
            "max_abs_active_bp": max(abs(x) for x in dev.values()) * 10000,
            "positions": [{"instrument_id": k, "symbol": symbols[k], "quantity": state.holdings[k],
                           "close": prices[k], "value": state.holdings[k] * prices[k],
                           "active_bp": dev[k] * 10000} for k in sorted(prices)],
        })
        prior_nav, prior_unit_nav, prior_basket = nav, unit_nav, basket
    sessions = output["snapshots"]
    active_returns = [s["portfolio_return"] - s["benchmark_return"]
                      for s in sessions if s["portfolio_return"] is not None]
    # Omit cash-only inception when measuring post-investment exposure deviations.
    closing = sessions[-1]
    output["summary"] = {
        "sessions": len(sessions), "filled_orders": len(output["fills"]),
        "pending_orders": sum(o["status"] == "pending" for o in output["orders"]),
        "gross_traded_usd": sum(abs(f["quantity"])*f["price"] for f in output["fills"]),
        "fees_usd": cumulative_fees, "closing_nav": closing["nav"],
        "closing_unit_nav": closing["nav_per_share"], "cash": closing["cash"],
        "fund_return": closing["nav_per_share"]/D(25) - 1,
        "benchmark_return": closing["benchmark_value"]/sessions[0]["benchmark_value"] - 1,
        "realized_daily_tracking_error_annualized":
            stdev(active_returns)*D(252).sqrt() if len(active_returns) > 1 else None,
        "max_post_investment_abs_active_bp":
            max((s["max_abs_active_bp"] for s in sessions[1:]), default=None),
    }
    return output


def run_replay(database=DATABASE, end="2026-12-02", policy="full-replication"):
    """Replay real workshop prices; Decimal fields serialize losslessly as JSON strings."""
    symbols, opens, history = read_open_close_inputs(database, end)
    return replay(symbols, history, policy, opens=opens)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DATABASE)
    parser.add_argument("--end", default="2026-12-02")
    parser.add_argument("--policy", choices=["full-replication", "cash-first", "both"], default="both")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    symbols, opens, history = read_open_close_inputs(args.database, args.end)
    policies = ["full-replication", "cash-first"] if args.policy == "both" else [args.policy]
    data = {"schema": "saix-paper-replay/v1", "input": "workshop FMP price-return history",
            "usage": "Each run is an alternative complete paper book. Import only one policy per account.",
            "assumptions": ["Orders use prior session closes and fill at the next as-traded open",
                            "Fixed basket, no splits, dividends or interest; no additional slippage",
                            "Sales and purchases net for settlement on the next equity session; redemption payable reserved",
                            "If a sale falls short at the next open, queue fresh sales before paying the full redemption",
                            "One order per stock per basket; component fees rounded half up per day",
                            "USD capital cash and redemption liabilities rounded to cents"],
            "runs": [replay(symbols, history, p, opens=opens) for p in policies]}
    args.output.write_text(json.dumps(data, indent=2, default=str, allow_nan=False) + "\n")
    print(f"Wrote {len(policies)} replay(s) and {len(history)} sessions to {args.output}")


if __name__ == "__main__":
    main()
