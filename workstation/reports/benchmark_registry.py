"""Register supported comparison indices and publish effective-dated fund eligibility."""
from contextlib import closing
from datetime import date
from pathlib import Path
import argparse
import sqlite3

from psycopg.rows import dict_row

from ..market_data.daily_prices import DATABASE, PRICE_DATABASE, refresh
from ..security_master.setup import register
from ..storage.migrations import apply_sql

SAIX = "SAIX Ten-Stock Reference Index"
# Stable slug, public name, vendor symbol, level methodology
INDICES = (
    ("sp-500", "S&P 500", "SP500", "Price return"),
    ("nasdaq-100", "Nasdaq-100", "NASDAQ100", "Price return"),
    ("dow-industrials", "Dow Jones Industrial Average", "DJIA", "Price return"),
    ("topix", "TOPIX", "0000", "Price return"),
    ("nikkei-225", "Nikkei 225", "NIKKEI225", "Price return"),
    ("us-corporate-bonds", "ICE BofA US Corporate Index", "BAMLCC0A0CMTRIV", "Total return"),
)


def refresh_levels(through):
    """Refresh four US index feeds. Japanese index levels use their existing price feeds."""
    symbols = []
    with closing(sqlite3.connect(DATABASE)) as catalog, catalog:
        catalog.execute("PRAGMA foreign_keys=ON")
        catalog.execute("BEGIN IMMEDIATE")
        for slug, name, symbol, methodology in INDICES:
            if slug in ("topix", "nikkei-225"):
                continue
            register(catalog, "FRED", symbol, name, "INDEX", "USD", setup_method="PROVIDER_IMPORT")
            symbols.append(symbol)
    return refresh(DATABASE, PRICE_DATABASE, through, through, symbols=symbols)


def publish_registry(db):
    with db.transaction():
        apply_sql(db, Path(__file__).with_suffix(".sql"))
        definitions = [("benchmark-1", SAIX, None, "Fixed reference shares")] + list(INDICES)
        with db.cursor() as cur:
            cur.executemany("""INSERT INTO paper_book.benchmark(slug,name,level_symbol,methodology)
                VALUES (%s,%s,%s,%s) ON CONFLICT (slug) DO UPDATE SET
                name=excluded.name,level_symbol=excluded.level_symbol,methodology=excluded.methodology""", definitions)
        db.execute("""INSERT INTO paper_book.benchmark_eligibility(portfolio_id,slug,purpose,effective_from)
            SELECT p.portfolio_id,b.slug,CASE WHEN b.slug='benchmark-1' THEN 'Tracking' ELSE 'Comparison' END,
                date '2026-10-01'
            FROM paper_book.portfolio p CROSS JOIN paper_book.benchmark b
            WHERE (p.name='SAIX ETF Portfolio' AND b.slug='benchmark-1')
               OR (p.name='Institutional Multi-Strategy' AND b.slug<>'benchmark-1')
            ON CONFLICT DO NOTHING""")


def benchmarks(db, slug=None):
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT b.slug,b.name,b.methodology,b.level_symbol,i.instrument_id,
                    o.session,o.close,o.provider,
                    coalesce((SELECT jsonb_agg(jsonb_build_object('portfolio',p.name,'purpose',e.purpose,
                        'effective_from',e.effective_from,'effective_to',e.effective_to) ORDER BY p.name)
                        FROM paper_book.benchmark_eligibility e JOIN paper_book.portfolio p USING(portfolio_id)
                        WHERE e.slug=b.slug),'[]') AS eligibility
                FROM paper_book.benchmark b
                LEFT JOIN paper_ref.security_master i ON i.provider_symbol=b.level_symbol AND i.instrument_type='INDEX'
                LEFT JOIN LATERAL (SELECT session,close,provider FROM paper_ref.resolved_price
                        WHERE instrument_id=i.instrument_id ORDER BY session DESC LIMIT 1) o ON true
                ORDER BY b.slug<>'benchmark-1',b.name""")
        rows = cur.fetchall()
        if slug is None:
            return {"benchmarks": rows}
        selected = next((r for r in rows if r["slug"] == slug), None)
        if selected is None:
            raise LookupError("Unknown benchmark")
        cur.execute("""SELECT session,close,provider FROM paper_ref.resolved_price
            WHERE instrument_id=%s ORDER BY session DESC LIMIT 30""", (selected["instrument_id"],))
        return {**selected, "levels": cur.fetchall()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    for row in refresh_levels(parser.parse_args().through):
        print(*row)

