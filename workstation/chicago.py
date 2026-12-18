"""Read-only Chicago dashboard and an opt-in local paper book. No broker order routes."""
import argparse
import logging
from datetime import UTC, date, datetime, timedelta
from threading import Event, Thread
from time import monotonic
from wsgiref.simple_server import make_server

import psycopg
from psycopg.conninfo import make_conninfo

from .market_data.chicago_feed import CHICAGO, collect
from .storage import event_store as store, ledger_stream
from .storage.postgres import PGDATA, prepare


POLL = 60
LOCK = (38041, 1729)
SOURCES = {"kalshi_high", "kalshi_low", "nws_hourly", "nws_station"}
LOG = logging.getLogger("saifi.chicago")


def poll(db, day, *, database=None, enabled=None):
    # No transaction stays open during a network call. Preserve failed responses
    # as health events and retire absent quotes from the visible universe.
    rows = collect(day)
    if database is not None:
        from . import weather_book
        prepared = weather_book.prepare_cycle(db, rows, day, database, enabled)
    now = datetime.now(UTC).isoformat()
    received = {r["source"] for r in rows}
    if received != SOURCES:
        raise ValueError("Missing feed response or unrecognized source")
    heartbeat = dict(kind="poll", source="chicago", key="cycle",
                     session=day.isoformat(), event_at=now, received_at=now,
                     payload={"interval": POLL, "rows": len(rows)})
    outer = db.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
    with db.transaction():
        if outer:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        ledger_stream.capture(db)
        inserted = store.ingest(db,rows)
        if database is not None:
            visible = store.current(db,sources=sorted(SOURCES))
            accepted = {(r["source"], r["key"], datetime.fromisoformat(r["received_at"])) for r in visible}
            if any((r["source"], r["key"], datetime.fromisoformat(r["received_at"])) not in accepted for r in rows):
                enabled = lambda: False
            trading, marks = weather_book.execute(db, day, rows, prepared, enabled)
            ledger_stream.capture(db)
        audit = ledger_stream.audit(db)
        heartbeat["payload"]["ledger"] = audit
        if audit["mismatched_ids"]:
            LOG.error("Ledger mismatch for %d records",len(audit["mismatched_ids"]))
        if database is not None and audit["mismatched_ids"] and any(
                d["status"] == "Filled" for d in trading["decisions"]):
            raise RuntimeError("Paper fill failed ledger reconciliation")
        inserted += store.ingest(db, [heartbeat])
        breaks = store.reconcile(db)
        if breaks:
            raise RuntimeError("Event reconciliation failed before checkpoint")
        snapshot = store.checkpoint(db)
        if database is not None:
            weather_book.save_frame(db, report(db), trading, marks)
    LOG.info("Chicago %s · %s new events · checkpoint %s", day, inserted, snapshot)
    return snapshot


def report(db):
    """A consistent reader snapshot, independent of the polling thread."""
    as_of = datetime.now(UTC)
    state = store.current(db, sources=sorted(SOURCES | {"chicago"}))
    marker = max((r for r in state if r["kind"] == "poll" and r["source"] == "chicago"),
                 key=lambda r: r["seq"], default=None)
    if marker is None:
        raise LookupError("Waiting for the first Chicago feed cycle")
    session = str(marker["session"])
    # Only show events included in this completed poll. A failed feed must
    # never make a previous quote look like it just arrived.
    floor = db.execute("""SELECT coalesce(max(seq), 0) FROM paper_stream.event
                         WHERE source='chicago' AND kind='poll' AND seq < %s""",
                       (marker["seq"],)).fetchone()[0]
    visible = [r for r in state if r["source"] in SOURCES and floor < r["seq"] < marker["seq"]]
    # The projection rejects out-of-order updates. Surface any such omission.
    if len(visible) != marker["payload"]["rows"]:
        for source, in db.execute("""SELECT DISTINCT source FROM paper_stream.event
                WHERE seq > %s AND seq < %s AND source=ANY(%s) AND NOT (seq=ANY(%s))""",
                (floor, marker["seq"], list(SOURCES), [r["seq"] for r in visible])):
            visible.append(dict(source=source, kind="health", session=session,
                                key=source, payload={"error":"Late data suppressed"}))
    total, watermark = db.execute("SELECT count(*),max(seq) FROM paper_stream.event").fetchone()
    checkpoint = db.execute("""SELECT snapshot_id,watermark FROM paper_stream.snapshot
                               ORDER BY snapshot_id DESC LIMIT 1""").fetchone()
    ledger = marker["payload"].get("ledger", {})
    breaks = store.reconcile(db)
    breaks.extend("Ledger mismatch " + key for key in ledger.get("mismatched_ids", []))
    return dict(as_of=as_of.isoformat(), session=session, last_poll=marker["received_at"],
                interval_seconds=POLL, checkpoint=checkpoint[0] if checkpoint else None,
                checkpoint_watermark=checkpoint[1] if checkpoint else None,
                ledger=ledger, watermark=watermark, events_total=total, breaks=breaks, events=visible)


def run_feed(common, day, stop):
    while not stop.is_set():
        try:
            with psycopg.connect(**common, user="saix_owner", autocommit=True) as db:
                if not db.execute("SELECT pg_try_advisory_lock(%s,%s)", LOCK).fetchone()[0]:
                    LOG.warning("Another Chicago poller already owns this database")
                    stop.wait(POLL)
                    continue
                store.install(db)
                ledger_stream.install(db)
                from .storage import pm_registry
                pm_registry.install(db)
                from . import weather_book
                from .market_data.price_history import DATABASE
                weather_book.install(db)
                switch = PGDATA.parent.parent / ("chicago-paper-" + day.isoformat() + ".enabled")

                def enabled():
                    return switch.is_file() and datetime.now(CHICAGO).date() + timedelta(days=1) == day

                with db.transaction():
                    store.restore(db)
                    if store.reconcile(db):
                        raise RuntimeError("Recovered projection does not match the event ledger")
                while not stop.is_set() and datetime.now(CHICAGO).date() <= day:
                    started = monotonic()
                    poll(db, day, database=DATABASE, enabled=enabled)
                    stop.wait(max(1, POLL - (monotonic() - started)))
                return
        except Exception:
            LOG.exception("Poller failed. Keeping the last committed snapshot and retrying.")
            stop.wait(POLL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    today = datetime.now(CHICAGO).date()
    parser.add_argument("--session", type=date.fromisoformat, default=today + timedelta(days=1))
    parser.add_argument("--port", type=int, default=8794)
    args = parser.parse_args()
    if not today <= args.session <= today + timedelta(days=1):
        parser.error("Choose today or tomorrow in Chicago")
    if not (PGDATA / "PG_VERSION").is_file():
        parser.error("An existing local workstation cluster is required")
    from .web.routes import application
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    common = prepare()
    stop = Event()
    with make_server("127.0.0.1", args.port, application(make_conninfo(**common,user="saix_reader"))) as server:
        worker = Thread(target=run_feed, args=(common, args.session, stop), daemon=True)
        worker.start()
        ops = None
        flag = PGDATA.parent.parent / ("paper-operations-" + args.session.isoformat() + ".enabled")
        if flag.is_file():
            from .operations import run_worker
            ops = Thread(target=run_worker,args=(common,args.session,stop),daemon=True)
            ops.start()
        LOG.info("http://127.0.0.1:%s/chicago · polling through %s Chicago", args.port, args.session)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            worker.join(timeout=40)
            if ops:
                ops.join(timeout=40)


if __name__ == "__main__":
    main()
