"""Publish and aggregate the two SAIX six-factor research models against PMS weights."""
import csv
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime
from math import isfinite, sqrt
from pathlib import Path

from psycopg.rows import dict_row

from ..storage.migrations import apply_sql

BUNDLE = Path(__file__).resolve().parents[1] / "research" / "SAIX_Benchmark_StandardFrenchFactor"
FACTORS = ("mkt_rf", "smb", "hml", "rmw", "cma", "mom")
LABELS = ("Market", "Size", "Value", "Profitability", "Investment", "Momentum")
REPLAY_DAY = "2026-11-02"
CUTOFF = datetime.fromisoformat("2026-11-02T21:00:00+00:00")
SERIES = {
    "official": ("Kenneth French Reference · 504 Sessions", "saix/export/security_exposures.csv"),
    "replay": ("November 2 Decision Audit", "saix/export/november_02_replay.csv"),
    "proxy": ("Independent US Equity Factors · 252 Sessions", "saix/proxy_export/security_exposures.csv"),
}
COV_FILES = ("saix/export/factor_covariance.csv", "saix/proxy_export/factor_covariance.csv")


def records(path):
    with path.open(newline="") as source:
        return list(csv.DictReader(source))


def numbers(row, keys):
    values = [float(row[k]) if row[k] else None for k in keys]
    if any(x is not None and not isfinite(x) for x in values):
        raise ValueError("Nonfinite factor observation")
    if (row["status"] == "ok") != all(x is not None for x in values):
        raise ValueError("Factor values disagree with coverage status")
    return values


def publish(db, bundle=BUNDLE):
    """Check the derived inputs and their identity, then publish atomically. Raw returns are never read."""
    with db.transaction():
        apply_sql(db, Path(__file__).with_suffix(".sql"))
        # The rest of the workstation can operate with no research handoff installed.
        if not bundle.is_dir():
            return
        required = ["instrument_crosswalk.csv", *[filename for _, filename in SERIES.values()], *COV_FILES]
        manifest = {name: digest for digest, name in
                    (line.split(maxsplit=1) for line in (bundle / "SHA256SUMS.txt").read_text().splitlines())}
        checksums = []
        for name in required:
            checksum = hashlib.sha256((bundle / name).read_bytes()).hexdigest()
            if manifest.get(name) != checksum:
                raise ValueError(f"Unexpected checksum for SAIX derived input {name}")
            checksums.append(checksum)
        digest = hashlib.sha256("".join(checksums).encode()).hexdigest()
        mapped = {}
        master = dict(db.execute("SELECT instrument_id,provider_symbol FROM paper_ref.instrument"))
        for row in records(bundle / required[0]):
            iid = int(row["instrument_id"])
            if master.get(iid) != row["provider_ticker"] or row["security_key"] != "US:" + master[iid]:
                raise ValueError(f"Unresolved factor instrument {iid}")
            if row["security_key"] in mapped:
                raise ValueError("Duplicate SAIX research security")
            mapped[row["security_key"]] = iid
        if db.execute("SELECT checksum FROM paper_ref.factor_import WHERE bundle='saix'").fetchone() == (digest,):
            return
        with db.cursor() as cur:
            for series, (_, filename) in SERIES.items():
                rows = []
                for r in records(bundle / filename):
                    if series == "replay" and datetime.fromisoformat(r["decision_cutoff_utc"]) != CUTOFF:
                        raise ValueError("Unexpected SAIX replay clock")
                    if series == "replay" and r["status"] == "ok":
                        observed = datetime.fromisoformat(r["estimate_or_inputs_verified_by_utc"])
                        if observed > CUTOFF or r["availability_status"] != "verified_by_study_cutoff":
                            raise ValueError("Unverified inputs in decision-time factors")
                    rows.append((series, REPLAY_DAY if series == "replay" else r["measurement_date"],
                                 mapped[r["security_key"]], r["security_key"], r["model_version"],
                                 r["input_vintage"] or None, r["measurement_date"] or None,
                                 r["last_observation_date"] or None, r["availability_status"], r["status"],
                                 r["inputs_verified_by_utc"] or None, r.get("estimate_or_inputs_verified_by_utc") or None,
                                 r["build_timestamp_utc"] or None, r.get("sessions_old") or None, r["n_obs"] or None,
                                 *numbers(r, ["beta_" + k for k in FACTORS])))
                cur.execute("DELETE FROM paper_ref.factor_estimate WHERE series=%s", (series,))
                cur.executemany("INSERT INTO paper_ref.factor_estimate VALUES (" + ",".join(["%s"] * 21) + ")", rows)
            for filename in COV_FILES:
                rows = records(bundle / filename)
                versions = {r["model_version"] for r in rows}
                if len(versions) != 1:
                    raise ValueError("Expected one covariance model per export")
                cur.execute("DELETE FROM paper_ref.factor_covariance WHERE model_version=%s", (versions.pop(),))
                cur.executemany("INSERT INTO paper_ref.factor_covariance VALUES (" + ",".join(["%s"] * 13) + ")",
                                [(r["model_version"], r["input_vintage"], r["measurement_date"], r["factor_row"],
                                  r["availability_status"], r["status"], r["inputs_verified_by_utc"] or None, *numbers(r, FACTORS))
                                 for r in rows])
            cur.execute("""INSERT INTO paper_ref.factor_import VALUES ('saix',%s)
                ON CONFLICT(bundle) DO UPDATE SET checksum=excluded.checksum""", (digest,))


