"""Read a date-bounded extension from the same native daily feeds as the research."""
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import ssl
import subprocess
import time
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .research_cache import Observation


def api_key(provider):
    if provider == "FMP":
        value = os.getenv("FMP_API_KEY")
        if value:
            return value
        path = Path.home() / ".config/portfolio-pms/fmp_api_key"
        if path.is_file() and (key := path.read_text().strip()):
            return key
        service, account = "fmp-market-data", "fmp-api-key"
    else:
        value = os.getenv("JQUANTS_API_KEY")
        if value:
            return value
        service, account = "jquant-market-data", "jquant-api-key"
    result = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", service,
                             "-a", account, "-w"], capture_output=True, timeout=20)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError(f"{provider} credential unavailable")
    return result.stdout.decode().strip()


def get(url, params, headers):
    ca = Path("/etc/ssl/cert.pem")
    context = ssl.create_default_context(cafile=str(ca) if ca.is_file() else None)
    for attempt in range(3):
        request = Request(url + "?" + urlencode(params), headers=headers)
        try:
            with urlopen(request, context=context, timeout=25) as resp:
                return resp.read()
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"provider returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise RuntimeError("HTTPS request failed") from None
        time.sleep(2 ** attempt)


def live_closes(config, start, end, key=None):
    provider, symbol = config["provider"], config["vendor_id"]
    is_fx = config["instrument_subtype"] == "FX_SPOT"
    if provider == "FMP":
        path = "full" if is_fx else "dividend-adjusted"
        url = "https://financialmodelingprep.com/stable/historical-price-eod/" + path
        params = {"symbol": symbol, "from": start, "to": end, "apikey": key}
        fields = ("close",) if is_fx else ("adjClose", "close")
    elif provider == "J-Quants":
        url = "https://api.jquants.com/v2/indices/bars/daily"
        params = {"code": symbol, "from": start, "to": end}
        fields = ("C",)
    elif provider in ("FRED", "FRED (Nikkei)"):
        url = "https://fred.stlouisfed.org/graph/fredgraph.csv"
        params = {"id": symbol, "cosd": start, "coed": end}
        fields = (symbol,)
    else:
        raise ValueError(f"Unknown source {provider}")
    headers = {"x-api-key": key} if provider == "J-Quants" else {}
    pages = set()
    seen = set()
    rows = []
    while True:
        data = get(url, params, headers)
        digest = hashlib.sha256(data).hexdigest()
        source = f"{url} [{symbol} {start}..{end} page {len(pages)+1}]"
        next_page = None
        if provider == "J-Quants":
            payload = json.loads(data)
            records = payload["data"]
            next_page = payload.get("pagination_key")
        elif provider == "FMP":
            records = json.loads(data)
            if not isinstance(records, list):
                raise ValueError("Unexpected FMP response")
        else:
            records = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
            if symbol not in (records.fieldnames or ()):
                raise ValueError(f"Missing FRED column {symbol}")
        for r in records:
            if provider == "J-Quants":
                if r["Code"] != symbol:
                    raise ValueError("Unexpected J-Quants code")
                day = date.fromisoformat(r["Date"])
            elif provider == "FMP":
                if r["symbol"] != symbol:
                    raise ValueError("Unexpected FMP symbol")
                day = date.fromisoformat(r["date"])
                if is_fx and (day.weekday() >= 5 or (day.month, day.day) in ((1, 1), (12, 25)) or r["volume"] == 0):
                    continue
            else:
                day = date.fromisoformat(r["observation_date"])
            if day.isoformat() < start or day.isoformat() > end or day in seen:
                raise ValueError(f"Unexpected session in {symbol} response: {day}")
            seen.add(day)
            field = next((f for f in fields if f in r), None)
            if field is None:
                raise ValueError(f"Missing close field for {symbol}")
            if r[field] in (None, "", "."):
                continue
            value = float(r[field])
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"Invalid {symbol} close on {day}")
            rows.append(Observation(config["series_id"], day.isoformat(), value, field, source, digest))
        if not next_page:
            return rows
        if next_page in pages or len(pages) >= 100:
            raise ValueError("Invalid J-Quants pagination")
        pages.add(next_page)
        params["pagination_key"] = next_page
