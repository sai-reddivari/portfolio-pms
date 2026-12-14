"""The workshop's PostgreSQL reporting projection and its local PMS view."""
import sqlite3
from contextlib import closing
from datetime import date
from urllib.parse import parse_qs

from ..market_data.price_history import DATABASE, trading_days

SCHEMA = """
CREATE TABLE IF NOT EXISTS benchmark_member (
    instrument_id bigint PRIMARY KEY, symbol text UNIQUE NOT NULL, name text NOT NULL,
    reference_date date NOT NULL, reference_shares integer NOT NULL CHECK (reference_shares > 0)
);
CREATE TABLE IF NOT EXISTS daily_close (
    instrument_id bigint NOT NULL REFERENCES benchmark_member, session date NOT NULL,
    price numeric NOT NULL CHECK (price > 0), currency text NOT NULL CHECK (currency='USD'),
    source text NOT NULL CHECK (source='FMP'), PRIMARY KEY (instrument_id,session)
);
CREATE OR REPLACE VIEW benchmark_daily AS
    SELECT m.symbol,m.name,m.reference_shares,p.session,p.price,p.currency,p.source,
           m.reference_shares*p.price AS value,
           m.reference_shares*p.price / sum(m.reference_shares*p.price)
                OVER (PARTITION BY p.session) AS weight
    FROM benchmark_member m JOIN daily_close p USING (instrument_id);
"""


def publish(db, end, database=DATABASE):
    """Refresh one dedicated reporting database atomically from validated workshop closes."""
    start = "2026-09-30"
    expected = trading_days(start, end)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as src:
        src.execute("BEGIN")
        members = src.execute("""SELECT instrument_id,fmp_symbol,name,reference_date,reference_shares
            FROM benchmark_members JOIN securities USING(instrument_id)
            WHERE benchmark_id='Benchmark 1' AND reference_date=?""", (start,)).fetchall()
        closes = src.execute("""SELECT p.instrument_id,p.price_date,p.price,p.currency,p.price_source
            FROM closing_prices p JOIN benchmark_members m USING(instrument_id)
            WHERE m.benchmark_id='Benchmark 1' AND m.reference_date=? AND p.price_source='FMP'
            AND p.price_date BETWEEN ? AND ?""", (start, start, end)).fetchall()
    if len(members) != 10 or any(m[4] != 20 for m in members):
        raise ValueError("Expected the ten members and 20 reference shares of Benchmark 1.")
    if {(r[0], r[1]) for r in closes} != {(m[0], d) for m in members for d in expected}:
        raise ValueError("Incomplete price history. Load this range into SQLite first.")
    with db.transaction(), db.cursor() as cur:
        cur.execute(SCHEMA)
        # This is a derived read model. Readers see the old or the complete new publication.
        cur.execute("DELETE FROM daily_close")
        cur.execute("DELETE FROM benchmark_member")
        cur.executemany("INSERT INTO benchmark_member VALUES (%s,%s,%s,%s,%s)", members)
        cur.executemany("INSERT INTO daily_close VALUES (%s,%s,%s,%s,%s)", closes)
        cur.execute("GRANT SELECT ON benchmark_daily TO saix_reader")
    return len(closes)


def get_report(dsn, query):
    import psycopg
    params = parse_qs(query, keep_blank_values=True)
    if set(params) - {"date"} or len(params.get("date", [])) > 1:
        raise ValueError("Use a single date in YYYY-MM-DD format.")
    requested = params.get("date", [None])[0]
    if requested is not None:
        requested = date.fromisoformat(requested)
    with psycopg.connect(dsn, connect_timeout=3) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        canonical = db.execute("SELECT to_regclass('paper_book.saix_basket_prices')").fetchone()[0]
        # Publish weights only when the entire fixed basket has a valuation.
        source = "(SELECT * FROM paper_book.saix_basket_prices WHERE priced_members=10) AS prices" if canonical else "benchmark_daily"
        dates = [r[0] for r in db.execute(f"SELECT DISTINCT session FROM {source} ORDER BY session")]
        if not dates or (requested is not None and requested not in dates):
            raise LookupError("No priced benchmark for that session.")
        day = requested or dates[-1]
        members = [dict(ticker=ticker, name=name, reference_shares=shares, close=float(price),
                        currency=currency, source=source, value_usd=float(value), weight=float(weight))
                   for ticker,name,shares,price,currency,source,value,weight in
                   db.execute(f"""SELECT symbol,name,reference_shares,price,currency,source,value,weight
                                FROM {source} WHERE session=%s ORDER BY weight DESC""", (day,))]
    return dict(benchmark_id="Benchmark 1", name="SAIX Ten-Stock Reference Index", session=day.isoformat(), source="FMP", currency="USD",
                reference_basket_value_usd=round(sum(m["value_usd"] for m in members), 2),
                sessions=[d.isoformat() for d in dates], members=members)
