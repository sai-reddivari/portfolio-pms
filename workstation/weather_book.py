"""One Chicago session, simulated purchases only. No exchange order client."""
from datetime import datetime, UTC, timedelta
from decimal import Decimal as D, ROUND_CEILING
import json
import logging
from pathlib import Path

from psycopg.types.json import Jsonb

from .accounting.booking import book_binary_fill, CENT
from .accounting.strategy import ensure_hierarchy, retail_sleeve
from .accounting.valuation import binary_mark, position_value
from .market_data.chicago_feed import CHICAGO, _market_quote
from .market_data.kalshi import NEW_YORK
from .reports.retail import retail_report
from .retail_tickets import capture, price_binary
from .security_master.setup import register_markets
from .storage import event_store, ledger_stream
from .strategies.chicago_weather import BUDGET, MAX_QTY, MIN_EDGE, decide, valid_market

SIDES = ('high', 'low')
SOURCE = 'CHICAGO_PAPER_V1'
POLICY = ('NWS hourly extremes with an illustrative 2°F forecast error (one standard deviation). '
          'Require a 5¢ model edge per contract after fees. Up to 10 contracts and $5 per side.')
LOG = logging.getLogger(__name__)


def install(db):
    with db.transaction():
        ensure_hierarchy(db)
        db.execute("""
            CREATE TABLE IF NOT EXISTS paper_stream.weather_frame (
                checkpoint bigint PRIMARY KEY REFERENCES paper_stream.snapshot(snapshot_id),
                session date NOT NULL, captured_at timestamptz NOT NULL,
                label text NOT NULL, frame jsonb NOT NULL);
            CREATE TABLE IF NOT EXISTS paper_stream.weather_entry (
                session date NOT NULL, side text NOT NULL CHECK (side IN ('high','low')),
                booking_id bigint UNIQUE NOT NULL REFERENCES paper_book.binary_fill(booking_id),
                detail jsonb NOT NULL, PRIMARY KEY(session,side));
            DROP TRIGGER IF EXISTS weather_frame_append_only ON paper_stream.weather_frame;
            CREATE TRIGGER weather_frame_append_only
                BEFORE UPDATE OR DELETE OR TRUNCATE ON paper_stream.weather_frame
                FOR EACH STATEMENT EXECUTE FUNCTION paper_stream.reject_mutation();
            GRANT SELECT ON paper_stream.weather_frame, paper_stream.weather_entry TO saix_reader;
        """)


def _contracts(rows, day):
    for r in rows:
        p = r['payload']
        if (r['kind'] == 'quote' and p.get('side') in SIDES and valid_market(r, day, p['side'])
                and p.get('standard_binary') and p.get('title') and p.get('open_time')):
            yield r['key'], p


def prepare_cycle(db, rows, day, database, enabled):
    """Perform all public reads before taking transaction locks. No real orders."""
    markets = dict(_contracts(rows, day))
    known = dict(db.execute("SELECT ticker,instrument_id FROM paper_market.instrument WHERE ticker=ANY(%s)",
                            (list(markets),)))
    missing = [dict(ticker=t, title=p['title']) for t,p in markets.items() if t not in known]
    if missing:
        known.update(register_markets(missing, database))
    held = {s for s, in db.execute('SELECT side FROM paper_stream.weather_entry WHERE session=%s', (day,))}
    plans = []
    for side in SIDES:
        at = datetime.now(UTC)
        ticket = dict(side=side, at=at.isoformat())
        evidence = None
        if side in held:
            ticket.update(status='Hold', reason='Already entered for this session. No additional purchases.')
        elif not enabled():
            ticket.update(status='Paused', reason='Observation only. Paper entries are disabled.')
        else:
            ticket.update(decide(rows, day, side, at))
            if ticket['status'] == 'Candidate':
                if ticket['ticker'] not in markets:
                    ticket.update(status='Skip', reason='Unverified security master terms.')
                else:
                    try:
                        evidence = capture(dict(product='BINARY', ticker=ticket['ticker']))
                    except Exception:
                        LOG.warning('Order book confirmation failed for %s',ticket['ticker'],exc_info=True)
                        ticket.update(status='Skip', reason='Fresh book or exchange status unavailable.')
        plans.append((ticket, evidence))
    return markets, known, plans


