"""Reconstruct OEF and OEX betas with the SAIX study's pinned sampling and OLS code."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from xml.etree import ElementTree

import numpy as np
import pandas as pd


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_oef(path, sessions):
    # The workbook contains unescaped ampersands in the prose worksheets.
    # Parse just the historical worksheet, retaining the source's NAV precision.
    xml = path.read_text()
    match = re.search(r'<ss:Worksheet ss:Name="Historical">(.*?)</ss:Worksheet>', xml, re.S)
    if not match or 'iShares S&P 100 ETF' not in xml:
        raise ValueError("Expected the iShares S&P 100 ETF workbook and historical NAVs")
    root = ElementTree.fromstring('<root xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
                                  + match.group(1) + '</root>')
    rows = [[cell.text for cell in row.findall('{*}Cell/{*}Data')]
            for row in root.findall('{*}Table/{*}Row')]
    if rows[0][:3] != ['As Of', 'NAV per Share', 'Ex-Dividends']:
        raise ValueError("Unexpected iShares historical columns")
    frame = pd.DataFrame(rows[1:], columns=rows[0])
    frame.index = pd.to_datetime(frame['As Of'], format='%b %d, %Y')
    if not frame.index.is_unique:
        raise ValueError("Duplicate NAV dates")
    frame = frame.reindex(sessions)
    nav = pd.to_numeric(frame['NAV per Share'])
    dist = pd.to_numeric(frame['Ex-Dividends'].replace('--', '0'))
    if nav.dropna().le(0).any() or dist.dropna().lt(0).any():
        raise ValueError("Invalid NAV or distribution")
    return (nav + dist) / nav.shift() - 1


def read_oex(path, sessions):
    block, = json.loads(path.read_text())['chart']['result']
    meta = block['meta']
    if (meta['symbol'], meta['instrumentType'], meta['currency']) != ('^OEX', 'INDEX', 'USD'):
        raise ValueError("Expected the USD S&P 100 price index")
    index = pd.to_datetime(block['timestamp'], unit='s', utc=True).tz_convert(
        'America/New_York').tz_localize(None).normalize()
    if not index.is_unique:
        raise ValueError("Duplicate index dates")
    levels = pd.Series(block['indicators']['quote'][0]['close'], index=index).reindex(sessions)
    if levels.dropna().le(0).any():
        raise ValueError("Invalid index level")
    return levels / levels.shift() - 1


def build(study, bundle, oef, oex):
    sys.path.insert(0, str(study / 'saix'))
    import export_proxy as model
    import export_exposures as base

    factors, manifest = model.load_proxy(bundle / 'saix/factors/proxy/source.json')
    raw = bundle / 'local/saix-factor-inputs/yahoo-20261210.json'
    data = json.loads(raw.read_text())['SMH']['data']
    sessions = pd.to_datetime(data['timestamp'], unit='s', utc=True).tz_convert(
        'America/New_York').tz_localize(None).normalize().sort_values()
    if not sessions.is_unique:
        raise ValueError("Duplicate SMH dates")
    returns, _ = base.load_yahoo_capture(raw, sessions)
    returns['oef'] = read_oef(oef, sessions)
    returns['oex'] = read_oex(oex, sessions)
    exported = pd.read_csv(bundle / 'saix/proxy_export/security_exposures.csv')
    vintage = f"xang1234-{manifest['sha256'][:12]}_yahoo-{digest(raw)[:12]}"
    output = {}
    for date, group in exported.groupby('measurement_date'):
        if not group.status.eq('ok').all():
            continue
        if (set(group.provider_ticker) != set(base.TICKERS) or len(group) != len(base.TICKERS)
                or set(group.model_version) != {model.PROXY_MODEL} or set(group.input_vintage) != {vintage}):
            raise ValueError(f"Unexpected model or constituents at {date}")
        window = sessions[(sessions >= group.window_start.iloc[0]) & (sessions <= date)]
        if len(window) != model.WINDOW:
            raise ValueError(f"Expected a full session window at {date}")
        stock, common = base.sample(returns, factors, window)
        row = {'window_start': str(window[0].date()), 'n_obs': len(common)}
        for ticker in [*base.TICKERS, 'oef', 'oex']:
            joint = base.joint_sample(stock[ticker], common)
            if not joint.index.equals(common.index) or len(common) != model.WINDOW:
                raise ValueError(f"Common-window dates incomplete for {ticker} at {date}")
            fit = base.fit_security(joint)
            betas = fit['coefficient'][1:]
            if ticker in base.TICKERS:
                expected = group.loc[group.provider_ticker == ticker, base.BETAS].iloc[0]
                np.testing.assert_allclose(betas, expected, atol=1e-10, rtol=1e-10)
            else:
                row[ticker] = betas.tolist()
                row[ticker + '_r_squared'] = fit['r_squared']
        output[date] = row
    return dict(model=model.PROXY_MODEL, saix_vintage=vintage, factors=base.FACTORS,
                factor_sha256=manifest['sha256'], smh_and_stocks_sha256=digest(raw),
                oef_sha256=digest(oef), oex_sha256=digest(oex), measurements=output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['study', 'bundle', 'oef', 'oex', 'output']:
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    result = build(args.study, args.bundle, args.oef, args.oex)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
