"""Read-only links between the booking journal, fills, cash, and the event stream.

No transaction is rebooked. The ledger's recorded time is separate from the first
time the stream reads a row. Never synthesize a fill time from an accounting date.
"""
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

from . import event_store as store


def install(db):
    with db.transaction():
        db.execute("""
        CREATE OR REPLACE VIEW paper_stream.ledger_source AS
        WITH entries AS (
          SELECT b.booking_id, 'booking' AS kind, b.booking_id AS row_id,
                 NULL::timestamptz AS event_at, '{}'::jsonb AS detail
          FROM paper_book.booking b
          UNION ALL SELECT booking_id,'cash',cash_entry_id,NULL,
                  jsonb_build_object('type',kind,'amount',amount::text) FROM paper_book.cash_entry
          UNION ALL SELECT f.booking_id,'listed',f.booking_id,d.effective_at,
                  jsonb_build_object('instrument',f.instrument_id,'symbol',f.symbol,
                        'quantity',f.quantity::text,'price',f.price::text,'fee',f.fee::text)
                  FROM paper_book.listed_fill f LEFT JOIN paper_book.saix_fill_detail d USING(booking_id)
          UNION ALL SELECT booking_id,'binary',booking_id,NULL,
                  jsonb_build_object('instrument',instrument_id,'symbol',ticker,'side',outcome,
                        'action',action,'quantity',quantity::text,'price',price::text,'fee',fee::text)
                  FROM paper_book.binary_fill
          UNION ALL SELECT booking_id,'perp',booking_id,opened_at,
                  jsonb_build_object('instrument',instrument_id,'symbol',ticker,
                        'quantity',signed_quantity::text,'price',price::text,'fee',fee::text)
                  FROM paper_book.perp_fill
          UNION ALL SELECT booking_id,'fx',booking_id,filled_at,
                  jsonb_build_object('instrument',instrument_id,'usd',usd_quantity::text,
                        'jpy_per_usd',jpy_per_usd::text,'fee_jpy',fee_jpy::text,
                        'decision_utc',decision_at AT TIME ZONE 'UTC')
                  FROM paper_book.fx_spot_fill
        )
        SELECT e.kind || '/' || e.row_id AS source_id, e.kind, e.event_at,
               b.event_date AS session, e.detail || jsonb_build_object(
                   'booking_id',b.booking_id,'portfolio_id',b.portfolio_id,
                   'account_id',b.account_id,'sleeve_id',b.sleeve_id,
                   'origin',b.source,'external_id',b.external_id,
                   'currency',a.currency,'booked_at_utc',b.recorded_at AT TIME ZONE 'UTC') AS detail
        FROM entries e JOIN paper_book.booking b USING (booking_id)
        JOIN paper_book.account a USING (account_id);
        GRANT SELECT ON paper_stream.ledger_source TO saix_reader;
        """)


def capture(db):
    """Append newly visible ledger rows once. Identity comes from table and primary key."""
    rows = db.execute("""
        SELECT l.source_id,l.kind,l.event_at,l.session,l.detail
        FROM paper_stream.ledger_source l
        WHERE NOT EXISTS (SELECT FROM paper_stream.event e
            WHERE e.source='ledger' AND e.source_id=l.source_id)
        ORDER BY (detail->>'booking_id')::bigint,kind,source_id
    """).fetchall()
    if not rows:
        return 0
    observed = datetime.now(UTC).isoformat()
    return store.ingest(db, [dict(kind=kind, key=identity, source="ledger", source_id=identity,
                                  event_at=at.isoformat() if at else None, received_at=observed,
                                  session=day.isoformat(), payload=detail)
                             for identity,kind,at,day,detail in rows])


def audit(db):
    """Cross-check record content and totals without producing any bookings."""
    breaks = db.execute("""
        SELECT source_id FROM paper_stream.ledger_source l FULL JOIN
          (SELECT source_id,kind,session,event_at,payload FROM paper_stream.event
           WHERE source='ledger') e USING(source_id)
        WHERE (l.kind,l.session,l.event_at,l.detail) IS DISTINCT FROM
              (e.kind,e.session,e.event_at,e.payload) ORDER BY source_id
    """).fetchall()
    totals = db.execute("""
        SELECT kind,count(*) FROM paper_stream.event WHERE source='ledger' GROUP BY kind
    """).fetchall()
    return {"records":dict(totals), "mismatched_ids":[r[0] for r in breaks]}


def decision_clock(session, feed):
    """Internal deadlines for a caller-supplied eligible trading day. Never vendor guarantees."""
    hour, minute, zone = {
        "us_close": (16, 30, "America/New_York"),
        "usdjpy_inputs": (17, 0, "America/New_York"),
        "usdjpy_decision": (17, 5, "America/New_York"),
    }[feed]
    return datetime.combine(session,time(hour,minute),ZoneInfo(zone)).astimezone(UTC)


def available_at_cutoff(session, feed, received_at, recorded_at, *, event_at=None):
    cutoff = decision_clock(session,feed)
    timestamps = [received_at, recorded_at] + ([event_at] if event_at is not None else [])
    return all(t is not None and t.utcoffset() is not None and t <= cutoff for t in timestamps)
