"""Account-currency cash roll-forward from the immutable paper cash ledger."""
from .positions_common import rows, report_date


def report(db, params=None):
    options = params or {}
    end = report_date(options.get("end_date"))
    start = report_date(options["start_date"]) if options.get("start_date") else None
    if start and start > end:
        raise ValueError("Start date must be on or before end date")
    accounts = rows(db, """SELECT p.portfolio_id, p.name AS portfolio, a.account_id,
                         a.name AS account, a.currency
                    FROM paper_book.account a JOIN paper_book.portfolio p USING(portfolio_id)
                    ORDER BY p.name, a.name""")
    allowed = {}
    for a in accounts:
        if all(str(a[k]).casefold() == str(options[k]).casefold()
               for k in ("portfolio_id","account_id","portfolio","account","currency") if options.get(k)):
            allowed[a["account_id"]] = dict(a, opening=0, movement=0, closing=0)
    entries = rows(db, """SELECT b.account_id, b.event_date AS date, b.booking_id, c.cash_entry_id,
                       c.kind, c.amount, b.source, b.external_id, s.name AS sleeve,
                       sum(c.amount) OVER (PARTITION BY b.account_id
                           ORDER BY b.event_date,b.booking_id,c.cash_entry_id ROWS UNBOUNDED PRECEDING) AS balance
                   FROM paper_book.cash_entry c JOIN paper_book.booking b USING(booking_id)
                   LEFT JOIN paper_book.sleeve s USING(sleeve_id)
                   WHERE b.event_date <= %s ORDER BY b.event_date,b.booking_id,c.cash_entry_id""",(end,))
    activity = []
    for r in entries:
        account = allowed.get(r["account_id"])
        if account is None:
            continue
        account["closing"] = r["balance"]
        if start and r["date"] < start:
            account["opening"] = r["balance"]
        else:
            account["movement"] += r["amount"]
            activity.append(r)
    return {"end_date":str(end),"start_date":str(start) if start else None,
            "balances":list(allowed.values()), "activity":activity[::-1]}

