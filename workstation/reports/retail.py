"""Read the retail book and value its positions using saved market marks."""
from decimal import Decimal

from psycopg.rows import dict_row

from ..accounting.booking import RETAIL
from ..accounting.valuation import binary_mark, perp_valuation, position_value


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
            SELECT f.booking_id,f.ticker,f.instrument_id,b.event_date AS trade_date,s.name AS sleeve,b.sleeve_id,
                   CASE WHEN b.source='KALSHI_PAPER_SETTLEMENT' THEN 'SETTLE' ELSE f.action END AS action,f.outcome,
                   f.quantity,f.price::text,f.fee::text,f.price_source,
                   c.amount::text AS principal,f.opening_outcome,f.opening_quantity,
                   (f.quantity-f.opening_quantity) AS closing_quantity,
                   (c.amount + f.opening_basis - f.fee - COALESCE((
                      SELECT sum(m.released_basis) FROM paper_book.lot_close m
                      WHERE m.closing_fill_id=f.booking_id
                   ),0))::text AS realized_pnl
            FROM paper_book.binary_fill f JOIN paper_book.booking b USING (booking_id)
            JOIN book USING (account_id)
            JOIN paper_book.sleeve s ON s.sleeve_id=b.sleeve_id
            JOIN paper_book.cash_entry c ON c.booking_id=f.booking_id AND c.kind='PRINCIPAL'
        ), holdings AS (
            SELECT p.instrument_id,p.ticker,p.outcome,p.quantity,p.cost_basis::text,sl.name AS sleeve,p.sleeve_id,
                   CASE WHEN p.outcome='YES' THEN p.quantity ELSE -p.quantity END AS yes_equivalent_quantity
            FROM paper_book.positions p JOIN book USING (account_id)
            JOIN paper_book.sleeve sl ON sl.sleeve_id=p.sleeve_id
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
    has_quotes=db.execute("SELECT to_regclass('paper_market.binary_quote') IS NOT NULL").fetchone()[0]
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
        # Today’s paper trades can be priced intraday while their EOD history request is pending.
        if has_quotes:
            quote=db.execute("""SELECT observed_at,yes_bid,yes_ask FROM paper_market.binary_quote
                WHERE instrument_id=%s AND yes_bid IS NOT NULL AND yes_ask IS NOT NULL
                  AND observed_at<=clock_timestamp() ORDER BY observed_at DESC LIMIT 1""",(h["instrument_id"],)).fetchone()
            if quote and (end is None or quote[0]>end):
                end,bid,ask=quote
                revision,last=None,None
        mark,method = binary_mark(bid,ask,last,h["outcome"])
        basis = {"missing":"Missing price", "last":"Kalshi last trade in period",
                 "midpoint":"Kalshi closing midpoint" if revision is not None else "Kalshi observed book midpoint"}[method]
        value,unrealized = position_value(h["quantity"],Decimal(h["cost_basis"]),mark)
        h.update(title=title, mark=mark, mark_basis=basis, period_end=end, requested_end=cutoff,
                 revision=revision, yes_bid=bid, yes_ask=ask, last_trade=last, market_value=value,
                 pnl=unrealized)
        if value is None:
            complete = False
        else:
            net_assets += value
    report["free_cash"]=Decimal(report["cash"])
    report.update(perp_positions=[],margin_cash=Decimal(0))
    if db.execute("SELECT to_regclass('paper_book.perp_fill') IS NOT NULL").fetchone()[0]:
        with db.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT f.*,a.name AS account,s.name AS sleeve,b.account_id,b.sleeve_id,
                 k.mark,k.observed_at AS marked_at,k.mark_basis,COALESCE(u.funding,0) AS funding
                 FROM paper_book.perp_fill f JOIN paper_book.booking b USING(booking_id)
                 JOIN paper_book.account a USING(account_id) JOIN paper_book.sleeve s USING(sleeve_id)
                 LEFT JOIN LATERAL (SELECT * FROM paper_market.perp_mark WHERE instrument_id=f.instrument_id AND observed_at<=statement_timestamp()
                                    ORDER BY observed_at DESC LIMIT 1) k ON true
                 LEFT JOIN LATERAL (SELECT sum(amount) AS funding FROM paper_book.perp_funding
                                    WHERE opening_booking_id=f.booking_id) u ON true
                 WHERE b.portfolio_id=%s ORDER BY f.opened_at,f.booking_id""",(report["portfolio_id"],))
            perps=cur.fetchall()
            cur.execute("""SELECT COALESCE(sum(c.amount),0) AS cash,
                        -COALESCE(sum(c.amount) FILTER (WHERE c.kind='FEE'),0) AS fees
                        FROM paper_book.cash_entry c JOIN paper_book.booking b USING(booking_id)
                        JOIN paper_book.account a USING(account_id) WHERE b.portfolio_id=%s AND a.name='Paper Isolated Margin'""",
                        (report["portfolio_id"],))
            margin=cur.fetchone()
            cur.execute("""SELECT b.booking_id,c.cash_entry_id,c.kind,c.amount::text,b.event_date AS trade_date,a.name AS account
                        FROM paper_book.cash_entry c JOIN paper_book.booking b USING(booking_id) JOIN paper_book.account a USING(account_id)
                        WHERE b.portfolio_id=%s AND a.name='Paper Isolated Margin' ORDER BY c.cash_entry_id""",(report["portfolio_id"],))
            margin_entries=cur.fetchall()
        for entry in report["cash_entries"]:
            entry["account"]=report["account"]
        report["cash_entries"]=sorted(report["cash_entries"]+margin_entries,key=lambda c:c["cash_entry_id"])
        for pos in perps:
            if pos["mark"] is None:
                pos.update(notional=None,price_pnl=None,pnl=None)
                complete=False
            else:
                pos["notional"],pos["price_pnl"]=perp_valuation(pos["signed_quantity"],pos["price"],pos["mark"])
                pos["pnl"]=pos["price_pnl"]-pos["fee"]+pos["funding"]
                net_assets+=pos["price_pnl"]
        report.update(perp_positions=perps,margin_cash=margin["cash"])
        report["cash"]=format(report["free_cash"]+margin["cash"],'f')
        report["fees"]=format(Decimal(report["fees"])+margin["fees"],'f')
        net_assets+=margin["cash"]
    report["nav"] = net_assets if complete else None
    report["pnl"] = net_assets - Decimal(report["funding"]) if complete else None
    # A stable leaf/instrument/account key shares attribution and as-of figures
    # with the global Positions report. Preserve native contract fields on this screen.
    report["combined_positions"]=[]
    if db.execute("SELECT to_regclass('paper_book.strategy_directory') IS NOT NULL").fetchone()[0]:
        from .positions import report as positions_report
        shared=positions_report(db,{"portfolio_id":report["portfolio_id"],"include_closed":"1"})["positions"]
        report["combined_positions"]=shared
        by_key={(row["account_id"],row["sleeve_id"],row["instrument_id"]):row for row in shared}
        for holding in report["positions"]+report["perp_positions"]:
            key=(holding.get("account_id",report["account_id"]),holding["sleeve_id"],holding["instrument_id"])
            if row:=by_key.get(key):
                for field in ("daily_pnl","mtd_pnl","itd_pnl","unrealized_pnl","realized_pnl","sub_strategy",
                              "strategy","valuation_date","price_date","pnl_if_yes","pnl_if_no","avg_entry"):
                    if field in row:
                        holding[field]=row[field]
    # A market question can omit the candidate, team or strike defining its YES outcome.
    # Keep the native outcome label alongside the title captured with the booked ticket.
    if db.execute("SELECT to_regclass('paper_book.paper_ticket_attempt') IS NOT NULL").fetchone()[0]:
        titles = {ticker: (title, label) for ticker, title, label in db.execute("""
            SELECT DISTINCT ON (instrument_ticker) instrument_ticker,
                   evidence->'market'->>'title', evidence->'market'->>'yes_sub_title'
            FROM paper_book.paper_ticket_attempt
            WHERE portfolio_id=%s AND outcome='BOOKED'
            ORDER BY instrument_ticker, observed_at DESC, ticket_id DESC""", (report["portfolio_id"],))}
        for row in report["positions"] + report["perp_positions"] + report["combined_positions"]:
            ticker = row.get("ticker") or row["symbol"]
            if ticker in titles:
                row["contract_title"], row["contract_label"] = titles[ticker]
    return report
