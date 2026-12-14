"""Apply finalized public funding and refresh quotes on the retail paper book's open perpetuals."""
from datetime import datetime, timezone
from decimal import Decimal as D, ROUND_HALF_UP

import psycopg

from .booking import _begin_booking
from ..market_data.kalshi import NEW_YORK, read_json
from ..storage.postgres import PRIVATE

SIX=D('.000001')


def funding_amount(qty, price, rate):
    # A positive funding rate is paid by long positions and received by shorts.
    return (-qty*price*rate).quantize(SIX,rounding=ROUND_HALF_UP)


def refresh(db):
    fills=db.execute("""SELECT f.booking_id,f.ticker,f.instrument_id,f.signed_quantity,f.opened_at,
             b.portfolio_id,b.account_id,b.sleeve_id FROM paper_book.perp_fill f JOIN paper_book.booking b USING(booking_id)
             ORDER BY f.opened_at""").fetchall()
    for bid,ticker,iid,qty,opened,pid,aid,sid in fills:
        cutoff=datetime.now(timezone.utc)
        rows=read_json('/margin/funding_rates/historical',dict(ticker=ticker,start_ts=int(opened.timestamp()),end_ts=int(cutoff.timestamp())))['funding_rates']
        market=read_json('/margin/markets/'+ticker)['market']
        if market['ticker']!=ticker:
            raise ValueError('Mismatched perpetual market')
        # Venue settlement mark timestamps are independent of hourly funding timestamps.
        mark=market.get('settlement_mark_price') or {}
        if not mark.get('ts_ms') or D(mark['price'])<=0:
            raise ValueError('Missing venue settlement mark for '+ticker)
        mark_time=datetime.fromtimestamp(mark['ts_ms']/1000,timezone.utc)
        with db.transaction():
            for row in sorted(rows,key=lambda r:r['funding_time']):
                if row['market_ticker']!=ticker:
                    raise ValueError('Mismatched perpetual funding series')
                instant=datetime.fromisoformat(row['funding_time'])
                if not opened<instant<=cutoff: continue
                rate,px=D(str(row['funding_rate'])),D(row['mark_price'])
                if not rate.is_finite() or not px.is_finite() or px<=0:
                    raise ValueError('Invalid finalized funding observation')
                amount=funding_amount(qty,px,rate)
                ref=f'{bid}/{instant.isoformat()}'
                eid,new=_begin_booking(db,pid,aid,sid,instant.astimezone(NEW_YORK).date(),'KALSHI_PAPER_FUNDING',ref,
                    dict(ticker=ticker,opening_booking_id=bid,rate=str(rate),price=str(px),quantity=str(qty),amount=str(amount)))
                if new:
                    db.execute('INSERT INTO paper_book.perp_funding VALUES (%s,%s,%s,%s,%s,%s)',(eid,bid,instant,rate,px,amount))
                    db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,'PERP_FUNDING',%s)",(eid,amount))
            if opened<mark_time<=cutoff:
                db.execute("INSERT INTO paper_market.perp_mark VALUES (%s,%s,%s,'Kalshi settlement mark') ON CONFLICT DO NOTHING",
                           (iid,mark_time,D(mark['price'])))


if __name__=='__main__':
    with psycopg.connect(host=str(PRIVATE),dbname='postgres',user='saix_owner',autocommit=True) as db:
        refresh(db)
