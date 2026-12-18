"""Advance the two listed paper books through verified 2026 market closes."""
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from math import isfinite
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from psycopg.pq import TransactionStatus

from . import corporate_actions, institutional
from ..market_data import daily_prices, price_catalog
from ..market_data.price_history import trading_days
from ..reports import saix_book
from ..storage import reference_sync
from ..strategies.saix import US_EASTERN, timestamp

UTC = timezone.utc
BASELINE = date(2026, 12, 16)
TARGET_TIME = time(17, 10)
CATALOG = daily_prices.DATABASE
PRICES = daily_prices.PRICE_DATABASE
ACTIONS = corporate_actions.ACTION_DB
LISTED_BASES = {"AS_TRADED": "non-split-adjusted", "ADJUSTED": "dividend-adjusted"}
PRICE_INSERT = "INSERT OR IGNORE INTO daily_price_data VALUES (" + ",".join("?" * 15) + ")"


class NotReady(Exception):
    """A known condition the close scheduler may display."""

    def __init__(self, reason):
        self.reason = reason


def _at(day, clock):
    return datetime.combine(day, clock, US_EASTERN)


def _candidate(now):
    local = now.astimezone(US_EASTERN)
    day = local.date()
    if day.year != 2026 or day < BASELINE:
        return None, "calendar"
    if not trading_days(str(day), str(day)):
        return None, "non_session"
    if now < _at(day, TARGET_TIME):
        return None, "before_close_window"
    return day, None


def _status(state, reason, session=None, **fields):
    return dict(state=state, reason=reason, session=str(session) if session else None, **fields)


def _cutoffs(db):
    institutional_day, = db.execute("""SELECT max(e.session)
        FROM paper_book.institutional_eod e JOIN paper_book.sleeve s USING(sleeve_id)
        JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name=%s""", (institutional.NAME,)).fetchone()
    saix_day = date.fromisoformat(saix_book.booked_cutoff(db))
    for day in (institutional_day, saix_day):
        if day is None or day < BASELINE or not trading_days(str(day), str(day)):
            raise NotReady("unverified_book_cutoff")
    return institutional_day, saix_day


def _sleeve_eod(db, cutoffs):
    result = {}
    for table in ("institutional_eod", "institutional_holding_eod", "position_performance_eod", "saix_eod"):
        is_saix = table == "saix_eod"
        if table in ("institutional_eod", "institutional_holding_eod"):
            portfolio = "JOIN paper_book.sleeve s USING(sleeve_id)"
        else:
            portfolio = ""
        result[table] = list(db.execute(f"""SELECT e.* FROM paper_book.{table} e
            {portfolio} JOIN paper_book.portfolio p USING(portfolio_id)
            WHERE p.name=%s AND e.session<=%s ORDER BY e.session,to_jsonb(e)""",
            (saix_book.FUND if is_saix else institutional.NAME, cutoffs[1] if is_saix else cutoffs[0])))
    return result


def _guard_proposals(db, end, *, lock=False):
    if lock:
        db.execute("LOCK TABLE paper_book.listed_trade_proposal IN SHARE MODE NOWAIT")
    pending, = db.execute("""SELECT EXISTS(
        SELECT FROM paper_book.listed_trade_proposal p
        WHERE p.execution_session<=%s AND NOT EXISTS(
            SELECT FROM paper_book.booking b WHERE b.account_id=p.account_id
            AND b.source='INSTITUTIONAL_CSV' AND b.external_id=p.proposal_id))""", (end,)).fetchone()
    if pending:
        raise NotReady("pending_listed_proposal")


def _copy(source, target):
    with closing(reference_sync.source(source)) as original, closing(sqlite3.connect(target)) as staged:
        original.backup(staged)


def _received(stamp, after, upper):
    try:
        receipt = datetime.fromisoformat(stamp)
        return receipt.utcoffset() is not None and after <= receipt <= upper
    except (TypeError, ValueError):
        return False


def _price_row(db, item, basis, day):
    return db.execute("""SELECT * FROM daily_price_data
        WHERE instrument_id=? AND session=? AND provider='FMP' AND price_basis=?""",
        (item["instrument_id"], str(day), basis)).fetchone()