def _coverage(weights, covered):
    gross = sum(abs(w) for w in weights.values())
    return sum(abs(weights.get(i, 0)) for i in covered) / gross if gross else None


def _factor_vol(beta, matrix):
    variance = sum(beta[i] * beta[j] * matrix[a][b]
                   for i, a in enumerate(FACTORS) for j, b in enumerate(FACTORS))
    if variance < -1e-12:
        raise ValueError("Invalid factor covariance")
    return sqrt(252 * max(variance, 0))


def _comparison(day, series, rows, members, positions, matrices):
    weights = {i: weight for i, (_, weight) in members.items()}
    covered = {}
    detail = []
    covariance_keys = set()
    for iid, (ticker, weight) in sorted(members.items(), key=lambda it: it[1][0]):
        r = rows.get(iid)
        instrument = dict(ticker=ticker, instrument_id=iid, benchmark_weight=weight,
                          fund_weight=None if positions is None else positions.get(iid, 0),
                          status=r["status"] if r else "no_estimate",
                          last_observation_date=str(r["last_observation_date"]) if r and r["last_observation_date"] else None,
                          availability_status=r["availability_status"] if r else None)
        instrument["betas"] = None
        if r and r["status"] == "ok":
            betas = [r["beta_" + k] for k in FACTORS]
            covered[iid] = betas
            instrument["betas"] = betas
            covariance_keys.add((r["model_version"], r["input_vintage"], r["measurement_date"]))
        detail.append(instrument)
    if len(covariance_keys) > 1:
        raise ValueError("The selected SAIX estimates mix model vintages")
    if positions is not None and positions.keys() - weights.keys():
        raise ValueError("SAIX holdings contain instruments outside its factor universe")
    result = dict(date=str(day), series=series, constituents=detail, covered=len(covered),
                  bench_coverage=_coverage(weights, covered),
                  fund_coverage=None if positions is None else _coverage(positions, covered),
                  fund_present=positions is not None, measurement=None, vintage=None,
                  model=next(iter(rows.values()))["model_version"] if rows else None,
                  age_days=None, age_sessions=None, exposures=None, annualized_systematic_vol=None)
    if not covered:
        return result
    key = covariance_keys.pop()
    result.update(model=key[0], vintage=key[1], measurement=str(key[2]), age_days=(day - key[2]).days,
                  age_sessions=next((r["sessions_old"] for r in rows.values() if r["sessions_old"] is not None), None))
    benchmark = [sum(weights[i] * b[j] for i, b in covered.items()) for j in range(6)]
    fund = ([sum(positions.get(i, 0) * b[j] for i, b in covered.items()) for j in range(6)]
            if positions is not None else None)
    active = [f - b for f, b in zip(fund, benchmark)] if fund is not None else None
    result["exposures"] = dict(benchmark=benchmark, fund=fund, active=active)
    matrix = matrices.get(key, {})
    if set(matrix) != set(FACTORS):
        raise ValueError(f"Incomplete covariance for {key}")
    result["annualized_systematic_vol"] = {name: _factor_vol(vector, matrix) if vector is not None else None
                                          for name, vector in result["exposures"].items()}
    return result


