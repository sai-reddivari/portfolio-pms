"""Publish local acquisitions to the PostgreSQL reference catalog in a single transaction."""
from contextlib import closing
from pathlib import Path
import sqlite3

import psycopg
from psycopg import sql

from ..accounting.corporate_actions import ACTION_DB
from ..market_data.daily_prices import PRICE_DATABASE
from ..market_data.price_history import DATABASE
from .migrations import apply_sql
from .postgres import prepare

SCHEMA = Path(__file__).with_name("reference.sql")
PRICE_COLUMNS = "instrument_id session provider price_basis open high low close volume vwap currency units endpoint retrieved_at".split()


def source(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def publish(db, name, columns, keys, rows, fresh=False):
    """COPY into a typed staging relation, then UPSERT only changed records."""
    table = sql.Identifier("paper_ref",name)
    stage = sql.Identifier("stage_"+name)
    names = [sql.Identifier(k) for k in columns]
    values = sql.SQL(",").join(names)
    changed = [sql.Identifier(k) for k in columns if k not in keys]
    db.execute(sql.SQL("CREATE TEMP TABLE {} ON COMMIT DROP AS SELECT {} FROM {} WITH NO DATA").format(stage,values,table))
    with db.cursor().copy(sql.SQL("COPY {} ({}) FROM STDIN").format(stage,values)) as writer:
        for row in rows:
            writer.write_row(row)
    update = sql.SQL(",").join(sql.SQL("{}=excluded.{}").format(k,k) for k in changed)
    old = sql.SQL(",").join(sql.SQL("target.{}").format(k) for k in changed)
    new = sql.SQL(",").join(sql.SQL("excluded.{}").format(k) for k in changed)
    gate = sql.SQL(" AND (target.retrieved_at IS NULL OR excluded.retrieved_at >= target.retrieved_at)") if fresh else sql.SQL("")
    db.execute(sql.SQL("INSERT INTO {} AS target ({}) SELECT {} FROM {} ON CONFLICT ({}) DO UPDATE SET {} WHERE ({}) IS DISTINCT FROM ({}){}")
               .format(table,values,values,stage,sql.SQL(",").join(map(sql.Identifier,keys)),update,old,new,gate))
    db.execute(sql.SQL("DROP TABLE {}").format(stage))


def pricing_rules(db):
    configs = []
    for subtype in ["COMMON_STOCK","EQUITY_ETF","BOND_ETF","GOLD_TRUST"]:
        configs.extend([(subtype,"*","PAPER_FILL","AS_TRADED","open","Opening print in listing currency"),
                        (subtype,"*","EOD_VALUATION","AS_TRADED","close","Native close with actual shares held"),
                        (subtype,"*","RETURN_RESEARCH","ADJUSTED","close","Close adjusted for splits and distributions")])
    for subtype in ("KALSHI_EQUITY_PERPETUAL","KALSHI_INDEX_PERPETUAL","KALSHI_CRYPTO_PERPETUAL"):
        db.execute("INSERT INTO paper_ref.instrument_class VALUES (%s,'FUTURE') ON CONFLICT DO NOTHING",(subtype,))
        configs.extend([(subtype,"USD","PAPER_FILL","VENUE_SIDE","bid/ask","Timed venue quote at executable side and depth"),
                        (subtype,"USD","EOD_VALUATION","PERP_MIDNIGHT_SETTLEMENT","close","Only a venue settlement mark at the ET midnight cutoff"),
                        (subtype,"USD","INTRADAY_VALUATION","PERP_OBSERVATION","observed_mark","Timestamped settlement mark or bid/ask midpoint; basis stored on each observation")])
    configs.extend([("FX_SPOT","*","EOD_VALUATION","FX_SPOT","close","Quote currency per unit of base"),
                    ("FX_SPOT","*","PAPER_FILL","FX_SPOT","open","Provider opening FX observation"),
                    ("FX_SPOT","*","RETURN_RESEARCH","FX_SPOT","close","Quote-to-base direction follows the currency pair"),
                    ("INDEX","*","EOD_VALUATION","PRICE_INDEX","close","Provider-published index level in index points"),
                    ("INDEX","*","RETURN_RESEARCH","PRICE_INDEX","close","Published level; index methodology determines dividends"),
                    ("KALSHI_BINARY","USD","EOD_VALUATION","YES_MIDPOINT","midpoint","Closing YES bid/ask, fallback last YES. Complement for NO"),
                    ("KALSHI_BINARY","USD","PAPER_FILL","OUTCOME_SIDE","ask/bid","Buy at the outcome ask, sell at its bid using timed quotes")])
    # Do not overwrite PM policy edits on a market-data refresh.
    with db.cursor() as cur:
        cur.executemany("INSERT INTO paper_ref.pricing_rule VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",configs)


def sync(db, *, catalog=DATABASE, prices=PRICE_DATABASE, actions=ACTION_DB):
    """Sync verified captures; replay safely, preserving IDs and newer vendor records."""
    apply_sql(db,SCHEMA)
    if db.execute("SELECT to_regclass('paper_market.perp_mark')").fetchone()[0]:
        apply_sql(db,SCHEMA.with_name("reference_perps.sql"))
    with closing(source(catalog)) as ref:
        publish(db,"instrument_class",["instrument_subtype","instrument_type"],["instrument_subtype"],
                ref.execute("SELECT instrument_subtype,instrument_type FROM instrument_classes"))
        cols="instrument_id provider_symbol name instrument_subtype reference_source exchange base_currency quote_currency setup_method fmp_symbol".split()
        publish(db,"instrument",cols,["instrument_id"], ref.execute("SELECT "+",".join(cols)+" FROM securities"))
        cols="series_id instrument_id provider vendor_id field fallback_field units price_basis frequency native_calendar availability_rule revision_vintage research_use is_research_default".split()
        publish(db,"instrument_price_series",cols,["series_id"],
                ((*r[:-1],bool(r[-1])) for r in ref.execute("SELECT "+",".join(cols)+" FROM instrument_price_series")))
        pricing_rules(db)
        if ref.execute("SELECT 1 FROM sqlite_master WHERE name='daily_price_data'").fetchone():
            publish(db,"daily_price_data",PRICE_COLUMNS,PRICE_COLUMNS[:4],ref.execute("SELECT "+",".join(PRICE_COLUMNS)+" FROM daily_price_data"),fresh=True)
    if Path(prices).is_file():
        with closing(source(prices)) as hist:
            symbols = dict(db.execute("SELECT instrument_id,provider_symbol FROM paper_ref.instrument"))
            for iid,symbol in hist.execute("SELECT DISTINCT instrument_id,symbol FROM daily_price_data"):
                if symbols.get(iid)!=symbol:
                    raise ValueError(f"Price identity mismatch for {iid}, {symbol}")
            publish(db,"daily_price_data",PRICE_COLUMNS,PRICE_COLUMNS[:4],
                    hist.execute("SELECT "+",".join(PRICE_COLUMNS)+" FROM daily_price_data"),fresh=True)
    if db.execute("SELECT to_regclass('public.daily_close')").fetchone()[0]:
        db.execute("""INSERT INTO paper_ref.daily_price_data
            (instrument_id,session,provider,price_basis,close,currency,units,endpoint)
            SELECT d.instrument_id,d.session,d.source,'AS_TRADED',d.price,d.currency,
                   d.currency||' per share','public.daily_close'
            FROM public.daily_close d JOIN paper_ref.instrument USING(instrument_id) ON CONFLICT DO NOTHING""")
    if Path(actions).is_file():
        with closing(source(actions)) as a:
            ids = dict(db.execute("SELECT provider_symbol,instrument_id FROM paper_ref.instrument WHERE reference_source='FMP'"))
            cols="action_id instrument_id kind ex_date pay_date record_date declaration_date dividend numerator denominator frequency provider".split()
            actcols = ["symbol" if c=="instrument_id" else c for c in cols[:-1]]
            def events():
                for action,symbol,*r in a.execute("SELECT "+",".join(actcols)+" FROM action_event"):
                    yield (action,ids[symbol],*r,"FMP")
            # Vendor corrections may withdraw an event. Replace only verified coverage.
            ranges = list(a.execute("SELECT symbol,start,through,provider,fetched_at FROM action_coverage"))
            source_ids={k for k, in a.execute("SELECT action_id FROM action_event")}
            for symbol,start,end,provider,_ in ranges:
                existing=db.execute("SELECT action_id FROM paper_ref.corporate_action WHERE instrument_id=%s AND provider=%s AND ex_date BETWEEN %s AND %s",
                                    (ids[symbol],provider,start,end)).fetchall()
                stale=[k for k, in existing if k not in source_ids]
                if stale:
                    db.execute("DELETE FROM paper_ref.corporate_action WHERE action_id=ANY(%s)",(stale,))
            publish(db,"corporate_action",cols,["action_id"],events())
            cols="instrument_id start_date through_date provider fetched_at".split()
            publish(db,"action_coverage",cols,cols[:4],((ids[s],*r) for s,*r in ranges))


if __name__=="__main__":
    with psycopg.connect(**prepare(),user="saix_owner") as conn:
        sync(conn)
        print("Published",conn.execute("SELECT count(*) FROM paper_ref.security_master").fetchone()[0],"instruments")
