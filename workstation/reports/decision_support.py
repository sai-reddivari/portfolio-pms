"""Read-only portfolio research, benchmark comparisons and algorithm assignments."""
from datetime import date
from decimal import Decimal

from psycopg.rows import dict_row


def hedge_review(db, cutoff=None):
    with db.cursor(row_factory=dict_row) as cur:
        if not db.execute("SELECT to_regclass('paper_book.hedge_ticket')").fetchone()[0]:
            return {"tickets": []}
        cur.execute("""SELECT h.portfolio_id,h.ticket_id,h.ticker,h.side,h.quantity,h.limit_price,h.group_budget,
                    h.decision_at,h.observed_at,h.state,h.reason,h.booking_id,h.booked_cost,
                    h.assessment,d.strategy,d.sub_strategy FROM paper_book.hedge_ticket h
                    JOIN paper_book.strategy_directory d USING(portfolio_id,sleeve_id)
                    WHERE d.portfolio='Institutional Multi-Strategy'
                    AND (%s::date IS NULL OR (h.decision_at AT TIME ZONE 'America/New_York')::date<=%s)
                    ORDER BY h.ticker""",(cutoff,cutoff))
        tickets=cur.fetchall()
    if not tickets:
        return {"tickets":[]}
    from ..accounting.hedge_orders import assessments
    latest_close=db.execute("""SELECT max(session) FROM paper_book.institutional_eod
                    JOIN paper_book.sleeve USING(sleeve_id) WHERE portfolio_id=%s""",
                    (tickets[0]["portfolio_id"],)).fetchone()[0]
    latest_fill=db.execute("""SELECT max(event_date) FROM paper_book.booking
                    JOIN paper_book.listed_fill USING(booking_id) WHERE portfolio_id=%s""",
                    (tickets[0]["portfolio_id"],)).fetchone()[0]
    through=date.fromisoformat(str(cutoff)) if cutoff else max(latest_close,latest_fill or latest_close)
    try:
        current=assessments(db,tickets[0]["portfolio_id"],through)
        return {"tickets":tickets,"current_stress":current}
    except ValueError as err:
        return {"tickets":tickets,"incomplete":str(err)}



def benchmarks_by_sleeve(db, cutoff=None):
    """Time-weight the funded Core sleeve from the first matched close to the last."""
    if not db.execute("SELECT to_regclass('paper_book.institutional_eod')").fetchone()[0]:
        return []
    pairs=(("US Equities","sp-500"),("US Fixed Income","us-corporate-bonds"))
    comparisons=[]
    with db.cursor(row_factory=dict_row) as cur:
        for strategy,slug in pairs:
            cur.execute("""SELECT e.session,e.nav,e.pnl,b.name,b.methodology,i.instrument_id
                FROM paper_book.strategy_directory d
                JOIN paper_book.institutional_eod e USING(sleeve_id)
                JOIN paper_book.benchmark_eligibility be ON be.portfolio_id=d.portfolio_id
                     AND e.session>=be.effective_from AND (be.effective_to IS NULL OR e.session<=be.effective_to)
                JOIN paper_book.benchmark b ON b.slug=be.slug
                JOIN paper_ref.security_master i ON i.provider_symbol=b.level_symbol AND i.instrument_type='INDEX'
                WHERE d.portfolio='Institutional Multi-Strategy' AND d.strategy=%s AND d.sub_strategy='Core'
                    AND b.slug=%s AND (%s::date IS NULL OR e.session<=%s)
                ORDER BY e.session""",(strategy,slug,cutoff,cutoff))
            rows=cur.fetchall()
            if not rows:
                continue
            cur.execute("""SELECT session,close FROM paper_ref.resolved_price
                WHERE instrument_id=%s AND session BETWEEN %s AND %s AND close>0""",
                (rows[0]["instrument_id"],rows[0]["session"],rows[-1]["session"]))
            levels={r["session"]:r["close"] for r in cur.fetchall()}
            common=[i for i,row in enumerate(rows) if row["session"] in levels and row["nav"]>0]
            if len(common)<2:
                continue
            series=rows[common[0]:common[-1]+1]
            start,end=series[0],series[-1]
            gross=Decimal(1)
            for prior,current in zip(series,series[1:]):
                gross*=1+current["pnl"]/prior["nav"]
            index_return=levels[end["session"]]/levels[start["session"]]-1
            comparisons.append(dict(strategy=strategy,benchmark=end["name"],basis=end["methodology"],
                                    start=start["session"],end=end["session"],sleeve_return=gross-1,
                                    benchmark_return=index_return,difference=gross-1-index_return))
    return comparisons


def algorithms(db):
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT a.key,a.name,a.purpose,a.decision_rule,a.execution,d.portfolio,
                       d.strategy,d.sub_strategy,d.portfolio_id,d.strategy_id,d.sleeve_id
                FROM paper_book.algorithm a
                LEFT JOIN paper_book.algorithm_assignment m ON m.key=a.key
                LEFT JOIN paper_book.strategy_directory d USING(portfolio_id,strategy_id,sleeve_id)
                ORDER BY a.name,d.strategy""")
        return {"algorithms":cur.fetchall()}