def _valid_price(row, item, basis, day, upper):
    if not row:
        return False
    fx = basis == "FX_SPOT"
    route = "full" if fx else LISTED_BASES[basis]
    close = _at(day, time(17)) if fx else datetime.fromisoformat(timestamp(str(day), "close"))
    opening = row[5]
    return (row[:5] == (item["instrument_id"], item["symbol"], str(day), "FMP", basis)
            and row[11] == item["currency"] and row[13] == daily_prices.FMP + route
            and _received(row[14], close, upper)
            and isfinite(row[8]) and row[8] > 0
            and (opening is not None or basis == "ADJUSTED")
            and all(value is None or (isfinite(value) and value > 0) for value in row[5:8]))


def _stage_prices(catalog, prices, scratch, instruments, days, now, *, fx=False):
    bases = ("FX_SPOT",) if fx else tuple(LISTED_BASES)
    with closing(sqlite3.connect(prices)) as staged, staged:
        for day in days:
            missing = {}
            for symbol, item in instruments.items():
                for basis in bases:
                    row = _price_row(staged, item, basis, day)
                    if row is None:
                        missing.setdefault(symbol, []).append(basis)
                    elif not _valid_price(row, item, basis, day, now):
                        raise NotReady("invalid_cached_price")
            if not missing:
                continue
            daily_prices.refresh(catalog, scratch, day, day, sorted(missing), since=day)
            upper = datetime.now(UTC)
            with closing(reference_sync.source(scratch)) as capture:
                for symbol, needed in missing.items():
                    item = instruments[symbol]
                    for basis in needed:
                        row = _price_row(capture, item, basis, day)
                        if not _valid_price(row, item, basis, day, upper):
                            raise NotReady("incomplete_price_capture")
                        staged.execute(PRICE_INSERT, row)
    price_catalog.publish_coverage(catalog, prices)


def _historical_actions(db, through):
    return set(db.execute("SELECT * FROM action_event WHERE ex_date<=?", (str(through),)))


def _stage_actions(actions, symbols, previous, end, now):
    start = institutional.OPENING
    with closing(reference_sync.source(actions)) as staged:
        saved = _historical_actions(staged, previous)
        existing = dict(staged.execute("""SELECT symbol,fetched_at FROM action_coverage
            WHERE start=? AND through=? AND provider='FMP'""", (str(start), str(end))))
    close = datetime.fromisoformat(timestamp(str(end), "close"))
    if not all(_received(existing.get(symbol), close, now) for symbol in symbols):
        corporate_actions.refresh_actions(symbols, start, end, database=actions)
        now = datetime.now(UTC)
    with closing(reference_sync.source(actions)) as staged:
        coverage = dict(staged.execute("""SELECT symbol,fetched_at FROM action_coverage
            WHERE start=? AND through=? AND provider='FMP'""", (str(start), str(end))))
        if not all(_received(coverage.get(symbol), close, now) for symbol in symbols):
            raise NotReady("incomplete_action_capture")
        if saved != _historical_actions(staged, previous):
            raise NotReady("historical_action_revision")
    corporate_actions.load_actions(symbols, start, end, database=actions)


def _promote(catalog, prices, actions=None):
    # Keep other local readers on SQLite's normal locking and never replace the database files.
    # The catalog and attached caches use rollback journals for one atomic SQLite commit.
    with closing(sqlite3.connect(Path(CATALOG).resolve().as_uri() + "?mode=rw", uri=True)) as live, live:
        caches = {"live_price": PRICES}
        staged = {"saved_catalog": catalog, "saved_price": prices}
        if actions is not None:
            caches["live_action"] = ACTIONS
            staged["saved_action"] = actions
        for schema, path in (caches | staged).items():
            mode = "rw" if schema in caches else "ro"
            live.execute(f"ATTACH DATABASE ? AS {schema}", (Path(path).resolve().as_uri() + f"?mode={mode}",))
        live.execute("BEGIN IMMEDIATE")
        for schema in ("main", *caches):
            if live.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] not in {"delete", "truncate", "persist"}:
                raise NotReady("cache_journal_mode")
        comparisons = [
            ("main.securities", "saved_catalog.securities"),
            ("saved_catalog.securities", "main.securities"),
            ("main.daily_price_data", "saved_catalog.daily_price_data"),
            ("saved_catalog.daily_price_data", "main.daily_price_data"),
            ("live_price.daily_price_data", "saved_price.daily_price_data"),
        ]
        if actions is not None:
            comparisons.append(("live_action.action_event", "saved_action.action_event"))
        for source, target in comparisons:
            if live.execute(f"SELECT * FROM {source} EXCEPT SELECT * FROM {target} LIMIT 1").fetchone():
                raise NotReady("cache_changed")
        live.execute("INSERT OR IGNORE INTO live_price.daily_price_data SELECT * FROM saved_price.daily_price_data")
        if actions is not None:
            live.execute("INSERT OR IGNORE INTO live_action.action_event SELECT * FROM saved_action.action_event")
            live.execute("""INSERT INTO live_action.action_coverage SELECT * FROM saved_action.action_coverage WHERE true
                ON CONFLICT(symbol,start,through) DO UPDATE SET fetched_at=excluded.fetched_at
                WHERE excluded.provider=action_coverage.provider AND excluded.fetched_at>action_coverage.fetched_at""")
        live.execute("DELETE FROM main.daily_price_coverage")
        live.execute("INSERT INTO main.daily_price_coverage SELECT * FROM saved_catalog.daily_price_coverage")


