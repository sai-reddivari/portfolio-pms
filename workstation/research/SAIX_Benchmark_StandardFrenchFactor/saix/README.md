# SAIX daily FF5 + momentum risk export

The export covers 45 US equity sessions from September 30 through December 2, 2026. Each of the ten securities has 23 reconstructed fits through October 30 with 504 valid observations per fit. The 22 sessions from November 2 through December 2 have explicit missing-factor rows. Adjusted-price returns for all ten names and SMH cover the full requested period and the lookback needed for the first fit, with zero gaps in that span.

Run from the Quiet Index project root with Python 3.11 or newer, NumPy, and pandas.

~~~sh
python3 saix/export_exposures.py
~~~

The command uses the retained Yahoo capture at **local/saix-factor-inputs/yahoo-20261210.json**, the French archives and hashes under **saix/factors/**, and the frozen study input directory in the restored Quiet Index checkout. The Yahoo capture follows the study's local-only raw market-data convention. Use **--frozen-raw** for another copy of the original raw directory with its manifests, **--prices** for another timestamped Yahoo chart capture, and **--factors** for a different matched pair of official daily French ZIPs with a manifest in the same format. Use **--start**, **--end**, and **--output** to select a run. For dates beyond 2026, pass **--sessions** with an official US equity calendar CSV containing a sorted **session** column. The builder checks and refits the frozen reference before it writes any exports.

## Data dictionary

| File or field | Meaning |
|---|---|
| [security_exposures.csv](export/security_exposures.csv) | One row per **security_key**, **measurement_date**, and **model_version** within this export. |
| **security_key**, **provider_ticker** | Stable key in the form US:ABNB and the Yahoo USD listing symbol. The workshop PMS security master joins the symbol to instrument_id. |
| **measurement_date**, **window_start**, **window_end**, **window_sessions** | US equity session dates. The inclusive 504-session trailing window ends on measurement date. Sessions come from the frozen US equity session index and the published NYSE calendar after its last date. |
| **n_obs**, **last_observation_date** | Complete observations actually used, or complete observations found before a fit was withheld. For an accepted fit, use the last observation date to calculate data age at the PMS cutoff. |
| **stock_return_on_measurement_date** | Whether a valid adjusted-close stock return exists on measurement date, independently of the factor series. |
| **beta_mkt_rf**, **beta_smb**, **beta_hml**, **beta_rmw**, **beta_cma**, **beta_mom** | Dimensionless slopes for market excess return, size, value, profitability, investment, and momentum, in that order. |
| **alpha**, **residual_variance**, **residual_variance_units**, **r_squared** | Daily decimal intercept, unannualized residual sum of squares divided by (n_obs − 7), daily decimal return squared, and unitless in-sample R². |
| **status**, **availability_status** | **ok** means a fit exists. Other statuses explain blank values. **reconstructed** means the recorded inputs were assembled after measurement date. **verified_by_study_cutoff** identifies a fit computed by the frozen study before the November 2 cutoff. |
| **factor_vintage**, **input_vintage**, **build_timestamp_utc**, **inputs_verified_by_utc** | CRSP cut, combined source snapshot ID, export creation time, and evidence-backed bound by which all used inputs had been observed. The bound can be later than first public availability. |
| [factor_covariance.csv](export/factor_covariance.csv) | Six ordered rows per **measurement_date**, **input_vintage**, and **model_version**. Pivot **factor_row** against the six factor columns in the same order as the betas. Sample covariance uses divisor (n_obs − 1) in daily decimal return squared. It uses the common FF5, momentum, RF, and SMH eligibility dates before stock-specific filtering. It includes the August 31 replay matrix and status rows for uncovered dates. |
| [coverage_summary.csv](export/coverage_summary.csv), [coverage_failures.csv](export/coverage_failures.csv), [price_return_gaps.csv](export/price_return_gaps.csv) | Coverage per ticker, reasons for each missing estimate, and missing stock or SMH return dates across the rolling lookback and requested period. The gaps file has only a header in this run. |
| [source_files.csv](export/source_files.csv), [frozen_validation.csv](export/frozen_validation.csv) | Source timestamps, last return date, and checksums. All 36 study slopes are listed alongside their refit values and errors. |
| [november_02_replay.csv](export/november_02_replay.csv) | One row per security at the November 2, 4 p.m. ET cutoff, using the PMS workshop's session-close convention. Includes age in calendar days and sessions. The next verified update fields give the newest calculable fit at the next evidenced input availability. |

The model fits an intercept and six factors to the stock's daily simple adjusted return minus the same-session French RF. It converts French percentage returns to decimals once, maps source missing codes to null, and excludes dates with a missing or nonfinite required input. Adjusted closes on the current and immediately preceding US equity session determine each stock return. A zero-volume or unavailable price is excluded. Consecutive-session returns never span a missing price.

The published study applies the same complete-case dates to all its model variants. A security's row must have a valid stock excess return, all six factors, and SMH's adjusted return minus RF. The frozen validation also applies the original study's eligibility and price-cleaning logic for security history and quarantines. In the daily SAIX fit, SMH determines which dates enter the regression. The regressors are the six French factors and an intercept. The study and export both require at least 400 valid observations. An unsupported factor measurement date has blank betas even when its trailing window contains 400 older valid rows.

## Availability and replay

Times below are UTC. The ZIP member time is an unzoned file creation signal. The study recorded server modification times for its August downloads. For the October downloads the earliest evidence for the exact bytes is the local download timestamp.

| French source file | Last return | Earlier evidence | Retrieved |
|---|---|---|---|
| August daily FF5 including RF | Aug 31 | ZIP Sep 24 at 09:09:46. HTTP last modified Sep 25 at 21:55:02 UTC. | Study Oct 14 at 01:54:01 UTC |
| August daily momentum | Aug 31 | ZIP Sep 24 at 09:14:28. HTTP last modified Sep 25 at 21:55:02 UTC. | Study Oct 14 at 02:10:28 UTC |
| October daily FF5 including RF | Oct 30 | ZIP Dec 8 at 09:10:56. | Export Dec 10 at 05:37:13 UTC |
| October daily momentum | Oct 30 | ZIP Dec 8 at 09:16:56. | Export Dec 10 at 05:37:15 UTC |

The frozen study's August fit was built October 17 at 00:01:25 UTC. It is the latest verifiable fit at the November 2 decision cutoff for ABNB, DASH, UBER, HOOD, COIN, and PLTR. The underlying data were 63 calendar days or 44 sessions old. No adjusted-price vintage covering SNOW, WRBY, GDRX, or AFRM was verified by the decision cutoff.

A third-party dataset documents a November 9 retrieval of the September daily French data, covering September 30. The evidence needed to establish a September update for replay is the exact September daily FF5 and momentum ZIPs or a faithful archived copy, with publication or retrieval evidence dated by the decision cutoff. The four additional names also require contemporaneously evidenced adjusted histories. The next computable update with both official French files and all eleven price series verified here is the October 30 estimate, whose inputs were all observed by December 10 at 06:04:19 UTC. The exact first usable time after November 2 remains unverified.

Sources [Kenneth French Data Library](https://mba.tuck.dartmouth.edu/pages/Faculty/ken.french/data_library.html), [September vintage retrieval evidence](https://sigmafield.app/learn/econometrics/1.3.6), and [NYSE calendar](https://www.nyse.com/trade/hours-calendars).

## Examples and PMS join

| ABNB measurement date | Market | SMB | HML | RMW | CMA | MOM | Availability |
|---|---:|---:|---:|---:|---:|---:|---|
| Sep 30 | 1.28162 | 0.16347 | −0.15074 | −0.08148 | 0.21517 | −0.55930 | Reconstructed |
| Oct 1 | 1.28245 | 0.15963 | −0.14656 | −0.09173 | 0.22274 | −0.56376 | Reconstructed |
| Aug 31 | 1.25521 | 0.05634 | −0.09802 | −0.24831 | 0.20786 | −0.58740 | Saved study fit available by Nov 2 |

Left-join the PMS's dated weights to its security master and then to the selected exposure rows. For historical analysis, select measurement date and model version. For a trading replay, first select an estimate with evidence by the decision cutoff. Use the August 31 rows in the replay file for this decision. After selecting exposures, join to covariance on measurement date, model version, and input vintage. For each factor, sum weight times beta on covered positions. Report uncovered weight and data age alongside the result. Preserve missing betas, and label the sum as a covered contribution when coverage is incomplete.

The read-only join to the workshop security master matched all ten instruments. Using the PMS's September 30 benchmark weights, the six reconstructed portfolio exposures in factor order were **1.44498, 0.05779, −0.37331, −1.06755, −0.42663, −0.61747** at 100% coverage. Using the PMS's November 2 dated benchmark weights, the six eligible replay rows cover 67.88% of weight. This check used the PMS's own reference holdings and dated marks.

| Yahoo ticker | Workshop PMS instrument_id |
|---|---:|
| ABNB | 1 |
| SNOW | 2 |
| DASH | 3 |
| UBER | 4 |
| HOOD | 5 |
| COIN | 6 |
| WRBY | 7 |
| PLTR | 8 |
| GDRX | 9 |
| AFRM | 10 |

## GitHub proxy replication

Run the separate proxy export from the project root.

~~~sh
python3 saix/export_proxy.py
~~~

The export uses the pinned U.S. value-weighted CSV from xang1234/factors, with the original file and checksums under **saix/factors/proxy/**. It maps UMD to momentum, converts percentages to decimal returns, and uses the source's RF, which the publisher carried forward after September 30. The model uses the study's 252-session sensitivity window and 200-observation minimum, the same six-factor regression with an intercept, and the same stock, RF, and SMH mask as the official export. The official model continues to use its 504-session window. [Pinned source](https://github.com/xang1234/factors/blob/daily-2026-12-04/output/US/US_factors_vw_daily.csv)

The inspected GitHub file contains 356 daily rows through November 27, 2026. The December 7 and December 8 repository tags contain the same CSV blob. The proxy has 420 estimates for all ten securities across 42 sessions, including 19 November sessions beyond the official French coverage. November 30 and December 1–2 carry missing-factor status. All 420 estimates are reconstructed. The publisher built the backfill on December 1, after the November 2 decision cutoff. [Publisher methodology](https://github.com/xang1234/factors#point-in-time-and-why-it-matters)

The factor comparison reuses the official October French vintage. Over 337 shared daily rows through October 30, the six factor correlations range from **0.970 to 0.999**. The 315-row slice through September 30 uses the publisher's comparison dates with our October French vintage, so its results are approximate reproductions of the publisher's validation table. [Publisher validation](https://github.com/xang1234/factors/blob/main/output/US/validation.md)

The beta comparison reruns both models over the same 252-session windows and complete observation dates. The 230 matched security-session pairs have a mean absolute beta difference of **0.091** across all six factors. Market and momentum are closest on average at **0.032** and **0.031**. The largest absolute difference is **0.447** for WRBY's investment beta on October 6.

| Proxy output | Contents |
|---|---|
| [security_exposures.csv](proxy_export/security_exposures.csv) | The same schema as the official export, with a distinct proxy model version and source vintage. |
| [factor_covariance.csv](proxy_export/factor_covariance.csv) | Six covariance rows per date on the proxy basis, including coverage statuses. |
| [coverage_summary.csv](proxy_export/coverage_summary.csv) | Per-ticker fitted and missing-factor periods. |
| [factor_validation.csv](proxy_export/factor_validation.csv) | Daily correlations and annualized tracking errors against French. |
| [matched_french_comparison.csv](proxy_export/matched_french_comparison.csv) | Both 252-session fits, their observation counts, and differences for each beta and R². |

A portfolio using proxy betas should pair them with the proxy covariance. The November 2 as-of replay continues to use the pre-cutoff evidence in the official replay table.
