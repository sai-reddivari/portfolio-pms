"""USD-listed paper-book distributions and splits, sourced from FMP's company endpoints."""
import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from ..market_data.price_history import DATABASE as CATALOG
from ..market_data.research_refresh import api_key, get

ACTION_DB = CATALOG.parents[1] / ".local-runtime" / "market-data" / "corporate_actions.sqlite"
ENDPOINT = "https://financialmodelingprep.com/stable/"
ELIGIBLE_SUBTYPES = ("COMMON_STOCK", "EQUITY_ETF", "BOND_ETF", "GOLD_TRUST")
SCHEMA = """
CREATE TABLE IF NOT EXISTS action_event (
    action_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, kind TEXT NOT NULL,
    ex_date TEXT NOT NULL, pay_date TEXT, record_date TEXT, declaration_date TEXT,
    dividend TEXT, numerator TEXT, denominator TEXT, frequency TEXT,
    CHECK ((kind = 'DIVIDEND' AND dividend IS NOT NULL AND numerator IS NULL AND denominator IS NULL)
        OR (kind = 'SPLIT' AND dividend IS NULL AND numerator IS NOT NULL AND denominator IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS events_by_symbol_date ON action_event(symbol, ex_date);
CREATE TABLE IF NOT EXISTS action_coverage (
    symbol TEXT NOT NULL, start TEXT NOT NULL, through TEXT NOT NULL,
    provider TEXT NOT NULL, fetched_at TEXT NOT NULL,
    PRIMARY KEY(symbol, start, through)
);
"""


class ActionReviewRequired(ValueError):
    """A cash amount or an entitlement cannot safely be derived from these terms."""


@dataclass(frozen=True)
class Action:
    action_id: str
    symbol: str
    kind: str
    ex_date: date
    pay_date: date | None = None
    dividend: Decimal | None = None
    numerator: Decimal | None = None
    denominator: Decimal | None = None

    def entitlement(self, previous_close_quantity):
        """Gross USD receivable (negative for a short) fixed before ex-date trading."""
        if self.kind != "DIVIDEND":
            raise ValueError("Entitlement requires a dividend")
        if self.pay_date is not None and self.pay_date < self.ex_date:
            raise ActionReviewRequired(f"Review special distribution timing for {self.action_id}")
        return (Decimal(previous_close_quantity) * self.dividend).quantize(
            Decimal(".01"), rounding=ROUND_HALF_UP
        )

    def split_lot(self, quantity, total_basis):
        """Return whole post-split units and unchanged signed lot cost in dollars."""
        if self.kind != "SPLIT":
            raise ValueError("Lot adjustment requires a split")
        new_quantity = Decimal(quantity) * self.numerator / self.denominator
        if new_quantity != new_quantity.to_integral_value():
            raise ActionReviewRequired(f"Cash-in-lieu terms required for {self.action_id}")
        return int(new_quantity), Decimal(total_basis)


def _date(value):
    return date.fromisoformat(value).isoformat() if value else None