def _guard_reference(db, instrument_ids, cutoff):
    prices = set(db.execute("""SELECT * FROM paper_ref.daily_price_data
        WHERE instrument_id=ANY(%s) AND provider='FMP' AND session BETWEEN %s AND %s""",
        (instrument_ids, institutional.DECISION, cutoff)))
    actions = set(db.execute("""SELECT * FROM paper_ref.corporate_action
        WHERE instrument_id=ANY(%s) AND provider='FMP' AND ex_date BETWEEN %s AND %s""",
        (instrument_ids, institutional.OPENING, cutoff)))
    return prices, actions


def _verify_published_prices(db, prices, ids, start, end, bases):
    columns = ",".join(reference_sync.PRICE_COLUMNS)
    posted = set(db.execute(f"""SELECT {columns} FROM paper_ref.daily_price_data
        WHERE instrument_id=ANY(%s) AND provider='FMP' AND price_basis=ANY(%s)
        AND session BETWEEN %s AND %s""", (ids, list(bases), start, end)))
    with closing(reference_sync.source(prices)) as cache:
        marks = ",".join("?" for _ in ids)
        basis_marks = ",".join("?" for _ in bases)
        saved = set()
        for iid, session, provider, basis, *values in cache.execute(f"""SELECT {columns}
            FROM daily_price_data WHERE instrument_id IN ({marks}) AND provider='FMP'
            AND price_basis IN ({basis_marks}) AND session BETWEEN ? AND ?""",
            (*ids, *bases, str(start), str(end))):
            *numbers, currency, units, endpoint, receipt = values
            observed = tuple(Decimal(str(value)) if value is not None else None for value in numbers)
            saved.add((iid, date.fromisoformat(session), provider, basis, *observed,
                       currency, units, endpoint, datetime.fromisoformat(receipt)))
    if posted != saved:
        raise NotReady("published_price_mismatch")


def _lock(db):
    locked, = db.execute("SELECT pg_try_advisory_xact_lock(38041,1)").fetchone()
    if not locked:
        raise NotReady("book_busy")


def _publish(db, cutoffs, target, catalog, prices, actions, instruments, reference_prices, *, core_enabled=False):
    with db.transaction():
        _lock(db)
        if _cutoffs(db) != cutoffs:
            raise NotReady("book_cutoff_changed")
        _guard_proposals(db, target, lock=True)
        prior = _sleeve_eod(db, cutoffs)
        instrument_ids = [item["instrument_id"] for item in instruments.values()]
        previous_prices, previous_actions = _guard_reference(db, instrument_ids, max(cutoffs))
        reference_sync.sync(db, catalog=catalog, prices=reference_prices, actions=actions)
        next_prices, next_actions = _guard_reference(db, instrument_ids, max(cutoffs))
        _verify_published_prices(db, prices, instrument_ids, min(cutoffs) + timedelta(days=1), target, LISTED_BASES)
        if not previous_prices <= next_prices or previous_actions != next_actions:
            raise NotReady("historical_reference_revision")
        if cutoffs[0] < target:
            institutional.refresh_book(db, target)
            if core_enabled:
                from ..strategies import core_pm
                core_pm.execute_due(db, target, previous=cutoffs[0])
        if cutoffs[1] < target:
            saix_book.extend_reference(db, target, catalog=catalog, prices_database=prices)
        if _cutoffs(db) != (target, target) or _sleeve_eod(db, cutoffs) != prior:
            raise NotReady("eod_reconciliation")
        # Promote verified append-only captures last. A failed PG commit can replay the same cache.
        _promote(catalog, prices, actions)


