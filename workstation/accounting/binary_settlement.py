"""Recognize confirmed dollar-binary payouts on receipt, preserving the exchange timestamp."""
from datetime import datetime, UTC
from decimal import Decimal as D

from .booking import book_binary_fill, RETAIL
from ..market_data.kalshi import NEW_YORK, read_json
from .strategy import INSTITUTIONAL
from .overlay_execution import SOURCE as OVERLAY_SOURCE
from ..storage import event_store, ledger_stream, portfolio_audit

SOURCE = 'KALSHI_PAPER_SETTLEMENT'


def payout(m, ticker, outcome, received):
    if (m['ticker'] != ticker or m['market_type'] != 'binary' or m.get('is_provisional')
            or D(m['notional_value_dollars']) != 1 or m['status'] != 'finalized'
            or m['result'] not in ('yes','no') or outcome not in ('YES','NO')):
        raise ValueError('Unconfirmed binary settlement')
    if ticker.startswith(('KXHIGHCHI-', 'KXLOWTCHI-')):
        raise ValueError('Weather requires separate CLIMDW evidence')
    settled = datetime.fromisoformat(m['settlement_ts'])
    if not datetime.fromisoformat(m['close_time']) <= settled <= received:
        raise ValueError('Invalid settlement clock')
    yes = D(m['settlement_value_dollars'])
    if yes != int(m['result']=='yes'):
        raise ValueError('Reported payout disagrees with the result')
    return settled, yes if outcome=='YES' else 1-yes


def _verify_overlay(market, evidence, ticker, quantity, outcome):
    """A new overlay beta requires its original strike, event and secondary rules."""
    m = evidence['evidence']['market']
    receipt = evidence['receipt']
    if (receipt['ticker']!=ticker or receipt['quantity']!=quantity or receipt['outcome']!=outcome
            or not m.get('rules_secondary') or not m.get('event_ticker')
            or any(m[k]!=market.get(k) for k in ('ticker','event_ticker','strike_type','floor_strike',
                                                 'rules_primary','rules_secondary'))):
        raise ValueError('Final market differs from the approved overlay.')


def _overlay_before(db, market, pid, aid, sid, iid, ticker, qty, outcome, day):
    from ..reports.positions import report
    rows = db.execute("""SELECT b.source,l.quantity,e.payload FROM paper_book.remaining_lots l
                 JOIN paper_book.booking b USING(booking_id)
                 JOIN paper_book.strategy_directory d ON d.sleeve_id=l.sleeve_id
                 LEFT JOIN paper_stream.event e ON e.source='overlay_execution' AND e.kind='paper_fill'
                      AND e.source_id=b.external_id
                 WHERE l.account_id=%s AND l.sleeve_id=%s AND l.instrument_id=%s
                     AND d.sub_strategy='Hedge'""",(aid,sid,iid)).fetchall()
    if len(rows)!=1 or rows[0][:2]!=(OVERLAY_SOURCE,qty) or not rows[0][2]:
        raise ValueError('Missing single-lot institutional hedge evidence.')
    _verify_overlay(market,rows[0][2],ticker,qty,outcome)
    positions = report(db,dict(date=str(day),portfolio_id=pid))['positions']
    matches = [r for r in positions if r['sleeve_id']==sid and r['symbol']==ticker]
    if len(matches)!=1 or matches[0]['quantity']!=qty or matches[0]['outcome']!=outcome:
        raise ValueError('Position report disagrees with the hedge lot.')
    prior = matches[0]
    if prior['fund_nav'] is None or prior['market_value'] is None:
        raise ValueError('Missing institutional valuation before settlement.')
    cash, = db.execute("""SELECT coalesce(sum(c.amount),0) FROM paper_book.cash_entry c
           JOIN paper_book.booking b USING(booking_id) WHERE b.sleeve_id=%s AND b.event_date<=%s""",
           (sid,day)).fetchone()
    return prior, cash


def _verify_close(before, closed, sleeve, nav, payout_usd):
    prior, cash = before
    if (closed['quantity']!=0 or closed['basis']!=0 or closed['market_value']!=0
            or closed['realized_pnl']!=prior['realized_pnl']+payout_usd-prior['basis']
            or sleeve['cash']!=cash+payout_usd or nav!=prior['fund_nav']-prior['market_value']+payout_usd):
        raise ValueError('Settlement did not reconcile the closed trade, hedge cash and fund NAV.')


