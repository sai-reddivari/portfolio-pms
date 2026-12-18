"""Execute one bounded, fully funded institutional paper hedge. No exchange writes."""
from datetime import UTC, datetime
from decimal import Decimal as D

from .booking import book_binary_fill
from .hedge_orders import attribution
from .institutional import ACCOUNT, NAME
from .market_refresh import _save_quote
from ..market_data.kalshi import NEW_YORK
from ..security_master.setup import register_markets
from ..storage import event_store, ledger_stream, portfolio_audit

SOURCE = 'OVERLAY_BETA_V1'
LIMIT = D('50')
TRIAL_CAP = D('100')


def prior_orders(db):
    """Count every beta purchase, even after settlement, across restarts and dates."""
    return [dict(sleeve=s, ticker=t, cost=str(c), booking_id=b, quantity=q, price=str(p),
                 fee=str(fee), outcome=side, focus=focus, reason=reason, rules=rules, observed_at=stamp,
                 target_loss=loss, stress=stress, thesis=thesis, closing=closing)
            for s,t,c,b,q,p,fee,side,focus,reason,rules,stamp,loss,stress,thesis,closing in db.execute("""
        SELECT d.strategy,f.ticker,f.quantity*f.price+f.fee,b.booking_id,f.quantity,f.price,f.fee,f.outcome,
               e.payload->'research'->>'focus',e.payload->'research'->>'reason',
               e.payload->'research'->>'rules',e.payload->'receipt'->>'observed_at',
               e.payload->'research'->>'target_loss',e.payload->'research'->>'stress',
               e.payload->'research'->>'thesis',e.payload->'research'->>'close'
        FROM paper_book.binary_fill f JOIN paper_book.booking b USING(booking_id)
        JOIN paper_book.strategy_directory d USING(portfolio_id,sleeve_id)
        LEFT JOIN paper_stream.event e ON e.source='overlay_execution' AND e.source_id=b.external_id
        WHERE d.portfolio=%s AND b.source=%s ORDER BY b.booking_id""", (NAME,SOURCE))]


def capacity(orders, sleeve, cost):
    if any(o['sleeve']==sleeve for o in orders):
        return 'This sleeve already used its one beta purchase.'
    if not 0 < cost <= LIMIT or sum(D(o['cost']) for o in orders)+cost > TRIAL_CAP:
        return 'The premium and fees exceed the remaining trial budget.'
    return ''


