"""Read the retail book and value its positions using saved market marks."""
from decimal import Decimal

from ..accounting.booking import RETAIL


def retail_report(db):
    """Read a coherent ledger snapshot in one query; preserve money as decimal strings in JSON."""
    result = db.execute("""
        WITH book AS (
            SELECT p.portfolio_id,p.name AS portfolio,a.account_id,a.name AS account,
                   s.sleeve_id,s.name AS sleeve,a.currency
            FROM paper_book.portfolio p JOIN paper_book.account a USING (portfolio_id)
                 JOIN paper_book.sleeve s USING (portfolio_id)
            WHERE p.name=%s AND a.name='Paper Cash' AND s.name='Retail'
        ), activity AS (
            SELECT c.booking_id,c.cash_entry_id,c.kind,c.amount,b.event_date AS trade_date
            FROM paper_book.cash_entry c JOIN paper_book.booking b USING (booking_id)
            JOIN book USING (account_id)
        ), cash_rows AS (
            SELECT booking_id,cash_entry_id,kind,amount::text,trade_date FROM activity
        ), fills AS (
            SELECT f.booking_id,f.ticker,f.instrument_id,b.event_date AS trade_date,f.action,f.outcome,
                   f.quantity,f.price::text,f.fee::text,f.price_source,
                   c.amount::text AS principal,f.opening_outcome,f.opening_quantity,
                   (f.quantity-f.opening_quantity) AS closing_quantity,
                   (c.amount + f.opening_basis - f.fee - COALESCE((
                      SELECT sum(m.released_basis) FROM paper_book.lot_close m
                      WHERE m.closing_fill_id=f.booking_id
                   ),0))::text AS realized_pnl
            FROM paper_book.binary_fill f JOIN paper_book.booking b USING (booking_id)
            JOIN book USING (account_id,sleeve_id)
            JOIN paper_book.cash_entry c ON c.booking_id=f.booking_id AND c.kind='PRINCIPAL'
        ), holdings AS (
            SELECT p.instrument_id,p.ticker,p.outcome,p.quantity,p.cost_basis::text,
                   CASE WHEN p.outcome='YES' THEN p.quantity ELSE -p.quantity END AS yes_equivalent_quantity
            FROM paper_book.positions p JOIN book USING (account_id,sleeve_id)
        )
        SELECT to_jsonb(book) || jsonb_build_object(
            'cash', (SELECT COALESCE(sum(amount),0)::text FROM activity),
            'funding', (SELECT COALESCE(sum(amount),0)::text FROM activity WHERE kind='FUNDING'),
            'fees', (SELECT (-COALESCE(sum(amount),0))::text FROM activity WHERE kind='FEE'),
            'realized_pnl', (SELECT COALESCE(sum(realized_pnl::numeric),0)::text FROM fills),
            'cash_entries', COALESCE((SELECT jsonb_agg(to_jsonb(c) ORDER BY cash_entry_id) FROM cash_rows c),'[]'),
            'fills', COALESCE((SELECT jsonb_agg(to_jsonb(f) ORDER BY booking_id) FROM fills f),'[]'),
            'positions', COALESCE((SELECT jsonb_agg(to_jsonb(h) ORDER BY ticker) FROM holdings h),'[]')
        ) FROM book
    """, (RETAIL,)).fetchone()
    if result is None:
        raise LookupError("Retail paper portfolio is not booked")
    return result[0]


def valued_retail(db):
    db.execute("SELECT pg_advisory_xact_lock_shared(38041,1)")
    report = retail_report(db)
    net_assets = Decimal(report["cash"])
    complete = True
    for h in report["positions"]:
        row = db.execute("""SELECT i.title,j.through_at,b.period_end,b.revision,b.yes_bid,b.yes_ask,b.last_trade
            FROM paper_market.instrument i
            LEFT JOIN LATERAL (SELECT through_at FROM paper_market.history_request
                WHERE instrument_id=i.instrument_id ORDER BY through_at DESC LIMIT 1) j ON true
            LEFT JOIN LATERAL (SELECT * FROM paper_market.latest_daily_bars
                WHERE instrument_id=i.instrument_id AND period_end=j.through_at LIMIT 1) b ON true
            WHERE i.instrument_id=%s""", (h["instrument_id"],)).fetchone()
        title, cutoff, end, revision, bid, ask, last = row
        mark = None
        basis = "Missing price"
        if bid is not None and ask is not None and bid <= ask:
            mark, basis = (bid + ask) / 2, "Kalshi closing midpoint"
        elif last is not None:
            mark, basis = last, "Kalshi last trade in period"
        if mark is not None and h["outcome"] == "NO":
            mark = 1 - mark
        value = None if mark is None else mark * h["quantity"]
        h.update(title=title, mark=mark, mark_basis=basis, period_end=end, requested_end=cutoff,
                 revision=revision, yes_bid=bid, yes_ask=ask, last_trade=last, market_value=value,
                 pnl=None if value is None else value - Decimal(h["cost_basis"]))
        if value is None:
            complete = False
        else:
            net_assets += value
    report["nav"] = net_assets if complete else None
    report["pnl"] = net_assets - Decimal(report["funding"]) if complete else None
    return report
