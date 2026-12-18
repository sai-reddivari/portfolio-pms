"""Rebuild quantities and cash directly from the captured events, independent of report views."""
from collections import Counter, defaultdict
from decimal import Decimal as D

from . import event_store, ledger_stream


def audit(db):
    source = ledger_stream.audit(db)
    breaks = list(source['mismatched_ids']) + [str(r) for r in event_store.reconcile(db)]
    cash, sleeve_cash, listed, binary, fx, perp = (Counter() for _ in range(6))
    entries = defaultdict(dict)
    fills = {}
    for kind, p in db.execute("""SELECT kind,payload FROM paper_stream.event WHERE source='ledger'
                               ORDER BY session,(payload->>'booking_id')::bigint,seq"""):
        aid, sid, book = p['account_id'],p['sleeve_id'],p['booking_id']
        if kind == 'cash':
            amount = D(p['amount'])
            cash[aid] += amount
            sleeve_cash[sid] += amount
            entries[book][p['type']] = amount
        elif kind == 'booking':
            continue
        else:
            key = sid, p['instrument']
            principal = None
            if kind == 'listed':
                qty = D(p['quantity'])
                listed[key] += qty
                principal = -qty * D(p['price'])
            elif kind == 'binary':
                qty = D(p['quantity'])
                direction = 1 if (p['side']=='YES') == (p['action']=='BUY') else -1
                price = D(p['price']) if p['action']=='BUY' else 1-D(p['price'])
                closed = min(qty,max(0,-direction * binary[key]))
                principal = closed - qty*price
                binary[key] += direction*qty
            elif kind == 'fx':
                fx[aid] += D(p['usd'])
                principal = -D(p['usd'])*D(p['jpy_per_usd'])
            elif kind == 'perp':
                perp[key] += D(p['quantity'])
            else:
                breaks.append(f'Unknown fill type {kind}')
                continue
            fills[book] = principal,-D(p['fee_jpy'] if kind=='fx' else p['fee'])
    for booking,(principal,fees) in fills.items():
        if (principal is not None and entries[booking].get('PRINCIPAL') != principal
                or entries[booking].get('FEE',0) != fees):
            breaks.append(f'Fill cash or fee mismatch #{booking}')
    accounts = []
    for aid,portfolio,name,currency,total in db.execute("""SELECT a.account_id,p.name,a.name,a.currency,
                coalesce(sum(c.amount),0) FROM paper_book.account a JOIN paper_book.portfolio p USING(portfolio_id)
                LEFT JOIN paper_book.booking b USING(account_id) LEFT JOIN paper_book.cash_entry c USING(booking_id)
                GROUP BY 1,2,3,4 ORDER BY 1"""):
        if cash[aid]!=total:
            breaks.append(f'Account {aid} cash mismatch')
        accounts.append(dict(name=name,portfolio=portfolio,currency=currency,cash=str(total)))
    expected_binary = {(sid,iid):qty if side=='YES' else -qty for sid,iid,qty,side in
                        db.execute('SELECT sleeve_id,instrument_id,quantity,outcome FROM paper_book.positions')}
    if {k:v for k,v in binary.items() if v} != expected_binary:
        breaks.append('Binary quantity or direction mismatch')
    for booking,expected in db.execute("SELECT booking_id,amount FROM paper_book.perp_funding"):
        if entries[booking].get('PERP_FUNDING')!=expected:
            breaks.append(f'Perpetual funding mismatch #{booking}')
    expected_perp = {(sid,iid):qty for sid,iid,qty in db.execute("""SELECT sleeve_id,instrument_id,
            sum(signed_quantity) FROM paper_book.perp_fill JOIN paper_book.booking USING(booking_id) GROUP BY 1,2""")}
    if dict(perp)!=expected_perp:
        breaks.append('Perpetual quantity mismatch')
    if any(fx.values()):
        for aid,units in fx.items():
            if db.execute("""SELECT sum(usd_quantity) FROM paper_book.fx_spot_fill
                    JOIN paper_book.booking USING(booking_id) WHERE account_id=%s""",(aid,)).fetchone()[0]!=units:
                breaks.append(f'FX units mismatch {aid}')
    etf,n_etf = db.execute('SELECT max(session),count(*) FROM paper_book.saix_eod').fetchone()
    inst,n_inst = db.execute('SELECT max(session),count(DISTINCT session) FROM paper_book.institutional_eod').fetchone()
    sid,account,snap = db.execute("""SELECT r.sleeve_id,r.account_id,e.snapshot FROM paper_book.saix_run r
                JOIN paper_book.saix_eod e USING(portfolio_id) WHERE e.session=%s""",(etf,)).fetchone()
    expected_listed = {(sid,p['instrument_id']):D(p['quantity']) for p in snap['positions']}
    if (D(snap['cash'])!=cash[account] or
            sum(D(p['value']) for p in snap['positions'])+cash[account]-D(snap['payable'])!=D(snap['nav'])):
        breaks.append('SAIX cash or NAV mismatch')
    if db.execute("SELECT sum(fund_shares_delta),sum(payable_delta) FROM paper_book.saix_capital").fetchone()!=(
            snap['fund_shares'],D(snap['payable'])):
        breaks.append('SAIX share or payable mismatch')
    for sid,iid,qty in db.execute("""SELECT sleeve_id,instrument_id,quantity
                  FROM paper_book.institutional_holding_eod WHERE session=%s""",(inst,)):
        expected_listed[sid,iid]=qty
    if {k:v for k,v in listed.items() if v}!={k:v for k,v in expected_listed.items() if v}:
        breaks.append('Listed quantity mismatch')
    for sid,bal,receivable,value,nav in db.execute("""SELECT sleeve_id,cash,receivable,market_value,nav
                    FROM paper_book.institutional_eod WHERE session=%s""",(inst,)):
        if sleeve_cash[sid]!=bal or bal+receivable+value!=nav:
            breaks.append(f'Sleeve {sid} cash or NAV mismatch')
    return dict(bookings=source['records']['booking'],fills=len(fills),cash_entries=source['records']['cash'],
                breaks=breaks,accounts=accounts,saix_close=str(etf),institutional_close=str(inst),
                saix_sessions=n_etf,institutional_sessions=n_inst)