def _publish_fx(db, target, root):
    """Try USDJPY only after the listed transaction has committed."""
    catalog, prices, scratch = (root / name for name in ("fx_catalog", "fx_prices", "fx_capture"))
    _copy(CATALOG, catalog)
    _copy(PRICES, prices)
    fx, = [item for item in daily_prices.instruments(catalog)
           if item["symbol"] == "USDJPY" and item["provider"] == "FMP" and item["instrument_type"] == "FX"]
    _stage_prices(catalog, prices, scratch, {"USDJPY": fx}, [target], datetime.now(UTC), fx=True)
    with closing(reference_sync.source(prices)) as staged:
        row = _price_row(staged, fx, "FX_SPOT", target)
    with db.transaction():
        _lock(db)
        columns = reference_sync.PRICE_COLUMNS
        reference_sync.publish(db, "daily_price_data", columns, columns[:4],
                               [(row[0], *row[2:])], fresh=True)
        _verify_published_prices(db, prices, [fx["instrument_id"]], target, target, ("FX_SPOT",))
        _promote(catalog, prices)


def run(db, now, *, core_enabled=False):
    """Return scheduler status using an idle owner autocommit connection and aware UTC time."""
    if not isinstance(now, datetime) or now.utcoffset() != UTC.utcoffset(now):
        return _status("WAITING", "invalid_clock")
    target, reason = _candidate(now)
    if reason:
        return _status("WAITING", reason)
    phase = "book_preflight"
    try:
        if not db.autocommit or db.info.transaction_status != TransactionStatus.IDLE:
            return _status("WAITING", "connection_not_idle", target)
        cutoffs = _cutoffs(db)
        if min(cutoffs) >= target:
            return _status("READY", "already_current", target, through=str(min(cutoffs)))
        if max(cutoffs) > target:
            raise NotReady("book_cutoff_ahead")
        _guard_proposals(db, target)
        phase = "capture_unavailable"
        with TemporaryDirectory(prefix="saix-listed-") as directory:
            root = Path(directory)
            catalog, prices, actions, scratch = (root / name for name in ("catalog", "prices", "actions", "capture"))
            for source, stage in ((CATALOG, catalog), (PRICES, prices), (ACTIONS, actions)):
                _copy(source, stage)
            eligible = corporate_actions.eligible_symbols(catalog)
            symbols = set(eligible)
            listings = [item for item in daily_prices.instruments(catalog)
                        if item["symbol"] in symbols and item["provider"] == "FMP"
                        and item["currency"] == "USD"
                        and item["instrument_type"] in daily_prices.LISTED_TYPES]
            instruments = {item["symbol"]: item for item in listings}
            if (len(eligible) != 41 or len(listings) != 41 or instruments.keys() != symbols
                    or len({item["instrument_id"] for item in listings}) != 41):
                raise NotReady("eligible_listing_coverage")
            days = [date.fromisoformat(day) for day in sorted(trading_days(str(min(cutoffs)), str(target)))
                    if day > str(min(cutoffs))]
            _stage_prices(catalog, prices, scratch, instruments, days, now)
            _stage_actions(actions, symbols, max(cutoffs), target, now)
            reference_prices = root / "listed_reference_prices"
            _copy(prices, reference_prices)
            with closing(sqlite3.connect(reference_prices)) as reference, reference:
                reference.execute("DELETE FROM daily_price_data WHERE session=? AND price_basis='FX_SPOT'",
                                  (str(target),))
            phase = "publication_failed"
            _publish(db, cutoffs, target, catalog, prices, actions, instruments, reference_prices, core_enabled=core_enabled)
            try:
                _publish_fx(db, target, root)
                fx = "ready"
            except Exception:
                fx = "unavailable"
    except NotReady as exc:
        return _status("WAITING", exc.reason, target)
    except Exception:
        return _status("WAITING", phase, target)
    return _status("READY", "published", target, through=str(target), symbols=len(symbols), fx=fx)