def confirm(ticket, evidence, terms, now):
    """Recheck economic terms, liquidity and net edge at the executable offer."""
    e = evidence
    observed = datetime.fromisoformat(e['observed_at'])
    t = ticket['ticker']
    m = e['market']
    if not datetime.fromisoformat(ticket['at']) <= observed <= now <= observed + timedelta(seconds=15):
        raise ValueError('Book confirmation is stale or out of sequence.')
    if e['exchange_status'].get('exchange_active') is not True or e['exchange_status'].get('trading_active') is not True:
        raise ValueError('Exchange unavailable.')
    if (m['ticker'] != t or m['event_ticker'] != t.rsplit('-',1)[0] or
            e['series_ticker'] != t.split('-')[0] or m['market_type'] != 'binary' or
            D(m['notional_value_dollars']) != 1 or m.get('is_provisional') or
            not datetime.fromisoformat(m['open_time']) <= observed <= now < datetime.fromisoformat(m['close_time'])):
        raise ValueError('Unconfirmed market identity or trading window.')
    fresh = _market_quote(m, m['event_ticker'], ticket['side'], 'kalshi_'+ticket['side'],
                          ticket['session'], observed)['payload']
    if any(fresh[k] != terms[k] for k in ('rules','label','close_time','open_time','title')):
        raise ValueError('Contract terms changed during confirmation.')
    if not e['yes_bid'] or not e['no_bid']:
        raise ValueError('A two-sided order book is required.')
    bid, ask = D(e['yes_bid'][0]), 1-D(e['no_bid'][0])
    if not 0 < bid < ask < 1:
        raise ValueError('Locked, crossed or invalid market.')
    fill, reason = price_binary(dict(side=ticket['outcome'], budget_usd=BUDGET), e)
    if not fill:
        raise ValueError(reason)
    qty, price, _ = fill
    depth = D(e['no_bid' if ticket['outcome']=='YES' else 'yes_bid'][1])
    qty = min(MAX_QTY, qty)
    fee = (D('.07')*D(str(e['fee_multiplier']))*qty*price*(1-price)).quantize(CENT,rounding=ROUND_CEILING)
    if (qty < 1 or qty > depth or price > D(str(ticket['price'])) or qty*price+fee > BUDGET
            or (D(str(ticket['probability']))-price)*qty - fee < MIN_EDGE*qty):
        raise ValueError('Price, size or edge no longer qualifies after fees.')
    return qty, price, fee, bid, ask, depth, observed


def _register(db, markets, ids, rows, now):
    marks = {}
    for ticker, p in markets.items():
        iid = ids[ticker]
        series, event = ticker.split('-')[0], ticker.rsplit('-',1)[0]
        db.execute("""INSERT INTO paper_market.instrument
            (instrument_id,ticker,series_ticker,event_ticker,title,rules,opens_at,closes_at,payout_usd)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1) ON CONFLICT DO NOTHING""",
            (iid,ticker,series,event,p['title'],p['rules'],p['open_time'],p['close_time']))
        if not db.execute("""SELECT 1 FROM paper_market.instrument WHERE instrument_id=%s AND ticker=%s
               AND rules=%s AND opens_at=%s AND closes_at=%s AND payout_usd=1""",
               (iid,ticker,p['rules'],p['open_time'],p['close_time'])).fetchone():
            LOG.warning('Changed terms for %s. Withholding mark and entry.', ticker)
            continue
        received = next(r['received_at'] for r in rows if r['key']==ticker)
        if (p['status']=='active' and p['bid'] and p['ask'] and p['bid'] < p['ask']
                and p['bid_size'] and p['ask_size'] and datetime.fromisoformat(p['close_time']) > now
                and timedelta() <= now-datetime.fromisoformat(received) <= timedelta(seconds=90)):
            marks[ticker] = (received, D(str(p['bid'])), D(str(p['ask'])))
    return marks


def _buy(db, book, day, ticket, e, terms, iid, now):
    qty, price, fee, bid, ask, depth, observed = confirm(ticket,e,terms,now)
    ticker = ticket['ticker']
    pid, aid = book['portfolio_id'], book['account_id']
    sid = retail_sleeve(db,pid,ticker)
    if db.execute('SELECT 1 FROM paper_book.positions WHERE account_id=%s AND instrument_id=%s',
                  (aid,iid)).fetchone():
        raise ValueError('An existing position requires a separate allocation review.')
    booking = book_binary_fill(db,pid,aid,sid,iid,ticker,observed.astimezone(NEW_YORK).date(),
               'BUY', ticket['outcome'],qty,price,fee, f"{day}-{ticket['side']}",
               'KALSHI_OBSERVED_ORDERBOOK',SOURCE)
    detail = dict(side=ticket['side'],ticker=ticker,label=terms['label'],booking_id=booking,
                  outcome=ticket['outcome'],quantity=qty,price=float(price),fee=float(fee),
                  cost=float(qty*price+fee),depth=float(depth),observed_at=e['observed_at'],
                  probability=ticket['probability'],reason=ticket['reason'])
    db.execute('INSERT INTO paper_stream.weather_entry VALUES (%s,%s,%s,%s)',
               (day,ticket['side'],booking,Jsonb(detail)))
    ticket.update(status='Filled', booking_id=booking, quantity=qty, price=float(price), fee=float(fee))
    return e['observed_at'],bid,ask