def _instrument(db, evidence, database):
    m = evidence['market']
    ticker = m['ticker']
    # The local master has a separate lifetime. A failed cash transaction may
    # leave a reusable instrument, never a partial ticket or cash transfer.
    iid = register_markets([dict(m,series_ticker=evidence['series_ticker'])],database)[ticker]
    expected = (ticker,evidence['series_ticker'],m['event_ticker'],m['rules_primary'],
                datetime.fromisoformat(m['open_time']),datetime.fromisoformat(m['close_time']),D(1))
    db.execute("""INSERT INTO paper_market.instrument
          (instrument_id,ticker,series_ticker,event_ticker,title,rules,opens_at,closes_at,payout_usd)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
          (iid,*expected[:3],m['title'],*expected[3:]))
    row = db.execute("""SELECT ticker,series_ticker,event_ticker,rules,opens_at,closes_at,payout_usd
                        FROM paper_market.instrument WHERE instrument_id=%s""",(iid,)).fetchone()
    if row!=expected:
        raise ValueError('Security master conflicts with current contract terms.')
    return iid


def commit_paper(db, book, idea, evidence, decision_at, database, exposures, validate, *, review_ref=None):
    """Caller rechecked the quote after deciding. Recheck state under the account lock."""
    with db.transaction():
        db.execute('SELECT pg_advisory_xact_lock(38041,1)')
        pid,aid = db.execute("""SELECT p.portfolio_id,a.account_id FROM paper_book.portfolio p
                    JOIN paper_book.account a USING(portfolio_id)
                    WHERE p.name=%s AND a.name=%s AND a.currency='USD' FOR UPDATE OF a""",
                    (NAME,ACCOUNT)).fetchone()
        if exposures(db)!=book:
            raise ValueError('The fund changed. Review the refreshed exposures first.')
        if portfolio_audit.audit(db)['breaks']:
            raise ValueError('A reconciliation exception blocks paper execution.')
        sleeve = idea['sleeve']
        ids = dict(db.execute("""SELECT sub_strategy,sleeve_id FROM paper_book.strategy_directory
                         WHERE portfolio_id=%s AND strategy=%s""",(pid,sleeve)).fetchall())
        sid,src = ids['Hedge'],ids['Core']
        ticker = idea['ticker']
        identity = SOURCE+'/'+sleeve
        if review_ref is not None:
            # The investor path requires an immutable approval in this transaction.
            if not review_ref.startswith('review/') or not db.execute(
                "SELECT 1 FROM pg_trigger WHERE tgrelid='paper_book.binary_fill'::regclass "
                "AND tgname='validate_overlay' AND tgenabled IN ('O','A')").fetchone():
                raise ValueError('Missing shared approval guard.')
            row = db.execute("SELECT evidence FROM saifi_control.journal WHERE ref=%s "
                             "AND kind='approved' AND purpose='Protection' AND author_xid=pg_current_xact_id()",
                             (review_ref,)).fetchone()
            if not row or row[0]['ticker'] != ticker or row[0]['sleeve'] != sleeve:
                raise ValueError('Missing same-transaction investor approval.')
            identity = review_ref
        if evidence['market']['ticker'] != ticker:
            raise ValueError('Wrong order book for the chosen contract.')
        # Reject stale or altered terms before writing even the separate local master.
        validate(idea,evidence,decision_at,datetime.now(UTC))
        iid = _instrument(db,evidence,database)
        now = datetime.now(UTC)
        day = now.astimezone(NEW_YORK).date()
        if day.isoformat()!=book['session']:
            raise ValueError('Only the current New York closing book is eligible.')
        qty,px,fees = validate(idea,evidence,decision_at,now)
        cost = qty*px+fees
        reason = capacity(prior_orders(db),sleeve,cost) if review_ref is None else ''
        if review_ref is not None and (cost > 5000 or any(h['ticker']==ticker for h in book['hedges'])):
            raise ValueError('Investor ticket limit or existing position.')
        if reason:
            raise ValueError(reason)
        transfer = dict(portfolio_id=pid,account_id=aid,sleeve_id=sid,
                        funding_sleeve_id=src,ticket_id=identity)
        out_id,in_id = attribution(db,transfer,cost,day)
        bid = book_binary_fill(db,pid,aid,sid,iid,ticker,day,'BUY',idea['outcome'],qty,px,fees,
                               identity,'KALSHI_OBSERVED_ORDERBOOK',SOURCE)
        _save_quote(db,iid,(datetime.fromisoformat(evidence['observed_at']),
                           D(evidence['yes_bid'][0]),1-D(evidence['no_bid'][0])))
        # This is a same-day capital transfer, not a realized loss. Preserve
        # all previous sessions, marks, positions, income and performance.
        changed = db.execute("""UPDATE paper_book.institutional_eod SET cash=cash-%s,nav=nav-%s
                   WHERE sleeve_id=%s AND session=%s AND cash>=%s""",(cost,cost,src,day,cost))
        if changed.rowcount!=1:
            raise ValueError('Missing funded source sleeve at the closing date.')
        result = dict(state='BOOKED',reason='Confirmed opposing depth and fully funded paper debit.',
                      ticker=ticker,sleeve=sleeve,booking_id=bid,transfer_ids=[out_id,in_id],
                      quantity=qty,outcome=idea['outcome'],cost=float(cost),fee=float(fees),price=float(px),
                      decision_at=decision_at.isoformat(),observed_at=evidence['observed_at'])
        event_store.ingest(db,[dict(source='overlay_execution',kind='paper_fill',key=sleeve,
             source_id=identity,session=str(day),event_at=now.isoformat(),received_at=now.isoformat(),
             payload=dict(receipt=result,evidence=evidence,research=idea))])
        ledger_stream.capture(db)
        if portfolio_audit.audit(db)['breaks']:
            raise ValueError('Post-fill reconciliation failed. The transaction was rolled back.')
        return result
