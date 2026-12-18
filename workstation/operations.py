"""Local paper close, ledger controls and research. Deliberately no broker connection."""
from datetime import datetime, UTC
import logging
from time import monotonic

import psycopg

from .accounting import binary_settlement, fx_monitor, listed_close, market_refresh, perp_refresh
from .market_data.chicago_feed import CHICAGO
from .market_data.kalshi import NEW_YORK
from .storage import event_store as store, ledger_stream
from .storage.portfolio_audit import audit
from .strategies.overlay_review import review
from .strategies import core_pm
from .storage.postgres import PGDATA
from .market_data.price_history import DATABASE

LOG = logging.getLogger(__name__)
INTERVAL = 600


def latest(db):
    if not db.execute("SELECT to_regclass('paper_stream.event')").fetchone()[0]:
        return {}
    row = db.execute("""SELECT payload,extract(epoch from clock_timestamp()-received_at)
        FROM paper_stream.event WHERE source='paper_ops' AND kind='run' ORDER BY seq DESC LIMIT 1""").fetchone()
    return row[0] | {'age_seconds':float(row[1])} if row else {}


def reconcile(db):
    with db.transaction():
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        ledger_stream.capture(db)
        return audit(db)


def _lifecycle(db, overlay):
    """Trace recorded beta purchases to their current book without changing entry data."""
    from .reports.positions import binaries
    orders = overlay.get('prior_orders', [])
    if not orders:
        return
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        day = datetime.now(NEW_YORK).date()
        positions = {(r['account_id'],r['sleeve_id'],r['instrument_id']): r for r in binaries(db,day)}
        for order in orders:
            aid,sid,iid,transfers = db.execute("""SELECT b.account_id,b.sleeve_id,f.instrument_id,
                      e.payload->'receipt'->'transfer_ids'
                  FROM paper_book.booking b JOIN paper_book.binary_fill f USING(booking_id)
                  JOIN paper_stream.event e ON e.source='overlay_execution' AND e.source_id=b.external_id
                  WHERE b.booking_id=%s AND b.source='OVERLAY_BETA_V1' AND f.ticker=%s""",
                  (order['booking_id'],order['ticker'])).fetchone()
            r = positions[aid,sid,iid]
            if r['quantity'] not in (0,order['quantity']):
                raise ValueError('Unexpected institutional lot quantity')
            settlement = db.execute("""SELECT e.payload->>'booking_id',e.payload->>'payout',e.received_at
                    FROM paper_stream.event e WHERE source='kalshi_final' AND source_id=%s""",
                    (f"{aid}/{sid}/{order['ticker']}",)).fetchone()
            if bool(settlement) != (r['quantity']==0):
                raise ValueError('Institutional hedge close needs settlement evidence')
            order['transfers']=transfers
            order['pnl']=str(r['itd_pnl']) if r['itd_pnl'] is not None else None
            if settlement:
                order.update(state='Settled', settlement_id=settlement[0], payout=settlement[1],
                             settled_at=settlement[2].isoformat())
            else:
                order.update(state='Open', marked_value=str(r['market_value']) if r['market_value'] is not None else None,
                             mark_time=r['mark_time'].isoformat() if r['mark_time'] else None)


def cycle(db, *, paper=False, database=DATABASE):
    data = {'errors':[], 'institutional_paper':paper is True}
    def run(label, fn):
        try:
            data[label] = fn()
        except Exception as exc:
            LOG.error('%s · %s',label,type(exc).__name__)
            data['errors'].append(label+' · '+type(exc).__name__)
    initial = reconcile(db)
    if initial['breaks']:
        data['errors'].append('Reconcile the opening book before processing activity.')
    else:
        run('listed',lambda:listed_close.run(db,datetime.now(UTC), core_enabled=paper))
        if (data.get('listed',{}).get('state')=='WAITING'
                and data['listed']['reason'] not in ('before_close_window','non_session')):
            data['errors'].append('Listed close · '+data['listed']['reason'])
        run('settlements',lambda:binary_settlement.settle(db))
        run('binary',lambda:market_refresh.refresh(db))
        run('perps',lambda:perp_refresh.refresh(db))
    data['checks'] = reconcile(db)
    run('fx',lambda:fx_monitor.assess(db,datetime.now(UTC)))
    if not initial['breaks'] and not data['checks']['breaks']:
        # One new purchase at most. Persist actual receipts separately from proposals.
        permitted = paper is True and not data['errors']
        run('overlay',lambda:review(db, execute=permitted, database=database))
        if data.get('overlay',{}).get('execution',{}).get('state')=='BOOKED':
            run('binary',lambda:market_refresh.refresh(db))
        if data.get('overlay',{}).get('prior_orders'):
            try:
                _lifecycle(db, data['overlay'])
            except Exception as exc:
                data['errors'].append('Overlay evidence · '+type(exc).__name__)
        data['checks'] = reconcile(db)
        if permitted and not data['checks']['breaks'] and not data['errors']:
            run('core',lambda:core_pm.review(db, enabled=True))
        if data.get('overlay',{}).get('execution',{}).get('state')=='REVIEW':
            data['errors'].append('Check the overlay execution before retrying.')
        if data['checks']['breaks']:
            data['errors'].append('Post-research reconciliation requires attention.')
        for issue in data.get('overlay',{}).get('unavailable',[]):
            data['errors'].append('Research · '+issue)
    else:
        data['errors'].append('Research paused on ledger break.')
    now = datetime.now(UTC)
    data['at']=now.isoformat()
    with db.transaction():
        store.ingest(db,[dict(kind='run',source='paper_ops',key='controls',
              session=now.astimezone(NEW_YORK).date().isoformat(),event_at=data['at'],
              received_at=data['at'],payload=data)])
        if store.reconcile(db):
            raise RuntimeError('Operation snapshot failed stream verification')
        store.checkpoint(db)
    return data


def run_worker(common, day, stop):
    """A database lock limits operation to one local worker, including after restarts."""
    while not stop.is_set() and datetime.now(CHICAGO).date()<=day:
        try:
            with psycopg.connect(**common,user='saix_owner',autocommit=True) as db:
                if not db.execute('SELECT pg_try_advisory_lock(38041,1730)').fetchone()[0]:
                    stop.wait(60)
                    continue
                db.execute("SET lock_timeout='5s'")
                while not stop.is_set() and datetime.now(CHICAGO).date()<=day:
                    start=monotonic()
                    enable = PGDATA.parent.parent / f'institutional-paper-{day.isoformat()}.enabled'
                    data=cycle(db, paper=enable.is_file())
                    LOG.info('Paper operations · %s bookings · %s errors',data['checks']['bookings'],len(data['errors']))
                    stop.wait(max(30,INTERVAL-(monotonic()-start)))
        except Exception as exc:
            LOG.error('Operations retry · %s',type(exc).__name__)
            stop.wait(60)