def _latest_complete_proxy(day, members, history, matrices):
    """Choose one dated estimate and covariance for today's basket; never mix vintages."""
    for observed in sorted((d for d in history if d <= day), reverse=True):
        rows = history[observed]
        if not members.keys() <= rows.keys():
            continue
        if any(rows[i]["status"] != "ok" or rows[i]["measurement_date"] != observed for i in members):
            continue
        keys = {(rows[i]["model_version"], rows[i]["input_vintage"], observed) for i in members}
        if len(keys) == 1 and matrices.get(next(iter(keys)), {}).keys() == set(FACTORS):
            return rows
    return {}


def _market_reference():
    """Load the separate, reconstructed return benchmarks for the independent model."""
    path = BUNDLE.parent / "sp100_comparison" / "estimates.json"
    if not path.exists():
        return None
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != "c2a1b4ddd2f1adc28abd57117176de219db7162c27860d7f3c0b3b85dfe440a1":
        raise ValueError("Unexpected S&P 100 comparison input checksum")
    source = json.loads(payload)
    if source["factors"] != list(FACTORS):
        raise ValueError("S&P 100 comparison factor order differs from SAIX")
    return source


def report(db):
    """Read dated benchmark and fund weights from PostgreSQL. Results also drive the offline date selector."""
    exposures = defaultdict(dict)
    matrices = defaultdict(dict)
    basket = defaultdict(dict)
    fund = {}
    navs = {}
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM paper_ref.factor_estimate ORDER BY session,series,instrument_id")
        for row in cur:
            exposures[row["series"], row["session"]][row["instrument_id"]] = row
        cur.execute("SELECT * FROM paper_ref.factor_covariance WHERE status='ok'")
        for row in cur:
            key = row["model_version"], row["input_vintage"], row["measurement_date"]
            matrices[key][row["factor_row"]] = row
    for day, iid, ticker, weight in db.execute("""SELECT session,instrument_id,symbol,weight
            FROM paper_book.saix_basket_prices WHERE priced_members=10 ORDER BY session,instrument_id"""):
        basket[day][iid] = (ticker, float(weight))
    if db.execute("SELECT to_regclass('paper_book.saix_eod')").fetchone()[0]:
        for day, snap in db.execute("""SELECT e.session,e.snapshot FROM paper_book.saix_eod e
                JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name='SAIX ETF Portfolio'"""):
            nav = float(snap["nav"])
            if nav > 0:
                navs[day] = nav
                fund[day] = {p["instrument_id"]: float(p["value"]) / nav for p in snap["positions"]}
    series = {s: {} for s in SERIES}
    for (s, day), rows in exposures.items():
        if s != "proxy" and day in basket:
            series[s][str(day)] = _comparison(day, s, rows, basket[day], fund.get(day), matrices)
            series[s][str(day)]["fund_nav"] = navs.get(day)
    proxy = {day: rows for (model, day), rows in exposures.items() if model == "proxy"}
    if proxy:
        reference = _market_reference()
        # Include newly booked closes even after the final research export date.
        days = sorted((set(fund) | set(proxy)) & basket.keys())
        for day in days:
            rows = _latest_complete_proxy(day, basket[day], proxy, matrices)
            result = _comparison(day, "proxy", rows, basket[day], fund.get(day), matrices)
            result["fund_nav"] = navs.get(day)
            if (reference and result["model"] == reference["model"]
                    and result["vintage"] == reference["saix_vintage"]):
                result["market_reference"] = reference["measurements"].get(result["measurement"])
            series["proxy"][str(day)] = result
    return dict(factors=LABELS, series=series, labels={k: v[0] for k, v in SERIES.items()},
                decision_cutoff=CUTOFF.isoformat(), benchmark="SAIX Ten-Stock Reference Index")
