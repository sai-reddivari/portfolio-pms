"""Build the SAIX daily risk feed from pinned snapshots; never write study inputs."""
import argparse
import hashlib
import io
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "reproduction/factor-risk"
sys.path.insert(0, str(STUDY / "src"))

from quiet_index_500 import settings
from quiet_index_500.factor_exposures import _ols, estimate_factor_models, standard_factor_names
from quiet_index_500.foundation import calendar, eligibility, loader

TICKERS = ("SNOW", "ABNB", "DASH", "UBER", "HOOD", "COIN", "WRBY", "PLTR", "GDRX", "AFRM")
VALIDATION_NAMES = ("ABNB", "DASH", "UBER", "HOOD", "COIN", "PLTR")
MARKET_SYMBOLS = (*TICKERS, "SMH")
FACTORS = list(standard_factor_names)
BETAS = [f"beta_{name}" for name in FACTORS]
MODEL = "ff5_mom_504d_400min_smh_mask_v1"
WINDOW = settings.main_window_sessions
MINIMUM = settings.main_window_minimum_observations
FROZEN_DATE = pd.Timestamp("2026-08-31")
FORMATION = "2026-09-30"
DECISION = pd.Timestamp("2026-11-02T16:00:00-05:00")
DECISION_DATE = DECISION.tz_localize(None).normalize()
VARIANCE_UNITS = "daily_decimal_return_squared"
DEFAULT_FROZEN = ROOT.parent / "quiet-index-500-restored/sources/original/data/raw"
DEFAULT_CAPTURE = ROOT / "local/saix-factor-inputs/yahoo-20261210.json"

# Post-frozen sessions in 2026. After Oct 12 the only weekday NYSE full closure
# is Thanksgiving and Christmas. Nov 27 and Dec 24 remain sessions.
NYSE_SOURCE = "https://www.nyse.com/trade/hours-calendars"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text())


