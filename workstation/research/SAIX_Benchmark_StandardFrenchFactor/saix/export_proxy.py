"""Build and compare SAIX 252-session exposures using the pinned GitHub proxy."""
import argparse
import io
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

import export_exposures as base

ROOT = base.ROOT
WINDOW = base.settings.sensitivity_window_sessions
MINIMUM = base.settings.sensitivity_window_minimum_observations
PROXY_MODEL = "xang1234_ff5_mom_252d_200min_smh_mask_v1"
FRENCH_MODEL = "french_ff5_mom_252d_200min_smh_mask_v1"
PROXY_COLUMNS = ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "UMD", "RF"]


def load_proxy(manifest_path):
    manifest = base.read_json(manifest_path)
    path = manifest_path.parent / manifest["file"]
    if base.sha256(path) != manifest["sha256"]:
        raise ValueError(f"Proxy checksum mismatch: {path}")
    contents = path.read_text()
    _, marker, csv_text = contents.partition("\n,")
    if not marker or "value weights) in percent" not in contents.splitlines()[0]:
        raise ValueError("Expected the GitHub U.S. value-weighted daily percent series")
    daily_block = csv_text.split("\n\n", 1)[0]
    factors = pd.read_csv(io.StringIO("," + daily_block), index_col=0)[PROXY_COLUMNS]
    factors.index = pd.to_datetime(factors.index.astype(str), format="%Y%m%d")
    factors.columns = [*base.FACTORS, "rf"]
    factors = base.sort_indexed(factors).div(100)
    if factors.empty or not np.isfinite(factors.to_numpy()).all():
        raise ValueError("Expected finite factor and risk-free values in the pinned GitHub file")
    return factors, manifest


def factor_validation(proxy, french):
    overlap = proxy.index.intersection(french.dropna().index)
    samples = {
        "publisher_comparison_dates": overlap[overlap <= pd.Timestamp("2026-09-30")],
        "all_shared_dates": overlap,
    }
    rows = []
    for name, dates in samples.items():
        for factor in base.FACTORS:
            x, y = proxy.loc[dates, factor], french.loc[dates, factor]
            rows.append({
                "sample": name, "factor": factor, "from_date": dates.min(), "through_date": dates.max(),
                "n_obs": len(dates), "daily_correlation": x.corr(y),
                "annualized_tracking_error_percent": (x - y).std() * np.sqrt(252) * 100,
            })
    return pd.DataFrame(rows)


def run_estimates(factors, days, sessions, returns, vintage, label, available, price_evidence, model, built):
    retrieved = {symbol: row["retrieved_at_utc"] for symbol, row in price_evidence.items()}
    through = {symbol: row["captured_through"] for symbol, row in price_evidence.items()}
    exposures, covariances = [], []
    for date in days:
        rows, covariance = base.estimate_date(
            date, sessions, returns, factors, vintage, label, available, retrieved, through, built,
            window_sessions=WINDOW, minimum=MINIMUM, model=model)
        exposures.extend(rows)
        covariances.extend(covariance)
    return pd.DataFrame(exposures), pd.DataFrame(covariances)