def execute(db, day, rows, prepared, enabled):
    """Must run in the same transaction as stream capture and the replay frame."""
    markets, ids, plans = prepared
    db.execute('SELECT pg_advisory_xact_lock(38041,1)')
    book = retail_report(db)
    db.execute('SELECT account_id FROM paper_book.account WHERE account_id=%s FOR UPDATE',(book['account_id'],))
    marks = _register(db,markets,ids,rows,datetime.now(UTC))
    blocked = bool(ledger_stream.audit(db)['mismatched_ids'] or event_store.reconcile(db))
    events = []
    for original,e in plans:
        ticket = dict(original,session=day.isoformat())
        ticker = ticket.get('ticker')
        if ticket['status']=='Candidate':
            try:
                now = datetime.now(UTC)
                if blocked or not enabled():
                    raise ValueError('Ledger check failed or paper entries are paused.')
                if ticker not in marks or now-datetime.fromisoformat(ticket['at']) > timedelta(seconds=45):
                    raise ValueError('Decision expired or quote could not be verified.')
                current = decide(rows, day, ticket['side'], now)
                if current.get('ticker') != ticker or current.get('outcome') != ticket['outcome']:
                    raise ValueError('Inputs no longer qualify at execution time.')
                with db.transaction():
                    marks[ticker] = _buy(db,book,day,ticket,e,markets[ticker],ids[ticker],now)
            except (ValueError, KeyError, ArithmeticError, TypeError) as exc:
                ticket.update(status='Skip',reason=str(exc) if isinstance(exc, ValueError) else 'Invalid confirmation.')
        events.append(dict(kind='decision',source='weather_paper',key=ticket['side'],session=day.isoformat(),
                           event_at=ticket['at'],received_at=datetime.now(UTC).isoformat(),
                           payload=dict(decision=ticket,confirmation=e,policy=POLICY)))
    for ticker,(at,bid,ask) in marks.items():
        db.execute('INSERT INTO paper_market.binary_quote VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                   (ids[ticker],at,bid,ask))
    event_store.ingest(db,events)
    return dict(enabled=enabled(), policy=POLICY, decisions=[r['payload']['decision'] for r in events]), marks


def save_frame(db, frame, trading, marks):
    day, checkpoint = frame['session'], frame['checkpoint']
    book = retail_report(db)
    holdings = {h['ticker']:h for h in book['positions'] if h['sleeve']=='Chicago Temperature'}
    positions = []
    for booking,detail in db.execute("""SELECT booking_id,detail FROM paper_stream.weather_entry
                                      WHERE session=%s ORDER BY booking_id""",(day,)).fetchall():
        if 'checkpoint' not in detail:
            detail['checkpoint'] = checkpoint
            db.execute('UPDATE paper_stream.weather_entry SET detail=%s WHERE booking_id=%s',
                       (Jsonb(detail),booking))
        t = detail['ticker']
        if t not in holdings:
            continue
        h = holdings[t]
        at,bid,ask = marks.get(t,(None,None,None))
        mark,_ = binary_mark(bid,ask,None,h['outcome'])
        basis = D(h['cost_basis'])
        _,pnl = position_value(h['quantity'],basis,mark)
        positions.append(dict(detail,quantity=h['quantity'],cost=float(basis),outcome=h['outcome'],
                              mark_at=at,mark=None if mark is None else float(mark),
                              pnl=None if pnl is None else float(pnl)))
    trading.update(cash=float(book['cash']),positions=positions)
    labels = [d['side'].title()+' '+d['status'].lower() for d in trading['decisions']]
    db.execute('INSERT INTO paper_stream.weather_frame VALUES (%s,%s,%s,%s,%s)',
               (checkpoint,day,frame['as_of'],' · '.join(labels),Jsonb(dict(frame,trading=trading))))


def read_frame(db, checkpoint=None):
    from .chicago import report
    if db.execute("SELECT to_regclass('paper_stream.weather_frame')").fetchone()[0]:
        saved = db.execute("""SELECT frame FROM paper_stream.weather_frame
            WHERE (%s::bigint IS NULL OR checkpoint=%s) ORDER BY checkpoint DESC LIMIT 1""",
            (checkpoint,checkpoint)).fetchone()
        if saved:
            data = saved[0]
            data['replay'] = [dict(checkpoint=k,at=at.isoformat(),label=label) for k,at,label in db.execute(
                """SELECT checkpoint,captured_at,label FROM paper_stream.weather_frame
                   WHERE session=%s ORDER BY checkpoint""",(data['session'],))]
            if checkpoint is None:
                data['as_of'] = datetime.now(UTC).isoformat()
            return data
    if checkpoint is not None:
        raise LookupError('Unknown Chicago paper checkpoint')
    return report(db)


def export_replay(db, path):
    """A self-contained, private, read-only set of recorded states, including all fills."""
    latest = read_frame(db)
    choices = latest['replay']
    selected = [c for i,c in enumerate(choices) if i in (0,1,len(choices)-1) or
                'filled' in c['label'] or i % max(1,len(choices)//20)==0]
    frames = {}
    for item in selected:
        k = item['checkpoint']
        frames[k] = read_frame(db,k) | {'replay':selected}
    bundle = json.dumps(dict(latest=latest['checkpoint'],frames=frames),allow_nan=False).replace('<',r'\u003c')
    html = Path(__file__).with_name('web').joinpath('chicago.html').read_text()
    if '<script>' not in html:
        raise ValueError('Replay template unavailable')
    Path(path).write_text(html.replace('<script>','<script>window.chicagoReplay='+bundle+';</script>\n<script>',1))
