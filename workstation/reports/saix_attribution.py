"""Reconstruct SAIX's daily cash, NAV and security P&L from its reported activity."""
from collections import defaultdict
from decimal import Decimal


def by_session(records):
    result = defaultdict(list)
    for record in records:
        result[record["effective_at"][:10]].append(record)
    return result


def daily_attribution(report):
    fills = by_session(report["fills"])
    capital = by_session(report["capital_events"])
    settlements = by_session(report["settlements"])
    shares = defaultdict(int)
    trade_cash = defaultdict(Decimal)
    last_security_pnl = defaultdict(Decimal)
    month_start_pnl = {}
    prev_nav = settled = unsettled = payable = Decimal(0)
    units = 0
    days = {}
    for snap in report["snapshots"]:
        day = snap["date"]
        opening_cash = settled + unsettled
        opening_settled = settled
        opening_units = units
        capital_cash = flow = purchases = sales = fees = Decimal(0)
        for event in capital[day]:
            cash_delta = Decimal(event["cash_delta"])
            debt_delta = Decimal(event["payable_delta"])
            flow += cash_delta - debt_delta
            capital_cash += cash_delta
            payable += debt_delta
            units += event["fund_shares_delta"]
        for fill in fills[day]:
            key, quantity = fill["instrument_id"], fill["quantity"]
            principal = -quantity * Decimal(fill["price"])
            fee = Decimal(fill["fee"])
            shares[key] += quantity
            trade_cash[key] += principal - fee
            purchases += min(0, principal)
            sales += max(0, principal)
            fees += fee
        transfers = sum((Decimal(s["cash_delta"]) for s in settlements[day]), Decimal(0))
        settled += capital_cash + transfers
        unsettled += purchases + sales - fees - transfers
        market_value = day_pnl = Decimal(0)
        security_pnl = {}
        for position in snap["positions"]:
            key = position["instrument_id"]
            value = shares[key] * Decimal(position["close"])
            market_value += value
            total = value + trade_cash[key]
            opening = last_security_pnl[key]
            month_opening = month_start_pnl.setdefault((day[:7], key), opening)
            security_pnl[key] = dict(itd_pnl=total, daily_pnl=total-opening, mtd_pnl=total-month_opening)
            day_pnl += total - opening
            last_security_pnl[key] = total
        cash = settled + unsettled
        nav = market_value + cash - payable
        reported_nav, reported_cash = Decimal(snap["nav"]), Decimal(snap["cash"])
        days[day] = dict(
            opening_cash=opening_cash, opening_settled=opening_settled, capital_cash=capital_cash,
            purchases=purchases, sales=sales, fees=fees, settled_movement=transfers,
            settled=settled, unsettled=unsettled, trade_date_cash=cash,
            cash_difference=reported_cash-cash, settled_difference=Decimal(snap["settled_cash"])-settled,
            unsettled_difference=Decimal(snap["unsettled_cash"])-unsettled,
            opening_nav=prev_nav, flow=flow, investment_pnl=day_pnl, closing_nav=nav,
            nav_difference=reported_nav-nav, bridge_difference=reported_nav-(prev_nav+flow+day_pnl),
            market_value=market_value, payable=payable,
            opening_units=opening_units, closing_units=units, unit_difference=snap["fund_shares"]-units,
            event_types=[event["kind"] for event in capital[day]], fills=len(fills[day]),
            security_pnl=security_pnl,
        )
        prev_nav = reported_nav
    return days