def _overlay_after(db, before, aid, sid, iid, day, amount):
    from ..reports.positions import binaries
    from ..reports.institutional import report
    ledger_stream.capture(db)
    if portfolio_audit.audit(db)['breaks']:
        raise ValueError('Ledger replay failed after hedge settlement.')
    closed, = [r for r in binaries(db,day) if (r['account_id'],r['sleeve_id'],r['instrument_id'])==(aid,sid,iid)]
    view = report(db,as_of=day)
    sleeve, = [s for s in view['sleeves'] if s['sleeve_id']==sid]
    _verify_close(before,closed,sleeve,view['totals']['nav'],amount)


def settle(db):
    """Only reviewed retail commodities and journaled institutional beta hedges qualify."""
    closed = db.execute("""SELECT h.ticker,h.outcome,h.quantity,h.instrument_id,h.portfolio_id,
                          h.account_id,h.sleeve_id,i.closes_at,i.rules,p.name
                  FROM paper_book.positions h JOIN paper_market.instrument i USING(instrument_id)
                  JOIN paper_book.portfolio p USING(portfolio_id)
                  WHERE i.closes_at<=clock_timestamp() AND (
                    (p.name=%s AND split_part(h.ticker,'-',1) IN ('KXBRENTD','KXGOLDD')) OR
                    (p.name=%s AND split_part(h.ticker,'-',1) IN ('KXGOLDW','KXGOLDD','KXWTI','KXBRENTD')
                       AND EXISTS (SELECT FROM paper_book.booking b JOIN paper_book.binary_fill f USING(booking_id)
                         WHERE b.account_id=h.account_id AND b.sleeve_id=h.sleeve_id AND f.instrument_id=h.instrument_id
                           AND b.source=%s)))""",(RETAIL,INSTITUTIONAL,OVERLAY_SOURCE)).fetchall()
    results = []
    for ticker,outcome,qty,iid,pid,aid,sid,close,rules,portfolio in closed:
        market = read_json('/markets/'+ticker)['market']
        received = datetime.now(UTC)
        if market.get('status')!='finalized':
            results.append(dict(ticker=ticker,status='Awaiting final result'))
            continue
        when,price = payout(market,ticker,outcome,received)
        if close!=datetime.fromisoformat(market['close_time']) or rules.strip()!=market['rules_primary'].strip():
            raise ValueError('Settlement terms differ for '+ticker)
        with db.transaction():
            db.execute('SELECT pg_advisory_xact_lock(38041,1)')
            db.execute('SELECT account_id FROM paper_book.account WHERE account_id=%s FOR UPDATE',(aid,))
            lots = db.execute("""SELECT outcome,quantity,sleeve_id FROM paper_book.positions
                                WHERE instrument_id=%s AND account_id=%s""",(iid,aid)).fetchall()
            if not lots:
                continue
            if lots!=[(outcome,qty,sid)]:
                raise ValueError('Settlement requires unchanged, single-sleeve holdings')
            day = received.astimezone(NEW_YORK).date()
            if portfolio==INSTITUTIONAL:
                before = _overlay_before(db,market,pid,aid,sid,iid,ticker,qty,outcome,day)
            identity = f'{aid}/{sid}/{ticker}'
            booking = book_binary_fill(db,pid,aid,sid,iid,ticker,day,
                'SELL',outcome,qty,price,0,identity,'FINAL_PAYOUT',SOURCE)
            if db.execute("""SELECT opening_quantity FROM paper_book.binary_fill WHERE booking_id=%s""",
                          (booking,)).fetchone()!=(0,):
                raise ValueError('Settlement must only release lots')
            detail=dict(booking_id=booking,ticker=ticker,quantity=qty,outcome=outcome,
                        result=market['result'],payout=str(qty*price),status='Settled',
                        exchange_settlement=when.isoformat(),received_at=received.isoformat())
            event_store.ingest(db,[dict(source='kalshi_final',source_id=identity,kind='settlement',
                key=ticker,session=when.astimezone(NEW_YORK).date().isoformat(),event_at=when.isoformat(),
                received_at=received.isoformat(),payload=dict(detail,market=market))])
            if portfolio==INSTITUTIONAL:
                _overlay_after(db,before,aid,sid,iid,day,qty*price)
            results.append(detail)
    return results