def _positive(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount <= 0:
        raise ValueError(f"Unexpected corporate-action term {value}")
    return str(amount)


def _events(symbol, kind, source_rows, start, through):
    if not isinstance(source_rows, list):
        raise ValueError(f"Invalid {kind} response for {symbol}")
    if len(source_rows) >= 1000 and min(r["date"] for r in source_rows) >= start:
        raise ValueError(f"{kind} response limit might truncate history for {symbol}")
    result = {}
    for item in source_rows:
        if item["symbol"] != symbol:
            raise ValueError(f"Unexpected symbol returned for {symbol}")
        day = _date(item["date"])
        if not day or not start <= day <= through:
            continue
        frequency = item.get("frequency") if kind == "DIVIDEND" else None
        identifier = f"FMP:{symbol}:{day}:{kind}"
        if frequency:
            identifier += ":" + frequency
        row = (
            identifier, symbol, kind, day, _date(item.get("paymentDate")),
            _date(item.get("recordDate")), _date(item.get("declarationDate")),
            _positive(item["dividend"]) if kind == "DIVIDEND" else None,
            _positive(item["numerator"]) if kind == "SPLIT" else None,
            _positive(item["denominator"]) if kind == "SPLIT" else None, frequency,
        )
        if identifier in result and result[identifier] != row:
            raise ActionReviewRequired(f"Conflicting source events for {identifier}")
        result[identifier] = row
    return list(result.values())


def eligible_symbols(catalog=CATALOG):
    with closing(sqlite3.connect(Path(catalog).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return [s for s, in db.execute("""SELECT provider_symbol FROM securities
            WHERE currency='USD' AND instrument_subtype IN (?,?,?,?) ORDER BY provider_symbol""",
            ELIGIBLE_SUBTYPES)]


def refresh_actions(symbols, start, through, *, database=ACTION_DB, fetch=None):
    """Replace a verified ex-date range atomically, recording successful empty histories."""
    start, through = _date(str(start)), _date(str(through))
    if start > through:
        raise ValueError("Start is later than the cutoff")
    if fetch is None:
        key = api_key("FMP")

        def fetch(symbol, endpoint):
            return json.loads(get(ENDPOINT + endpoint,
                                  {"symbol": symbol, "limit": 1000, "apikey": key}, {}),
                              parse_float=Decimal)

    symbols = sorted(set(symbols))
    rows = []
    for symbol in symbols:
        for kind, endpoint in (("DIVIDEND", "dividends"), ("SPLIT", "splits")):
            rows.extend(_events(symbol, kind, fetch(symbol, endpoint), start, through))
    database = Path(database)
    database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db, db:
        db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
        db.executemany("DELETE FROM action_event WHERE symbol=? AND ex_date BETWEEN ? AND ?",
                       ((s, start, through) for s in symbols))
        db.executemany("INSERT INTO action_event VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        fetched = datetime.now(timezone.utc).isoformat()
        db.executemany("""INSERT INTO action_coverage VALUES (?,?,?,'FMP',?)
            ON CONFLICT(symbol,start,through) DO UPDATE SET fetched_at=excluded.fetched_at""",
            ((s, start, through, fetched) for s in symbols))
    return len(symbols), len(rows)


def load_actions(symbols, start, end, *, database=ACTION_DB):
    """Load verified ex-date events, with split processing ahead of same-date trades.

    Replay from portfolio inception. Outstanding dividend entitlements are carried across
    sale, split, session and month boundaries until their actual payable date. An absent
    pay_date leaves a receivable pending. A same-day split/dividend requires explicit
    per-share basis review before applying the two events.
    """
    start, end = _date(str(start)), _date(str(end))
    if start > end:
        raise ValueError("Start is later than the cutoff")
    results = []
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for symbol in sorted(set(symbols)):
            if not db.execute("""SELECT 1 FROM action_coverage WHERE symbol=? AND start<=?
                                  AND through>=?""", (symbol, start, end)).fetchone():
                raise ValueError(f"Missing corporate-action coverage for {symbol} during {start} to {end}")
            rows = db.execute("""SELECT action_id,symbol,kind,ex_date,pay_date,dividend,numerator,denominator
                                 FROM action_event WHERE symbol=? AND ex_date BETWEEN ? AND ?
                                 ORDER BY ex_date,kind DESC,action_id""", (symbol, start, end))
            split_dates = set()
            for eid, sym, kind, ex, pay, amount, num, den in rows:
                if kind == "SPLIT":
                    split_dates.add(ex)
                elif ex in split_dates:
                    raise ActionReviewRequired(f"Confirm dividend basis for a same-day split on {sym} {ex}")
                results.append(Action(eid,sym,kind,date.fromisoformat(ex),date.fromisoformat(pay) if pay else None,
                                      Decimal(amount) if amount is not None else None,
                                      Decimal(num) if num is not None else None,
                                      Decimal(den) if den is not None else None))
    return sorted(results, key=lambda e: (e.ex_date, e.symbol, e.kind != "SPLIT", e.action_id))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2020, 10, 22))
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    instruments, events = refresh_actions(eligible_symbols(), args.start, args.through)
    print(f"Verified FMP histories for {instruments} USD listings; stored {events} events.")