def matched_comparison(proxy, french):
    keys = ["security_key", "provider_ticker", "measurement_date"]
    values = ["model_version", "input_vintage", "n_obs", *base.BETAS, "r_squared"]
    left = proxy.loc[proxy.status.eq("ok"), keys + values]
    right = french.loc[french.status.eq("ok"), keys + values]
    result = left.merge(right, on=keys, suffixes=("_proxy", "_french"), validate="one_to_one")
    if not result["n_obs_proxy"].equals(result["n_obs_french"]):
        raise ValueError("Matched proxy and French fits used different observation counts")
    for column in (*base.BETAS, "r_squared"):
        result[f"{column}_proxy_minus_french"] = result[f"{column}_proxy"] - result[f"{column}_french"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy", type=Path, default=ROOT / "saix/factors/proxy/source.json")
    parser.add_argument("--factors", type=Path, default=ROOT / "saix/factors/202610.json")
    parser.add_argument("--prices", type=Path, default=base.DEFAULT_CAPTURE)
    parser.add_argument("--frozen-raw", type=Path, default=base.DEFAULT_FROZEN)
    parser.add_argument("--start", default=base.FORMATION)
    parser.add_argument("--end", default="2026-12-02")
    parser.add_argument("--sessions", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "saix/proxy_export")
    args = parser.parse_args()

    output = args.output.resolve()
    protected = [ROOT / "saix/export", ROOT / "saix/factors", base.STUDY.parent]
    if (output in {ROOT, ROOT / "saix", *ROOT.parents}
            or (output.is_relative_to(ROOT) and not output.is_relative_to(ROOT / "saix"))
            or any(output.is_relative_to(path) for path in protected)):
        parser.error("Choose a separate proxy output directory under saix/ or outside the project")

    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    if start > end or start < pd.Timestamp("2025-07-01"):
        parser.error("Require 2025-07-01 <= start <= end")

    proxy, provenance = load_proxy(args.proxy)
    french, evidence = base.load_factor_pair(args.factors.parent, base.read_json(args.factors))
    french_cut = evidence[0]["crsp_vintage"]
    french_available = max(row["verified_available_by_utc"] for row in evidence)
    _, frozen_returns = base.load_frozen_prices(args.frozen_raw)
    sessions = base.nyse_sessions(frozen_returns.index, end, args.sessions)
    days = sessions[(sessions >= start) & (sessions <= end)]
    if not len(days):
        parser.error("Date range contains no measurement sessions")

    returns, price_evidence = base.load_yahoo_capture(args.prices, sessions)
    price_hash = base.sha256(args.prices)[:12]
    proxy_vintage = f"xang1234-{provenance['sha256'][:12]}_yahoo-{price_hash}"
    french_hashes = "-".join(row["sha256"][:12] for row in evidence)
    french_vintage = f"french-{french_cut}-{french_hashes}_yahoo-{price_hash}"
    proxy_available = base.utc(provenance["retrieved_at_utc"])
    built = datetime.now(UTC).isoformat()
    exposures, covariances = run_estimates(
        proxy, days, sessions, returns, proxy_vintage, provenance["ref"], proxy_available,
        price_evidence, PROXY_MODEL, built)

    matched_dates = proxy.dropna().index.intersection(french.dropna().index)
    comparison_days = days.intersection(matched_dates)
    proxy_matched, french_matched = exposures.iloc[:0], exposures.iloc[:0]
    if len(comparison_days):
        proxy_matched, _ = run_estimates(
            proxy.loc[matched_dates], comparison_days, sessions, returns, proxy_vintage,
            provenance["ref"], proxy_available, price_evidence, PROXY_MODEL, built)
        french_matched, _ = run_estimates(
            french.loc[matched_dates], comparison_days, sessions, returns, french_vintage,
            french_cut, french_available, price_evidence, FRENCH_MODEL, built)
    comparison = matched_comparison(proxy_matched, french_matched)
    coverage = (exposures.groupby(["provider_ticker", "status"])["measurement_date"]
                .agg(sessions="size", first_date="min", last_date="max").reset_index())
    checks = factor_validation(proxy, french)
    tables = {
        "security_exposures": exposures, "factor_covariance": covariances,
        "coverage_summary": coverage, "factor_validation": checks,
        "matched_french_comparison": comparison,
    }
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".saix-proxy-", dir=output) as temp:
        for name, table in tables.items():
            Path(temp, f"{name}.csv").write_text(table.to_csv(index=False, float_format="%.16g"))
        for path in Path(temp).iterdir():
            path.replace(output / path.name)
    print(f"GitHub snapshot has {len(proxy)} rows through {proxy.index.max().date()}.")
    print(f"Fitted {exposures.status.eq('ok').sum()} of {len(exposures)} security-sessions.")
    print(f"Compared {len(comparison)} matched 252-session estimates with French.")


if __name__ == "__main__":
    main()
