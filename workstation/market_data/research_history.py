"""Reproduce study inputs in the private research archive; use daily_prices for the live workstation."""
import argparse
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from itertools import groupby
from pathlib import Path

from .price_history import DATABASE
from .research_cache import extract_history
from .research_refresh import api_key, live_closes

HERE = Path(__file__).parent
PRIVATE_HISTORY = DATABASE.parent / "research" / ".local-runtime" / "research_history.sqlite"


def defaults(catalog):
    with closing(sqlite3.connect(Path(catalog).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""SELECT d.*, s.instrument_subtype, s.provider_symbol FROM research_price_defaults d
                             JOIN securities s USING (instrument_id) ORDER BY d.instrument_id""")
        return [dict(r) for r in rows]


def save_history(catalog, private, configs, batches):
    """Publish the original and overlapping vintages in the isolated research store."""
    private = Path(private)
    private.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd = os.open(private, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(":memory:")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("ATTACH DATABASE ? AS history", (str(private.resolve()),))
        db.executescript("BEGIN IMMEDIATE;\n" + (HERE / "research_history.sql").read_text())
        for config in configs:
            series = config["series_id"]
            identity = (series, config["instrument_id"], config["provider_symbol"], config["provider"],
                        config["price_basis"], config["units"])
            db.execute("INSERT INTO history.series VALUES (?,?,?,?,?,?) ON CONFLICT(series_id) DO NOTHING", identity)
            if db.execute("SELECT * FROM history.series WHERE series_id=?", (series,)).fetchone() != identity:
                raise ValueError(f"Changed history definition for {series}")
        for vintage, fetched_at, observations in batches:
            for (source, digest), rows in groupby(observations, key=lambda x: (x.source_file,x.source_sha256)):
                db.execute("""INSERT INTO history.capture(source_ref,sha256,vintage,fetched_at) VALUES (?,?,?,?)
                              ON CONFLICT(source_ref,sha256) DO NOTHING""", (source,digest,vintage,fetched_at))
                capture_id, = db.execute("SELECT capture_id FROM history.capture WHERE source_ref=? AND sha256=?",
                                         (source,digest)).fetchone()
                db.executemany("""INSERT INTO history.observation VALUES (?,?,?,?,?)
                                  ON CONFLICT(series_id,session,capture_id) DO NOTHING""",
                               ((r.series_id,r.session,r.value,r.source_field,capture_id) for r in rows))
        summaries = []
        for config in configs:
            series = config["series_id"]
            count, first, last = db.execute("""SELECT count(DISTINCT session),min(session),max(session)
                                               FROM history.observation WHERE series_id=?""", (series,)).fetchone()
            if not count:
                raise ValueError(f"No prices loaded for {series}")
            summaries.append((config["provider_symbol"],count,first,last))
        return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("artifacts", type=Path, help="original artifacts.csv for cache hash verification")
    parser.add_argument("--through-us", type=date.fromisoformat, required=True)
    parser.add_argument("--through-japan", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    configs = defaults(DATABASE)
    archive = list(extract_history(args.inventory, configs, artifacts=args.artifacts))
    batches = [("archive", None, archive)]
    credentials = {}
    for config in configs:
        provider = config["provider"]
        if provider in ("FMP", "J-Quants") and provider not in credentials:
            credentials[provider] = api_key(provider)
        end = args.through_japan if provider in ("J-Quants", "FRED (Nikkei)") else args.through_us
        start = max(r.session for r in archive if r.series_id == config["series_id"])
        if end.isoformat() < start:
            raise ValueError(f"End date precedes original archive for {config['series_id']}")
        rows = live_closes(config, start, end.isoformat(), credentials.get(provider))
        batches.append(("extension", datetime.now(timezone.utc).isoformat(), rows))
    for summary in save_history(DATABASE, PRIVATE_HISTORY, configs, batches):
        print(*summary)


if __name__ == "__main__":
    main()
