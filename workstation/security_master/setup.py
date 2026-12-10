"""Prepare the ETF workshop security master while preserving instrument IDs."""
from contextlib import closing
from pathlib import Path
import sqlite3

SCHEMA = Path(__file__).with_name("schema.sql")


def prepare_master(db):
    if db.in_transaction:
        raise RuntimeError("Finish the open transaction before preparing the master.")
    old_legacy = db.execute("PRAGMA legacy_alter_table").fetchone()[0]
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("PRAGMA legacy_alter_table=ON")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            cols = {row[1] for row in db.execute("PRAGMA table_xinfo(securities)")}
            migrating = bool(cols) and "provider_symbol" not in cols
            if migrating:
                db.execute("ALTER TABLE securities RENAME TO securities_before_subtypes")
                db.execute("DROP INDEX IF EXISTS unique_spot_currency_pair")
            # Execute inside the current transaction. executescript would commit it first.
            statement = ""
            for line in SCHEMA.read_text().splitlines(True):
                statement += line
                if sqlite3.complete_statement(statement):
                    db.execute(statement)
                    statement = ""
            if migrating:
                if "instrument_type" in cols:
                    # Only the ten confirmed stocks acquire COMMON_STOCK on migration.
                    db.execute("""INSERT INTO securities
                        (instrument_id,reference_source,provider_symbol,exchange,name,currency,
                         base_currency,instrument_subtype,setup_method)
                        SELECT instrument_id,reference_source,fmp_symbol,exchange,name,currency,
                               base_currency,CASE
                                   WHEN instrument_type='FX_SPOT' THEN 'FX_SPOT'
                                   WHEN instrument_type='EQUITY' AND fmp_symbol IN
                                     ('ABNB','SNOW','DASH','UBER','HOOD','COIN','WRBY','PLTR','GDRX','AFRM')
                                   THEN 'COMMON_STOCK'
                                   WHEN instrument_type='UNCLASSIFIED' THEN 'UNCLASSIFIED'
                               END, setup_method FROM securities_before_subtypes""")
                else:
                    db.execute("""INSERT INTO securities
                        (instrument_id,reference_source,provider_symbol,exchange,name,currency,setup_method)
                        SELECT instrument_id,'FMP',fmp_symbol,exchange,name,currency,'UNKNOWN'
                        FROM securities_before_subtypes""")
                db.execute("DROP TABLE securities_before_subtypes")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("A reference failed validation; setup rolled back.")
    finally:
        db.execute(f"PRAGMA legacy_alter_table={old_legacy}")
        db.execute("PRAGMA foreign_keys=ON")


def register(db, source, symbol, name, subtype, currency=None, base=None, exchange=None, setup_method="MANUAL"):
    """Return the existing or newly assigned ID. The caller owns the transaction."""
    if not db.in_transaction or not db.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError("Start a transaction with foreign keys enabled before registering.")
    matches = db.execute("""SELECT instrument_id,name,instrument_subtype,currency,base_currency,exchange
        FROM securities WHERE reference_source=? AND provider_symbol=?
        AND (exchange IS ? OR exchange IS NULL OR ? IS NULL)""",
        (source, symbol, exchange, exchange)).fetchall()
    if matches:
        if len(matches) == 1 and matches[0][1:] == (name, subtype, currency, base, exchange):
            return matches[0][0]
        raise ValueError(f"Review the existing master entry for {source} {symbol}.")
    result = db.execute("""INSERT INTO securities
        (reference_source,provider_symbol,name,instrument_subtype,currency,base_currency,exchange,setup_method)
        VALUES (?,?,?,?,?,?,?,?)""", (source, symbol, name, subtype, currency, base, exchange, setup_method))
    return result.lastrowid


def register_markets(markets, database):
    with closing(sqlite3.connect(database)) as master:
        prepare_master(master)
        with master:
            master.execute("BEGIN IMMEDIATE")
            return {
                m["ticker"]: register(master, "KALSHI", m["ticker"], m["title"],
                                      "KALSHI_BINARY", "USD", exchange="KALSHI",
                                      setup_method="PROVIDER_IMPORT")
                for m in markets
            }
