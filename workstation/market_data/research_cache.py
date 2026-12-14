"""Read historical research closes from the original FMP, FRED and J-Quants captures."""
import csv
import hashlib
import io
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class Observation:
    series_id: str
    session: str
    value: float
    source_field: str
    source_file: str
    source_sha256: str


def _read_rows(payload, provider):
    if provider == "J-Quants":
        return json.loads(payload)["data"]
    if provider == "FMP":
        return json.loads(payload)
    if provider in ("FRED", "FRED (Nikkei)"):
        return csv.DictReader(io.StringIO(payload.decode("utf-8-sig")))
    raise ValueError(f"Unsupported research source: {provider}")


def _fields(record, config):
    """Check the identity and find the native session and field in the historical feed."""
    provider, symbol = config["provider"], config["vendor_id"]
    field = config["field"]
    if provider == "J-Quants":
        if record["Code"] != symbol:
            raise ValueError(f"Unexpected J-Quants code in {symbol} cache")
        day = record["Date"]
    elif provider == "FMP":
        # Older adjusted ETF captures identify the symbol only in the cache filename.
        if record.get("symbol", symbol) != symbol:
            raise ValueError(f"Unexpected FMP symbol in {symbol} cache")
        day = record["date"]
        if field not in record and config["fallback_field"]:
            field = config["fallback_field"]
    else:
        day = record["observation_date"]
    return date.fromisoformat(day), field, record[field]


def _series_rows(config, metadata, checksums, through):
    provider, symbol = config["provider"], config["vendor_id"]
    series = config["series_id"]
    supplied_symbol = metadata["vendor_id"]
    if provider == "J-Quants" and supplied_symbol.isdecimal():
        supplied_symbol = supplied_symbol.zfill(4)
    if (provider, symbol) != (metadata["provider"], supplied_symbol):
        raise ValueError(f"Source identity mismatch for {series}")
    seen = set()
    raw_numeric_days = []
    results = []
    for item in metadata["raw_local_paths"].split(" | "):
        path = Path(item)
        if provider == "FMP":
            # Date-only ETF payloads sometimes omit the symbol entirely.
            kind = "adjusted" if metadata["units"] == "USD per share" else "full"
            expected_name = f"shared_fmp_{symbol.lower()}_{kind}.json"
            if path.name != expected_name:
                raise ValueError(f"Unexpected FMP cache filename for {symbol}: {path.name}")
        payload = path.read_bytes()
        checksum = hashlib.sha256(payload).hexdigest()
        if checksums is not None and checksum != checksums.get(str(path)):
            raise ValueError(f"Research manifest hash mismatch for {path.name}")
        source_file = f"{path.parent.name}/{path.name}"
        for record in _read_rows(payload, provider):
            day, field, raw = _fields(record, config)
            if day in seen:
                raise ValueError(f"Duplicate {series} source date: {day}")
            seen.add(day)
            if raw in (None, "", "."):
                continue
            if isinstance(raw, bool) or not math.isfinite(value := float(raw)) or value <= 0:
                raise ValueError(f"Invalid {field} for {series} on {day}")
            raw_numeric_days.append(day)
            if provider == "FMP" and path.name.endswith("_full.json"):
                # Reproduce data_review/exam3/clean.py before exposing FX session closes.
                if day.weekday() >= 5 or (day.month, day.day) in ((12, 25), (1, 1)) or record["volume"] == 0:
                    continue
            if through is None or day <= through:
                results.append(Observation(series, day.isoformat(), value, field, source_file, checksum))
    if not raw_numeric_days:
        raise ValueError(f"No numeric source observations for {series}")
    measured = (min(raw_numeric_days).isoformat(), max(raw_numeric_days).isoformat(), len(raw_numeric_days))
    expected = (metadata["coverage_first"], metadata["coverage_last"], int(metadata["row_count"]))
    if measured != expected:
        raise ValueError(f"Coverage differs from research inventory for {series}: {measured} vs {expected}")
    return sorted(results, key=lambda r: r.session)


def extract_history(inventory, defaults, *, artifacts=None, through=None):
    """Yield distinct observed native-session closes using each configured research default.

    Pass the original artifacts.csv for hash verification. Its raw-cache entries link the
    captured bytes to their private paths. No vendor requests or new receipt timestamps
    are generated. The optional inclusive 'through' date bounds the returned history.
    """
    if isinstance(through, str):
        through = date.fromisoformat(through)
    with Path(inventory).open(newline="", encoding="utf-8-sig") as stream:
        metadata = {}
        for row in csv.DictReader(stream):
            if row["series_id"] in metadata:
                raise ValueError(f"Duplicate series in inventory: {row['series_id']}")
            metadata[row["series_id"]] = row
    checksums = None
    if artifacts is not None:
        with Path(artifacts).open(newline="", encoding="utf-8-sig") as stream:
            checksums = {row["exact_path"]: row["sha256"] for row in csv.DictReader(stream)
                         if row["artifact_type"] == "raw cache / source capture"}
    for config in defaults:
        yield from _series_rows(config, metadata[config["series_id"]], checksums, through)

