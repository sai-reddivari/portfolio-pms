"""Process and retry persisted Kalshi daily history requests."""
import psycopg

from .kalshi import daily_bars


def process_history(db):
    """Persist complete imports separately from booking. Each failed request is retryable."""
    jobs = db.execute("""SELECT instrument_id,through_at FROM paper_market.history_request
        WHERE status <> 'complete' AND through_at <= now() ORDER BY through_at,instrument_id""").fetchall()
    errors = []
    for instrument, cutoff in jobs:
        try:
            with db.transaction():
                job = db.execute("""SELECT i.series_ticker,i.ticker,i.opens_at FROM paper_market.history_request j
                    JOIN paper_market.instrument i USING(instrument_id) WHERE instrument_id=%s
                    AND through_at=%s AND status <> 'complete' FOR UPDATE OF j SKIP LOCKED""",
                    (instrument, cutoff)).fetchone()
                if not job:
                    continue
                db.execute("SELECT pg_advisory_xact_lock(%s)", (instrument,))
                series, ticker, start = job
                bars = daily_bars(series, ticker, start, cutoff)
                if not bars:
                    raise ValueError("No daily history returned")
                for end, bid, ask, last, volume in bars:
                    previous = db.execute("""SELECT revision,yes_bid,yes_ask,last_trade,volume
                        FROM paper_market.daily_bar WHERE instrument_id=%s AND period_end=%s
                        ORDER BY revision DESC LIMIT 1""", (instrument,end)).fetchone()
                    if previous and previous[1:] == (bid, ask, last, volume):
                        continue
                    db.execute("""INSERT INTO paper_market.daily_bar
                        (instrument_id,period_end,revision,yes_bid,yes_ask,last_trade,volume)
                        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                        (instrument,end,previous[0]+1 if previous else 1,bid,ask,last,volume))
                db.execute("""UPDATE paper_market.history_request SET status='complete',last_error=NULL,
                    attempts=attempts+1,finished_at=now(),row_count=%s WHERE instrument_id=%s AND through_at=%s""",
                    (len(bars),instrument,cutoff))
        except (OSError, ValueError, psycopg.Error, KeyError) as exc:
            with db.transaction():
                db.execute("""UPDATE paper_market.history_request SET status='failed',last_error=%s,
                    attempts=attempts+1 WHERE instrument_id=%s AND through_at=%s AND status<>'complete'""",
                    (str(exc)[:350], instrument, cutoff))
            errors.append(str(exc))
    return errors
