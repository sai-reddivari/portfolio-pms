"""Local, separate paper PMS. The monitored database is only a read-only reference source."""

from decimal import Decimal
from pathlib import Path

import psycopg

from ..storage.migrations import apply_sql
from ..storage.postgres import PRIVATE
from .listed import ensure_listed_schema, register_listed_instrument

HERE = Path(__file__).parent
NAME = "saifi_paper_desk"
CONFIG = dict(host=str(PRIVATE), user="saix_owner", dbname=NAME)


def install(db):
    if db.info.dbname != NAME:
        raise ValueError("Use the dedicated paper desk database")
    with db.transaction():
        apply_sql(db, HERE.parent / "market_data" / "market_data.sql")
        ensure_listed_schema(db)
        apply_sql(db, HERE / "strategy.sql")
        apply_sql(db, HERE / "desk.sql")


def setup():
    with psycopg.connect(
        host=str(PRIVATE), user="saix_owner", dbname="postgres", autocommit=True
    ) as admin:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname=%s", (NAME,)).fetchone():
            admin.execute("CREATE DATABASE saifi_paper_desk")
    with psycopg.connect(**CONFIG) as db:
        install(db)
        with psycopg.connect(host=str(PRIVATE), user="saix_reader", dbname="postgres") as ref:
            ref.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            prices = ref.execute("""SELECT i.instrument_id,i.provider_symbol,i.name,i.instrument_subtype,p.session,p.close
                FROM paper_ref.instrument i JOIN paper_ref.resolved_price p USING(instrument_id)
                WHERE p.price_basis='AS_TRADED' AND p.provider='FMP' AND p.close>0
                  AND p.session BETWEEN '2026-12-01' AND '2026-12-16'
                  AND i.instrument_subtype IN ('EQUITY_ETF','COMMON_STOCK','BOND_ETF','GOLD_TRUST')""").fetchall()
            members = ref.execute(
                "SELECT instrument_id,reference_shares FROM paper_book.saix_benchmark_member"
            ).fetchall()
            model = ref.execute("""SELECT session,strategy,instrument_id,market_value
                FROM paper_book.institutional_holding_eod h JOIN paper_book.strategy_directory s USING(sleeve_id)
                WHERE session BETWEEN '2026-12-01' AND '2026-12-16' AND market_value>0""").fetchall()
        if not prices or len(members) != 10:
            raise ValueError("Load dated listed closes and the SAIX benchmark first")
        securities = {r[0]: r[:4] for r in prices}
        marks = {(r[0], r[4]): r[5] for r in prices}
        days = sorted({s for _, s in marks})
        for row in securities.values():
            register_listed_instrument(db, *row)
        # Local exercise prices, never written to the reference security master.
        register_listed_instrument(db, -1, "AAPL", "Apple · simulated prices", "COMMON_STOCK")
        for day in days:
            marks[-1, day] = Decimal(200 if day < days[-1] else 202)
        with db.cursor() as cur:
            cur.executemany(
                """INSERT INTO desk.price VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                [(i, d, v, "Synthetic" if i == -1 else "FMP close") for (i, d), v in marks.items()],
            )
            basket = [
                ("SAIX", d, "Index", i, n * marks[i, d])
                for d in days
                for i, n in members
                if all((j, d) in marks for j, _ in members)
            ]
            basket += [("Multi-Strategy", *row) for row in model]
            cur.executemany(
                "INSERT INTO desk.template VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", basket
            )