def utc(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError(f"Expected a timestamp with time zone: {value}")
    return stamp.tz_convert("UTC")


def parse_french(path, manifest, name):
    if sha256(path) != manifest["sha256"]:
        raise ValueError(f"Factor checksum mismatch: {path}")
    with ZipFile(path) as archive:
        member, = archive.infolist()
        lines = archive.read(member).decode("utf-8-sig").splitlines()
    vintage, = set(re.findall(r"(\d{6}) CRSP database", " ".join(lines[:12])))
    columns = ["mkt_rf", "smb", "hml", "rmw", "cma", "rf"] if name == "ff5" else ["mom"]
    daily = [line for line in lines if re.match(r"^\s*\d{8},", line)]
    table = pd.read_csv(io.StringIO("\n".join(daily)), header=None, index_col=0,
                        na_values=[-99.99, -999])
    if len(table.columns) != len(columns):
        raise ValueError(f"Unexpected {name} daily input columns: {path}")
    table.columns = columns
    table.index = pd.to_datetime(table.index.astype(str), format="%Y%m%d")
    if not table.index.is_unique or not table.index.is_monotonic_increasing:
        raise ValueError(f"Invalid factor dates: {path}")
    table /= 100
    evidence = {
        "source_type": name, "crsp_vintage": vintage, "file": path.name,
        "sha256": manifest["sha256"], "source_url": manifest["source_url"],
        "first_return_date": table.index.min(), "last_return_date": table.index.max(),
        "zip_member_timestamp_unzoned": datetime(*member.date_time).isoformat(),
        "source_http_last_modified": manifest.get("http_last_modified"),
        "retrieved_at_utc": utc(manifest["pulled_at_utc"]),
        "verified_available_by_utc": utc(manifest["pulled_at_utc"]),
        "retrieval_evidence": manifest.get("retrieval_evidence", "Frozen study source manifest"),
    }
    return table, evidence


def load_factor_pair(directory, manifests):
    ff5_manifest, mom_manifest = manifests["ff5"], manifests["momentum"]
    ff5, ff5_evidence = parse_french(directory / Path(ff5_manifest["file"]).name, ff5_manifest, "ff5")
    mom, mom_evidence = parse_french(directory / Path(mom_manifest["file"]).name, mom_manifest, "momentum")
    if ff5_evidence["crsp_vintage"] != mom_evidence["crsp_vintage"]:
        raise ValueError("FF5 and momentum must come from the same French CRSP vintage")
    return ff5.join(mom)[[*FACTORS, "rf"]], [ff5_evidence, mom_evidence]


def sort_indexed(frame):
    if not frame.index.is_unique:
        raise ValueError("Expected one row per exchange date")
    return frame.sort_index()


def load_yahoo_capture(path, sessions):
    capture = read_json(path)
    returns, evidence = {}, {}
    for symbol, saved in capture.items():
        if symbol not in MARKET_SYMBOLS:
            raise ValueError(f"Unexpected Yahoo capture symbol: {symbol}")
        data = saved["data"]
        if (data["symbol"], data["currency"], data["exchangeTimezone"]) != (
                symbol, "USD", "America/New_York"):
            raise ValueError(f"Wrong Yahoo listing for {symbol}")
        exchange_dates = pd.to_datetime(data["timestamp"], unit="s", utc=True).tz_convert(
            data["exchangeTimezone"]).tz_localize(None).normalize()
        frame = sort_indexed(pd.DataFrame({
            "adjusted_close": data["adjclose"], "volume": data["volume"]
        }, index=exchange_dates))
        frame["adjusted_close"] = frame["adjusted_close"].where(
            np.isfinite(frame["adjusted_close"]) & (frame["adjusted_close"] > 0)
            & (frame["volume"] != 0))
        returns[symbol] = loader.daily_simple_returns_from_prices(
            frame["adjusted_close"].reindex(sessions))
        captured_at = utc(saved["captured_at_utc"])
        evidence[symbol] = {
            "provider_ticker": symbol, "source_type": "yahoo_chart_adjusted_close_and_volume",
            "file": path.name, "source_url": saved["url"], "retrieved_at_utc": captured_at,
            "verified_available_by_utc": captured_at,
            "retrieval_evidence": "Timestamped Yahoo Finance chart response retained with adjusted close and volume.",
            "captured_through": frame.index.max(),
            "first_price_date": frame["adjusted_close"].first_valid_index(),
            "last_price_date": frame["adjusted_close"].last_valid_index(),
            "first_return_date": returns[symbol].first_valid_index(),
            "last_return_date": returns[symbol].last_valid_index(),
        }
    return pd.DataFrame(returns, index=sessions).reindex(columns=MARKET_SYMBOLS), evidence


def load_frozen_prices(raw_dir):
    # Use the original loader and its own checksum-verified cleaning and corrections.
    loader.raw_data_folder = raw_dir.resolve()
    prices = loader.load_price_panels(through=settings.price_vintage_last_session)
    returns = loader.daily_simple_returns_from_prices(prices.adjusted_close, prices.quarantined_returns)
    returns = returns[list(VALIDATION_NAMES)].join(
        loader.load_smh_returns(through=settings.price_vintage_last_session).rename("SMH"))
    return prices, returns


def sample(data, factors, window):
    frame = factors.reindex(window).copy()
    stock = loader.excess_returns(data.drop(columns="SMH").reindex(window), frame["rf"])
    frame["smh_excess"] = loader.excess_returns(data["SMH"].reindex(window), frame["rf"])
    common = frame.replace([np.inf, -np.inf], np.nan).dropna()
    return stock.replace([np.inf, -np.inf], np.nan), common


def joint_sample(stock, common):
    return common[FACTORS].join(stock.rename("stock_excess")).dropna()


def fit_security(joint):
    design = np.column_stack([np.ones(len(joint)), joint[FACTORS].to_numpy()])
    return _ols(joint["stock_excess"].to_numpy(), design)


def frozen_validation(prices, data, factors, window):
    path = STUDY / "results/factor_exposures/exposures_504.csv"
    if sha256(path) != read_json(path.with_suffix(".manifest.json"))["sha256"]:
        raise ValueError("Saved study coefficient table failed checksum verification")
    saved = pd.read_csv(path, dtype={"ticker": str}).query(
        "formation_date == @FORMATION and measurement_cutoff == '2026-08-31'"
    ).set_index("ticker")
    stock, common = sample(data, factors, window)
    study_common = factors[FACTORS].join(loader.load_smh_excess_returns().rename("smh_excess"))
    eligible = eligibility.panel_window_eligibility(
        stock, window, MINIMUM, study_common,
        prices.before_same_security_start, prices.quarantined_returns)
    validation = []
    for ticker in VALIDATION_NAMES:
        original = estimate_factor_models(stock[ticker], study_common.reindex(window), MINIMUM)
        joint = joint_sample(stock[ticker], common)
        fit = fit_security(joint)
        saved_stock = saved.loc[ticker]
        expected = saved_stock[[f"m3_{factor}" for factor in FACTORS]].to_numpy(dtype=float)
        actual = fit["coefficient"][1:]
        if (not eligible.at[ticker, "eligible"] or len(joint) != saved_stock.observations
                or not joint.index.equals(original["observation_dates"])
                or not np.allclose(actual, original["models"]["ff5_mom"]["coefficient"][1:], atol=1e-13, rtol=0)
                or not np.allclose(actual, expected, atol=1e-10, rtol=0)):
            raise ValueError(f"Frozen coefficients or common-date mask differ for {ticker}")
        for factor, saved_beta, computed in zip(FACTORS, expected, actual):
            validation.append({"provider_ticker": ticker, "formation_date": FORMATION,
                               "measurement_date": FROZEN_DATE, "factor": factor, "n_obs": len(joint),
                               "saved_beta": saved_beta, "computed_beta": computed,
                               "absolute_error": abs(saved_beta - computed)})
    return validation


def availability_label(date, available):
    if available is None:
        return "missing"
    return "reconstructed" if available.tz_convert("America/New_York").date() > date.date() else "vintage_verified"


def estimate_date(date, sessions, stock_returns, factor_returns, vintage, factor_vintage,
                  factor_available, price_available, price_through, built, *,
                  window_sessions=WINDOW, minimum=MINIMUM, model=MODEL):
    window = calendar.estimation_window(sessions, date, window_sessions)
    security, common = sample(stock_returns, factor_returns, window)
    covariance_key = {"measurement_date": date, "model_version": model, "input_vintage": vintage}
    context = {**covariance_key, "factor_vintage": factor_vintage, "window_start": window[0],
               "window_end": date, "window_sessions": len(window), "build_timestamp_utc": built}
    if len(window) < window_sessions:
        covariance_status = "insufficient_session_history"
    elif date not in factor_returns.dropna().index:
        covariance_status = "missing_factor_date"
    elif date not in common.index:
        covariance_status = "missing_smh_return_on_measurement_date"
    elif len(common) < minimum:
        covariance_status = "insufficient_common_observations"
    else:
        covariance_status = "ok"
    covariance_time = (max(factor_available, price_available["SMH"])
                       if covariance_status == "ok" else None)
    matrix = common[FACTORS].cov() if covariance_status == "ok" else None
    covariance = [
        {**context, "factor_row": factor, "row_position": position, "n_obs": len(common),
         "last_observation_date": common.index.max(), "covariance_units": VARIANCE_UNITS,
         "status": covariance_status, "inputs_verified_by_utc": covariance_time,
         "availability_status": availability_label(date, covariance_time),
         **{col: matrix.loc[factor, col] if matrix is not None else np.nan for col in FACTORS}}
        for position, factor in enumerate(FACTORS, 1)
    ]
    exposures = []
    for ticker in TICKERS:
        joint = joint_sample(security[ticker], common)
        fit = None
        if covariance_status != "ok":
            status = covariance_status
        elif ticker not in price_available or price_through[ticker] < date:
            status = "missing_stock_return_history"
        elif len(joint) < minimum:
            status = "insufficient_observations"
        else:
            try:
                fit = fit_security(joint)
                status = "ok"
            except (ValueError, np.linalg.LinAlgError):
                status = "rank_deficient_regression"
        available = max(covariance_time, price_available[ticker]) if fit is not None else None
        values = fit["coefficient"][1:] if fit is not None else [np.nan] * len(FACTORS)
        exposures.append({
            "security_key": f"US:{ticker}", "provider_ticker": ticker, **context,
            "n_obs": len(joint), "last_observation_date": joint.index.max(),
            "stock_return_on_measurement_date": pd.notna(stock_returns.at[date, ticker]),
            "status": status, "availability_status": availability_label(date, available),
            "inputs_verified_by_utc": available,
            **dict(zip(BETAS, values)), "alpha": fit["coefficient"][0] if fit else np.nan,
            "residual_variance": fit["residual_variance"] if fit else np.nan,
            "residual_variance_units": VARIANCE_UNITS, "r_squared": fit["r_squared"] if fit else np.nan,
        })
    return exposures, covariance


def nyse_sessions(frozen, end, calendar_path):
    if calendar_path:
        external = pd.DatetimeIndex(pd.to_datetime(pd.read_csv(calendar_path)["session"]))
        if (external.empty or not external.is_unique or not external.is_monotonic_increasing
                or external.max() < max(end, DECISION_DATE)
                or external.min() > frozen.max() + pd.Timedelta(days=1)):
            raise ValueError("The session calendar must be unique, sorted and extend through --end")
        overlap = external[(external >= frozen.min()) & (external <= frozen.max())]
        if not overlap.equals(frozen[(frozen >= overlap.min()) & (frozen <= overlap.max())]):
            raise ValueError("Session calendar disagrees with frozen study sessions")
        return frozen.union(external[external > frozen.max()])
    if end.year > 2026:
        raise ValueError("Pass an official US equity session calendar with --sessions beyond 2026")
    tail = pd.bdate_range(frozen.max() + pd.Timedelta(days=1), max(end, DECISION_DATE))
    return frozen.append(tail.difference(pd.to_datetime(["2026-11-26", "2026-12-25"])))


def replay_at_decision(frozen_rows, daily_rows, sessions, published_at):
    candidates = pd.DataFrame(frozen_rows + daily_rows)
    candidates = candidates.loc[candidates.status == "ok"].copy()
    candidates["estimate_or_inputs_verified_by_utc"] = candidates["inputs_verified_by_utc"]
    is_saved = candidates["input_vintage"] == frozen_rows[0]["input_vintage"]
    candidates.loc[is_saved, "estimate_or_inputs_verified_by_utc"] = published_at
    available = candidates["estimate_or_inputs_verified_by_utc"]
    eligible = candidates.loc[(candidates.measurement_date <= DECISION_DATE) & (available <= DECISION)]
    subsequent = candidates.loc[available > DECISION]
    for ticker in TICKERS:
        rows = eligible.loc[eligible.provider_ticker == ticker].sort_values(
            ["measurement_date", "estimate_or_inputs_verified_by_utc"])
        row = rows.iloc[-1].to_dict() if len(rows) else {
            "provider_ticker": ticker, "security_key": f"US:{ticker}",
            "status": "no_pre_cutoff_vintage_verified", "model_version": MODEL,
            "availability_status": "unverified_for_decision",
        }
        observed = row.get("last_observation_date")
        row["decision_cutoff_utc"] = DECISION.tz_convert("UTC")
        row["calendar_days_old"] = (DECISION_DATE - observed).days if pd.notna(observed) else None
        row["sessions_old"] = int(((sessions > observed) & (sessions <= DECISION_DATE)).sum()) if pd.notna(observed) else None
        row["saved_study_build_timestamp_utc"] = published_at if row.get("availability_status") == "verified_by_study_cutoff" else None
        newer = subsequent.loc[subsequent.provider_ticker == ticker]
        if pd.notna(observed):
            newer = newer.loc[newer["measurement_date"] > row["measurement_date"]]
        if not newer.empty:
            next_update = newer.sort_values(
                ["estimate_or_inputs_verified_by_utc", "measurement_date"], ascending=[True, False]).iloc[0]
            row["next_verified_measurement_date"] = next_update["measurement_date"]
            row["next_verified_inputs_by_utc"] = next_update["inputs_verified_by_utc"]
            row["next_verified_input_vintage"] = next_update["input_vintage"]
        yield row


def frozen_price_sources(stock_manifest, smh_manifest):
    return [
        {"source_type": "frozen_yahoo_stock_panel", "file": Path(entry["file"]).name,
         "sha256": entry["sha256"], "source_url": "https://finance.yahoo.com/",
         "captured_through": stock_manifest["last_session"],
         "last_return_date": stock_manifest["last_session"] if entry["field"] == "Adj Close" else None,
         "retrieved_at_utc": utc(stock_manifest["pulled_at_utc"]),
         "verified_available_by_utc": utc(stock_manifest["pulled_at_utc"]),
         "retrieval_evidence": "Frozen study prices manifest"}
        for entry in stock_manifest["files"]
    ] + [
        {"source_type": "frozen_yahoo_smh", "provider_ticker": "SMH",
         "file": Path(smh_manifest["file"]).name, "sha256": smh_manifest["sha256"],
         "source_url": "https://finance.yahoo.com/quote/SMH/history/",
         "captured_through": smh_manifest["last_session"], "last_return_date": smh_manifest["last_session"],
         "retrieved_at_utc": utc(smh_manifest["pulled_at_utc"]),
         "verified_available_by_utc": utc(smh_manifest["pulled_at_utc"]),
         "retrieval_evidence": "Frozen study SMH prices manifest"}
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen-raw", type=Path, default=DEFAULT_FROZEN)
    parser.add_argument("--factors", type=Path, default=ROOT / "saix/factors/202610.json",
                        help="JSON manifest for the selected pair of official French daily archives")
    parser.add_argument("--prices", type=Path, default=DEFAULT_CAPTURE,
                        help="Timestamped Yahoo chart capture for the ten names and SMH")
    parser.add_argument("--sessions", type=Path, help="Optional exchange session CSV with a session column")
    parser.add_argument("--start", default=FORMATION)
    parser.add_argument("--end", default="2026-12-02")
    parser.add_argument("--output", type=Path, default=ROOT / "saix/export")
    args = parser.parse_args()
    output = args.output.resolve()
    if (output in (ROOT, ROOT / "saix") or output in ROOT.parents
            or (output.is_relative_to(ROOT) and not output.is_relative_to(ROOT / "saix"))
            or output.is_relative_to(ROOT / "saix/factors")):
        parser.error("Choose a dedicated directory under saix/ or outside the project")
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    if start > end or start < FROZEN_DATE:
        parser.error("Require 2026-08-31 <= start <= end")

    prices, frozen_returns = load_frozen_prices(args.frozen_raw)
    frozen_factors = loader.load_factors()[[*FACTORS, "rf"]]
    frozen_raw = STUDY / "data/raw"
    frozen_manifests = {
        "ff5": read_json(frozen_raw / "ff5_factors_daily_crsp_202608.manifest.json"),
        "momentum": read_json(frozen_raw / "momentum_factor_daily_crsp_202608.manifest.json"),
    }
    parsed_frozen, frozen_factor_evidence = load_factor_pair(frozen_raw, frozen_manifests)
    pd.testing.assert_frame_equal(frozen_factors, parsed_frozen.reindex(frozen_factors.index),
                                  check_exact=False, atol=1e-15, check_dtype=False)
    validation = frozen_validation(prices, frozen_returns, frozen_factors,
                                   calendar.estimation_window(frozen_returns.index, FROZEN_DATE, WINDOW))
    sessions = nyse_sessions(frozen_returns.index, end, args.sessions)
    measurement_days = sessions[(sessions >= start) & (sessions <= end)]
    if not len(measurement_days):
        parser.error("Date range contains no measurement sessions")

    current_factors, factor_evidence = load_factor_pair(args.factors.parent, read_json(args.factors))
    factor_vintage = factor_evidence[0]["crsp_vintage"]
    factor_available = max(row["verified_available_by_utc"] for row in factor_evidence)
    current_returns, price_evidence = load_yahoo_capture(args.prices, sessions)
    price_available = {t: evidence["retrieved_at_utc"] for t, evidence in price_evidence.items()}
    price_through = {t: evidence["captured_through"] for t, evidence in price_evidence.items()}
    frozen_stock_meta = read_json(frozen_raw / "prices_through_2026-10-12.manifest.json")
    frozen_smh_meta = read_json(frozen_raw / "prices_smh_through_2026-10-12.manifest.json")
    frozen_price_available = {t: utc(frozen_stock_meta["pulled_at_utc"]) for t in VALIDATION_NAMES}
    frozen_price_available["SMH"] = utc(frozen_smh_meta["pulled_at_utc"])
    frozen_price_through = {t: pd.Timestamp(frozen_stock_meta["last_session"]) for t in VALIDATION_NAMES}
    frozen_price_through["SMH"] = pd.Timestamp(frozen_smh_meta["last_session"])
    frozen_published = utc(read_json(STUDY / "results/factor_exposures/exposures_504.manifest.json")["built_at_utc"])
    frozen_factor_available = max(row["verified_available_by_utc"] for row in frozen_factor_evidence)
    built = datetime.now(UTC).isoformat()
    frozen_vintage = "french-202608_yahoo-study-20261012"
    capture_hash = sha256(args.prices)
    factor_hashes = "-".join(row["sha256"][:12] for row in factor_evidence)
    vintage = f"french-{factor_vintage}-{factor_hashes}_yahoo-{capture_hash[:12]}"
    for row in price_evidence.values():
        row["sha256"] = capture_hash
    frozen_rows, covariance_rows = estimate_date(
        FROZEN_DATE, sessions, frozen_returns.reindex(columns=MARKET_SYMBOLS),
        frozen_factors, frozen_vintage, "202608", frozen_factor_available, frozen_price_available,
        frozen_price_through, built)
    for row in frozen_rows:
        if row["status"] == "ok":
            row["availability_status"] = "verified_by_study_cutoff"
    daily_rows = []
    for date in measurement_days:
        exposures, covariance = estimate_date(
            date, sessions, current_returns, current_factors, vintage, factor_vintage,
            factor_available, price_available, price_through, built)
        daily_rows.extend(exposures)
        covariance_rows.extend(covariance)

    daily = pd.DataFrame(daily_rows)
    coverage = daily.groupby("provider_ticker").agg(
        requested_sessions=("measurement_date", "size"), usable_sessions=("status", lambda s: int((s == "ok").sum())))
    successful = daily.loc[daily.status == "ok"].groupby("provider_ticker")
    failed = daily.loc[daily.status != "ok"]
    coverage = coverage.join(successful["measurement_date"].agg(first_estimate="min", last_estimate="max"))
    coverage = coverage.join(successful["n_obs"].agg(min_valid_obs="min", max_valid_obs="max"))
    coverage = coverage.join(pd.DataFrame.from_dict(price_evidence, orient="index").reindex(
        columns=["first_price_date", "last_price_date", "last_return_date"]).add_prefix("capture_"))
    required_returns = current_returns.loc[
        calendar.estimation_window(sessions, measurement_days[0], WINDOW)[0]:measurement_days[-1]]
    gap_matrix = required_returns.isna()
    coverage["missing_stock_return_sessions"] = gap_matrix.sum().reindex(TICKERS)
    price_gaps = gap_matrix.stack().rename("missing").rename_axis(
        ["session", "provider_ticker"]).reset_index().query("missing").drop(columns="missing")
    summary = failed.groupby("provider_ticker")["status"].value_counts().unstack(fill_value=0)
    coverage = coverage.join(summary).reindex(TICKERS).rename_axis("provider_ticker")
    replay = pd.DataFrame(replay_at_decision(frozen_rows, daily_rows, sessions, frozen_published))
    sources = pd.DataFrame(frozen_factor_evidence + factor_evidence
                           + frozen_price_sources(frozen_stock_meta, frozen_smh_meta)
                           + list(price_evidence.values()))
    checks = pd.DataFrame(validation)
    covariances = pd.DataFrame(covariance_rows)
    assert not daily.duplicated(["security_key", "measurement_date", "model_version"]).any()
    assert not covariances.duplicated(["measurement_date", "model_version", "input_vintage", "factor_row"]).any()
    assert daily.loc[daily.status == "ok", BETAS].notna().all().all()

    output.mkdir(parents=True, exist_ok=True)
    tables = {"security_exposures": daily, "factor_covariance": covariances,
              "coverage_summary": coverage.reset_index(),
              "coverage_failures": failed[["provider_ticker", "measurement_date", "status", "n_obs",
                                           "last_observation_date"]],
              "price_return_gaps": price_gaps,
              "frozen_validation": checks, "november_02_replay": replay, "source_files": sources}
    with TemporaryDirectory(prefix=".saix-", dir=output) as staging:
        for name, table in tables.items():
            table.to_csv(Path(staging) / f"{name}.csv", index=False, float_format="%.16g")
        for path in Path(staging).iterdir():
            path.replace(output / path.name)
    print(f"Validated {len(checks)} coefficients (max abs error {checks.absolute_error.max():.3g}).")
    print(f"Fitted {(daily.status == 'ok').sum()} of {len(daily)} requested security-sessions.")


if __name__ == "__main__":
    main()
