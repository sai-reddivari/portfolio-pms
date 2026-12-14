"""Configure security identities and research price feeds from the USD/JPY input inventory."""
import argparse
import csv
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from ..security_master.setup import prepare_master, register
from .price_history import DATABASE

# Family -> identity source, vendor symbol, display name, subtype, quote currency, default series.
FX_PAIRS = ("USDJPY", "EURUSD", "GBPUSD", "AUDUSD", "USDCAD", "USDCHF")
FUNDS = {
    "SPY": ("SPDR S&P 500 ETF Trust", "EQUITY_ETF"),
    "QQQ": ("Invesco QQQ Trust", "EQUITY_ETF"),
    "SMH": ("VanEck Semiconductor ETF", "EQUITY_ETF"),
    "ARKK": ("ARK Innovation ETF", "EQUITY_ETF"),
    "TLT": ("iShares 20+ Year Treasury Bond ETF", "BOND_ETF"),
    "GLD": ("SPDR Gold Shares", "GOLD_TRUST"),
}
INSTRUMENTS = {}
for symbol in FX_PAIRS:
    family = f"fmp.{symbol.lower()}"
    INSTRUMENTS[family] = ("FMP", symbol, f"{symbol[:3]}/{symbol[3:]}", "FX_SPOT", symbol[3:], family + ".close")
for symbol, (name, subtype) in FUNDS.items():
    family = f"fmp.{symbol.lower()}"
    INSTRUMENTS[family] = ("FMP", symbol, name, subtype, "USD", family + ".close")
for family, symbol, name in (
    ("jpy.topix_pr", "0000", "TOPIX"),
    ("jpy.topix17_banks_pr", "008E", "TOPIX-17 Banks"),
    ("jpy.topix17_electric_precision_pr", "0088", "TOPIX-17 Electric Appliances & Precision Instruments"),
):
    INSTRUMENTS[family] = ("J-Quants", symbol, name, "INDEX", "JPY", family + ".c")
INSTRUMENTS["jpy.nikkei225"] = ("FRED (Nikkei)", "NIKKEI225", "Nikkei 225", "INDEX", "JPY", "jpy.nikkei225")
INSTRUMENTS["fred.vixcls"] = ("FRED", "VIXCLS", "Cboe Volatility Index", "INDEX", None, "fred.vixcls")

# A fixing or reference rate is a distinct observation of an existing pair.
ALTERNATES = {
    "fred.dexjpus": ("FRED", "DEXJPUS", "USDJPY"),
    "fred.dexuseu": ("FRED", "DEXUSEU", "EURUSD"),
    "fred.dexusuk": ("FRED", "DEXUSUK", "GBPUSD"),
    "fred.dexusal": ("FRED", "DEXUSAL", "AUDUSD"),
    "fred.dexcaus": ("FRED", "DEXCAUS", "USDCAD"),
    "fred.dexszus": ("FRED", "DEXSZUS", "USDCHF"),
    "jpy.boj_usdjpy_17_mid": ("Bank of Japan", "FXERD04", "USDJPY"),
}


def resolve_definition(row):
    """Return the instrument family and exact feed ID, or skip a non-instrument input."""
    series = row["series_id"]
    if series in ALTERNATES:
        provider, vendor, pair = ALTERNATES[series]
        family = f"fmp.{pair.lower()}"
    else:
        family = series if series in INSTRUMENTS else series.rpartition(".")[0]
        if family not in INSTRUMENTS:
            if row["pms_destination"] == "price history":
                raise ValueError(f"Unmapped price series: {series}")
            return None
        provider, vendor = INSTRUMENTS[family][:2]

    supplied = row["vendor_id"]
    if provider == "J-Quants" and supplied.isdecimal():
        supplied = supplied.zfill(4)
    if (row["provider"], supplied) != (provider, vendor):
        raise ValueError(f"Unexpected provider or vendor ID for {series}")
    return family, vendor


def default_price_series(db, instrument_id):
    """Resolve the research mark definition by stable security ID."""
    with closing(db.cursor()) as cursor:
        cursor.row_factory = sqlite3.Row
        row = cursor.execute(
            "SELECT * FROM research_price_defaults WHERE instrument_id=?", (instrument_id,)
        ).fetchone()
        return dict(row) if row else None


def configure(inventory, database=DATABASE):
    """Install the reviewed mappings together. Reject ambiguous or conflicting definitions."""
    definitions = []
    defaults = set()
    skipped = 0
    seen = set()
    with Path(inventory).open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            series = row["series_id"]
            if not series or series in seen:
                raise ValueError(f"Missing or duplicate series ID: {series}")
            seen.add(series)
            resolved = resolve_definition(row)
            if resolved is None:
                skipped += 1
                continue
            family, vendor = resolved
            field = re.fullmatch(r"([\w]+)(?: \(fallback: ([\w]+)\))?", row["field"])
            if field is None:
                raise ValueError(f"Unrecognized field specification for {series}")
            is_default = series == INSTRUMENTS[family][-1]
            if is_default:
                defaults.add(family)
            metadata = tuple(row[k] for k in ("units", "fx_quote_or_index_basis", "frequency",
                                              "native_calendar", "availability_rule", "revision_vintage", "use"))
            if not all(metadata):
                raise ValueError(f"Incomplete source metadata for {series}")
            definitions.append((family, series, row["provider"], vendor, *field.groups(), *metadata, int(is_default)))
    if defaults != INSTRUMENTS.keys():
        raise ValueError(f"Missing default price definitions for {sorted(INSTRUMENTS.keys() - defaults)}")
    uri = Path(database).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        prepare_master(db)
        with db:
            schema = Path(__file__).with_name("price_series.sql").read_text()
            db.executescript("BEGIN IMMEDIATE;\n" + schema)
            ids = {}
            for family, (source, symbol, name, subtype, currency, _) in INSTRUMENTS.items():
                base = symbol[:3] if subtype == "FX_SPOT" else None
                ids[family] = register(db, source, symbol, name, subtype, currency, base,
                                       setup_method="RESEARCH_INVENTORY")
            for family, series, *config in definitions:
                values = (series, ids[family], *config)
                prior = db.execute("SELECT * FROM instrument_price_series WHERE series_id=?", (series,)).fetchone()
                if prior is None:
                    db.execute("INSERT INTO instrument_price_series VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", values)
                elif prior != values:
                    raise ValueError(f"Stored definition differs for {series}; review before replacing it.")
    return {"instruments": len(ids), "field_definitions": len(definitions), "other_inputs": skipped}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--database", type=Path, default=DATABASE)
    args = parser.parse_args()
    print(configure(args.inventory, args.database))
