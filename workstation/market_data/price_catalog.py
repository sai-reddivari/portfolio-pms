"""Migrate the portable benchmark seed and publish coverage from the local private price store."""
from contextlib import closing
from pathlib import Path
import sqlite3

HERE = Path(__file__).parent


def apply_sql(db, script):
    # executescript() commits any pending transaction, including a multi-step migration.
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("Incomplete SQL statement")


def publish_coverage(catalog, private):
    """Keep raw licensed research histories private. Publish seed observations and coverage metadata."""
    with closing(sqlite3.connect(Path(catalog).resolve().as_uri()+"?mode=rw", uri=True, timeout=30)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("ATTACH DATABASE ? AS feed", (Path(private).resolve().as_uri()+"?mode=ro",))
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT type FROM main.sqlite_schema WHERE name='closing_prices'").fetchone()
        script = (HERE/"daily_price_data.sql").read_text()
        # The portable catalog can enforce master identity directly in the same database.
        apply_sql(db,script.replace("instrument_id INTEGER NOT NULL,",
                                    "instrument_id INTEGER NOT NULL REFERENCES securities(instrument_id),",1))
        if old == ("table",):
            # Preserve every historical record, including records outside the current refreshed range.
            db.execute("""INSERT INTO main.daily_price_data
                (instrument_id,symbol,session,provider,price_basis,close,currency,units,endpoint,retrieved_at)
                SELECT c.instrument_id,s.provider_symbol,c.price_date,c.price_source,'AS_TRADED',c.price,
                       coalesce(c.currency,s.currency),'USD per share','workshop seed','unknown'
                FROM closing_prices c JOIN securities s USING (instrument_id)""")
            db.execute("DROP VIEW IF EXISTS price_coverage")
            db.execute("DROP TABLE closing_prices")
        if old != ("view",):
            apply_sql(db,(HERE/"closing_prices_compat.sql").read_text())
        # Project only the seed's existing observation keys. The full licensed histories stay local.
        db.execute("""UPDATE main.daily_price_data AS seed SET
              (open,high,low,close,volume,vwap,endpoint,retrieved_at) =
              (src.open,src.high,src.low,src.close,src.volume,src.vwap,src.endpoint,src.retrieved_at)
            FROM feed.daily_price_data AS src
            WHERE (seed.instrument_id,seed.session,seed.provider,seed.price_basis) =
                  (src.instrument_id,src.session,src.provider,src.price_basis)
              AND seed.retrieved_at IS NOT src.retrieved_at""")
        apply_sql(db,(HERE/"price_series.sql").read_text())
        missing = db.execute("""SELECT src.symbol FROM feed.daily_price_data src
          LEFT JOIN securities s ON s.instrument_id=src.instrument_id AND s.provider_symbol=src.symbol
          WHERE s.instrument_id IS NULL LIMIT 1""").fetchone()
        if missing:
            raise ValueError(f"Private price store and security master disagree on {missing[0]}")
        db.execute("DELETE FROM daily_price_coverage")
        db.execute("""INSERT INTO daily_price_coverage
            SELECT instrument_id,provider,price_basis,count(*),min(session),max(session),max(retrieved_at)
            FROM feed.daily_price_data GROUP BY instrument_id,provider,price_basis""")
        if db.execute("PRAGMA main.foreign_key_check").fetchone():
            raise ValueError("Inconsistent master references in price catalog")
