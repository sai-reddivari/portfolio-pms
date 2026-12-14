"""Read reference entities, consolidated marks and entitlements from PostgreSQL."""
from datetime import date, timedelta

from psycopg.rows import dict_row


def records(db, query, args=()):
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(query,args)
        return cur.fetchall()


def universe(db, options):
    choices = records(db,"SELECT * FROM paper_ref.security_master ORDER BY provider_symbol,instrument_id")
    filters = {"instrument_id":"instrument_id","symbol":"provider_symbol","type":"instrument_type",
               "subtype":"instrument_subtype","currency":"quote_currency"}
    selected = [s for s in choices if all(str(s[field] or "").casefold()==str(options[k]).casefold()
                for k,field in filters.items() if options.get(k))]
    if not selected and (options.get("symbol") or options.get("instrument_id")):
        raise LookupError("No instrument matches the selected security and filters")
    return choices,selected


def securities(db, options=None):
    choices, selected = universe(db, options or {})
    return {"securities":selected,"universe":choices,"filters":options or {}}


def price_report(db, symbol=None, end=None, *, options=None):
    opts = dict(options or {})
    if symbol:
        opts["symbol"]=symbol
    if end:
        opts["end"]=end
    choices, instruments = universe(db, opts)
    last = opts.get("end") or opts.get("date")
    if last:
        last=date.fromisoformat(last)
    elif opts.get("start"):
        last=date.fromisoformat(opts["start"])+timedelta(days=29)
    else:
        last=db.execute("SELECT greatest((SELECT max(session) FROM paper_ref.daily_price_data),(SELECT max(((observed_at AT TIME ZONE 'America/New_York')-interval '1 microsecond')::date) FROM paper_ref.perp_observation WHERE observed_at<=now()),(SELECT max(((period_end AT TIME ZONE 'America/New_York')-interval '1 microsecond')::date) FROM paper_market.daily_bar))").fetchone()[0] or date.today()
    if opts.get("start"):
        first=date.fromisoformat(opts["start"])
    elif opts.get("date"):
        first=last
    else:
        first=last-timedelta(days=29)
    if first>last or (last-first).days>=30:
        raise ValueError("Choose a price window of 1 to 30 calendar dates")
    ids=[s["instrument_id"] for s in instruments]
    prices=records(db,"""SELECT instrument_id,session,provider,price_basis,open,high,low,close,volume,vwap,
        adjusted_open,adjusted_high,adjusted_low,adjusted_close,adjusted_provider,currency,units,bid,ask,last,revision,observed_mark,observed_at,observed_basis
        FROM paper_ref.resolved_price WHERE session BETWEEN %s AND %s AND instrument_id=ANY(%s)""",(first,last,ids))
    by_key = {(p["instrument_id"],p["session"]):p for p in prices}
    if len(prices)!=len(by_key):
        raise ValueError("Conflicting canonical marks for the same security and session")
    rows=[]
    for k in range((last-first).days+1):
        session=last-timedelta(days=k)
        for s in instruments:
            iid=s["instrument_id"]
            p=by_key.get((iid,session),{})
            rows.append(p | {"instrument_id":iid,"session":session,"symbol":s["provider_symbol"],"name":s["name"],
                        "instrument_type":s["instrument_type"],"instrument_subtype":s["instrument_subtype"],
                        "currency":s["quote_currency"],"coverage":"Available" if p.get("close") is not None else ("Intraday mark only" if p.get("observed_mark") is not None else "No mark")})
    return dict(start=first,end=last,dates=[last-timedelta(days=k) for k in range((last-first).days+1)],
                securities=instruments,universe=choices,prices=rows,filters=opts)


def rules(db, options):
    choices, selected=universe(db,options)
    ids=[s["instrument_id"] for s in selected]
    rows=records(db,"""SELECT c.instrument_type,r.instrument_subtype,r.currency_scope,
            r.purpose,r.mark_field,r.price_basis,r.pricing_notes FROM paper_ref.pricing_rule r
            JOIN paper_ref.instrument_class c USING(instrument_subtype)
            WHERE (%s::text IS NULL OR r.purpose=%s)
              AND (%s::text IS NULL OR c.instrument_type=%s)
              AND (%s::text IS NULL OR r.instrument_subtype=%s)
              AND (%s::text IS NULL OR r.currency_scope IN ('*',%s))
            ORDER BY c.instrument_type,r.instrument_subtype,r.purpose,r.currency_scope""",
            tuple(v for k in ("purpose","type","subtype","currency") for v in (options.get(k),)*2))
    if options.get("instrument_id") or options.get("symbol"):
        rows=[r for r in rows if any(s["instrument_subtype"]==r["instrument_subtype"] and
                   r["currency_scope"] in ("*",s["quote_currency"]) for s in selected)]
    feeds=[]
    return {"securities":selected,"universe":choices,"rules":rows,"configured_fields":feeds,"filters":options}


def actions(db, options):
    choices,selected=universe(db,options)
    ids=[s["instrument_id"] for s in selected]
    start=options.get("start")
    end=options.get("end") or options.get("date")
    if start and end and start>end:
        raise ValueError("Choose an end date on or after the start date")
    rows=records(db,"""SELECT a.*,s.provider_symbol AS symbol,s.quote_currency AS currency,
        s.instrument_type,s.instrument_subtype FROM paper_ref.corporate_action a
        JOIN paper_ref.security_master s USING(instrument_id)
        WHERE a.instrument_id=ANY(%s) AND (%s::text IS NULL OR action_id=%s)
        AND (%s::date IS NULL OR ex_date>=%s) AND (%s::date IS NULL OR ex_date<=%s)
        AND (%s::text IS NULL OR kind=%s) ORDER BY ex_date DESC,s.provider_symbol,action_id""",
        (ids,options.get("action_id"),options.get("action_id"),start,start,end,end,options.get("kind"),options.get("kind")))
    # Restrict entitlement phases to activity recorded through the selected cutoff.
    details=records(db,"""SELECT * FROM paper_ref.action_entitlement WHERE action_id=ANY(%s)
        ORDER BY portfolio,sleeve,account""",([r["action_id"] for r in rows],))
    entitled={}
    for d in details:
        if end and d["accrued_on"] and d["accrued_on"].isoformat()>end:
            continue
        if end and d["paid_on"] and d["paid_on"].isoformat()>end:
            d["paid"]=None
            d["paid_on"]=None
        entitled.setdefault(d["action_id"],[]).append(d)
    for r in rows:
        books=entitled.get(r["action_id"],[])
        r["entitlements"]=books
        r["accrued"]=sum((d["accrued"] or 0 for d in books),0)
        r["paid"]=sum((d["paid"] or 0 for d in books),0)
        r["receivable"]=r["accrued"]-r["paid"]
    coverage=records(db,"SELECT * FROM paper_ref.action_coverage WHERE instrument_id=ANY(%s) ORDER BY instrument_id",(ids,))
    return {"universe":choices,"securities":selected,"actions":rows,"coverage":coverage,"filters":options}
