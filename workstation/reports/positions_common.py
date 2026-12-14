"""Identifiers and filters used by the positions and trades screens."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from psycopg.rows import dict_row


def rows(db, statement, args=()):
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(statement,args)
        return cur.fetchall()


def table_exists(db, name):
    return db.execute("SELECT to_regclass(%s) IS NOT NULL",(name,)).fetchone()[0]


def report_date(value=None):
    return date.fromisoformat(str(value)) if value else datetime.now(ZoneInfo("America/New_York")).date()


class Directory:
    def __init__(self,db):
        self.books = {(r['account_id'],r['sleeve_id']):r for r in rows(db,"""
            SELECT d.*,a.account_id,a.name AS account,a.currency
            FROM paper_book.strategy_directory d JOIN paper_book.account a USING(portfolio_id)""")}
        self.catalog = {}
        if table_exists(db,"paper_ref.security_master"):
            self.catalog = {r['instrument_id']:r for r in rows(db,"""
                SELECT instrument_id,name,provider_symbol AS symbol,instrument_type,instrument_subtype
                FROM paper_ref.security_master""")}

    def describe(self,row):
        ids = row['account_id'],row['sleeve_id']
        if ids not in self.books:
            raise ValueError(f"Missing strategy mapping for account and sleeve {ids}")
        row.update(self.books[ids])
        if row['instrument_id'] in self.catalog:
            row.update(self.catalog[row['instrument_id']])
        row['subtype'] = row['instrument_subtype']
        row['ticker'] = row['symbol']
        return row


LABELS = ('portfolio','account','strategy','sleeve','sub_strategy','instrument_type','instrument_subtype')
IDS = ('portfolio_id','account_id','sleeve_id','strategy_id','instrument_id')


def filter_rows(data,params):
    def matches(row):
        for key in IDS+LABELS:
            if params.get(key) and str(row.get(key,'')).casefold()!=str(params[key]).casefold():
                return False
        needle = str(params.get('ticker') or params.get('symbol') or '').casefold()
        return not needle or needle in row['symbol'].casefold()
    return [r for r in data if matches(r)]


def filter_options(data):
    return {key: sorted({r[key] for r in data if r.get(key) is not None}) for key in LABELS}


def listed_type(subtype):
    return {"COMMON_STOCK":"EQUITY","EQUITY_ETF":"EQUITY","BOND_ETF":"FIXED_INCOME",
            "GOLD_TRUST":"COMMODITY"}.get(subtype,"UNCLASSIFIED")
