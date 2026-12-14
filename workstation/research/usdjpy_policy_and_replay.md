# USD/JPY paper policy and reserved-year replay

**Recommendation.** Forward-test the frozen upside signal with one fully funded USD 1,000 spot position and retain JPY cash as the benchmark. A historical reference-price exercise lost **JPY 11,967**, or **0.798%** of the JPY 1.5m seed. Entering long on every eligible score under the same cooldown lost JPY 12,070. A JPY 103 advantage over that simple comparator provides little reason to claim a signal edge. The working result is a verifiable portfolio experiment with a named signal, dated decisions and measurable costs. [Aggregate results](usdjpy_replay_summary.json)

## What was verified

The October 27, 2026 freeze contains the development-nominated `nw_catboost`. The 18-tree model uses 34 ordered inputs and was fitted on 1,009 development rows. Its outcome is whether the next cleaned-session USD/JPY close rises by more than the larger of 10 bp or half its trailing 20-session volatility. A higher quote means a stronger dollar. The score is an uncalibrated probability estimate. It supplies direction and a hurdle, with no expected-P&L or short signal attached.

The inputs cover USD/JPY returns and volatility, Tokyo-to-New York movement, U.S.–Japan rates and curve changes, TOPIX and its industry groups, VIX, U.S. equities and ETFs, other G10 FX pairs, oil, gold, published CFTC yen positioning and release calendars. The original pipeline’s broader source catalog also records unused fields. The 34-feature shortlist, its order, upstream data and lags are accessible in the handoff. Calendar events and release timestamps belong in a time-series or calendar feed. [Research input map](usdjpy_machinelearning_research/usdjpy_features.csv)

I verified the hash of the frozen manifest, saved scores, model, FX label calendar, and BOJ input file. Then I loaded the verified native model, aligned its ordered columns to the private feature file, and rescored all **229 primary reserved-year predictions**. Maximum absolute difference from the saved scores was **0.0**. There are 258 labeled decisions from October 22, 2025 through October 20, 2026, with the last outcome observed October 21. The submission excludes 29 decisions under its CFTC-age rule. Its companion study relaxes the CFTC-age cap and is a separate cohort. The single flagged prediction in the primary results stayed in this replay. All scores were generated retrospectively. No live completion or delivery timestamp exists for them.

## Forward policy for PM approval

| Decision | Proposed treatment |
| --- | --- |
| Signal | Buy USD versus JPY if the original eligible score is at least **0.34184247875202556**. Otherwise remain flat. Use the frozen inner-development threshold throughout. |
| Capital and risk | Start with JPY 1,500,000. Exchange JPY for exactly USD 1,000 once per entry. Maximum exposure is USD 1,000. Keep cash fully funded, with zero financing in this immediate-settlement paper model. |
| Clock | Treat the FMP daily price as available at 17:00 America/New_York, per the workstation assumption. A fresh run must still deliver the original identified score by 17:05, with all other input feeds eligible. Store both scheduled and actual times. |
| Fill | After the sealed decision, use the first verified executable ask before the earlier of 17:10 ET or the horizon. Require a tradeable quote no older than 60s, uncrossed positive bid/ask, USD 1,000 available on both sides and spread ≤ JPY 0.10/USD. Book JPY 10 per fill. Model no additional slippage for a size-qualified quote. |
| Exit | At the next cleaned FX session’s 17:00 ET horizon, submit the full USD sale. Use the first qualified bid at or after the horizon. The entry spread cap does not veto a required exit. Retain an unfilled exit obligation and suspend new entries until flat. No intraday stop, shorting, scaling or reversal. |
| Reentry | Retain the Paper Trader’s same-New-York-date exit cooldown for the first prospective batch. It makes post-exit round trips easy to audit and reduces turnover. A verified 17:00 sale and a new 17:05 decision can coexist without overlapping positions. The table below quantifies this alternative. |
| Calendar and rollover | Predeclare each eligible session, the next cleaned-session horizon and supervised exit/recovery windows. Align the quote venue’s actual hours and holidays with research sessions. Fully funded cash spot has no futures roll. A leveraged retail FX simulation would separately need broker-specific swap schedules and value-date handling. |
| Reporting | Primary P&L in JPY equals USD quantity × (sell bid − buy ask) less both JPY fees. Divide that amount by exit USD/JPY for realized USD attribution. To report the whole account in USD, translate all remaining JPY at the as-of rate and compare with identical JPY seed cash held untouched. |
| Forward trial | Use the first 20 predeclared supervised eligible decision sessions, with exit-only recovery coverage. Report every forecast, missing input, quote skip, fill, fee, risk incident and remaining USD balance. Each policy version gets its own identity. |

The November accounting and OANDA acceptance fixtures exercised generated inputs. They establish neither paper fill evidence nor market liquidity for the holdout. The December Paper Trader draft replaced the earlier prototype’s USD lending assumption, fixed extra slippage and drawdown latches. This proposal follows the later draft, using the user's explicit FMP cutoff assumption.

## Historical execution convention

The source archives provide genuine saved scores, dated FMP closes and **BOJ FXERD04 Tokyo spot midpoints at 17:00 JST**. The material reviewed supplied no qualified historical OANDA bid/ask and size in the live policy’s 17:05–17:10 ET window. A literal quote-qualified replay therefore has zero verified entry fills. I counted no simulated fills against that live rule.

For a separate delayed-entry simulation, seal the decision at 17:05 ET on day D. Precommit to the 17:00 Tokyo fixing on the **next cleaned FX date** and a sale at that date’s 17:00 New York FMP close. The Tokyo fixing occurs at 03:00 Eastern Standard Time or 04:00 Eastern Daylight Time. This covers 13–14 hours of the signal horizon, omitting the preceding overnight move. The BOJ series publishes the fixing later, generally the next Japanese business morning. It supplies a retrospective valuation of the precommitted paper transaction. A Japan holiday without an observed fixing produces a skipped entry. The FMP close is a date-only vendor reference with unverified quote side. Neither input proves an executable price or available size.

Base case applies a transparent assumed **JPY 0.04/USD full spread** at each reference, adding half to entry and subtracting half from exit. At USD 1,000 this costs JPY 40 per round trip, plus JPY 20 in modeled commission. The policy thresholds were fixed independently of these results. Labels, realized returns and exception flags are excluded from entry decisions. The dated research calendar supplies the ex-post cleaned-session schedule for this simulation. A prospective strategy would bind the calendar before submitting each order.

## Results

| Policy | Completed round trips | Hours exposed | Before costs, JPY | After costs, JPY | Return on JPY seed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Signal with cooldown | 88 | 1,165 | −6,687 | −11,967 | −0.798% |
| Every eligible score long, with cooldown | 110 | 1,460 | −5,470 | −12,070 | −0.805% |
| Signal with same-evening decisions allowed | 145 | 1,921 | −6,148 | −14,848 | −0.990% |
| Every eligible score long, same-evening decisions allowed | 213 | 2,825 | −8,786 | −21,566 | −1.438% |
| Remain in JPY cash, assumed zero interest | 0 | 0 | 0 | 0 | 0.000% |

The primary policy traded October 23, 2025 to October 19, 2026. Of the 258 decision dates, 29 had no eligible forecast, 87 were suppressed on an exit date, 48 fell below threshold, six had no usable next-session Tokyo fix and 88 completed a round trip. Across all 229 saved forecasts, 154 exceeded the threshold. Of the 88 trades, 45 made money after costs and 43 lost money. The maximum drawdown measured at closed-day marks was 0.858%. Peak intraday drawdown was unobserved. The four decision-quarter P&Ls were −1,633, −7,412, +777 and −3,699 JPY.

With identical attached decisions, the net P&L becomes −8,447 JPY with zero spread, −10,207 JPY with a two-pip full spread and −17,247 JPY with a ten-pip full spread. Commission remains included. Under the base case, ending cash was JPY 1,488,033. Translating daily realized gains/losses at each exit gives −USD 77.01. Translating the final performance difference versus idle JPY at the final FX rate gives −USD 75.68. The remaining seeded JPY carries its own translation exposure. Signal vs all-eligible-long comparisons have different hours in the market, so simple net differences do not isolate forecasting skill.

## Evidence and reproduction

| Original research file, relative to the private project root | Use |
| --- | --- |
| `usdjpy_pms_handoff/HANDOFF.md`, `forecast_contract.md`, `inputs.csv`, `features.csv`, `artifacts.csv` | December 9 research handoff, input lineage, dated model provenance and private source locations |
| `policy_v1.md`, `policy_v1_examples.json` | December 9 Paper Trader draft, quote admission, sizing, exits and illustrative lifecycle examples |
| `integration_work/accounting_baseline_20261110/accounting_specification.v1.json`, `paper_baseline_20261110/SPECIFICATION.v1.1.txt` under `integration_work` | Earlier integration units, FX cash arithmetic and superseded pilot assumptions |
| `integration_work/oanda_source_preflight_20261109/disposition.v1.json`, `integration_work/paper_oanda_profile_20261109/parent_acceptance_receipt.v1.json` | Source-only preflight and generated quote-adapter test provenance |
| `data_review/data/results/reserved_year/frozen/frozen_manifest.json`, `nw_catboost.joblib`, `nw_catboost.cbm` in that folder | Immutable model identity, feature order and development threshold |
| `data_review/data/results/reserved_year/predictions/nw_catboost.csv` | Primary cohort scores, flags and realized labels |
| `data_review/data/aligned/reserved/usdjpy_5pm_et_label_reserved.csv`, `jpy_sources_reserved.csv` in that folder | Cleaned FX session chain, NY closes, Tokyo fixing observation/publication timestamps |

Run from the workstation. All input files remain read-only. The base script needs only Python's standard library. Add the optional verification switch with the original CQF CatBoost environment to reproduce the fresh model check.

```sh
FORECAST_ROOT="/Users/saireddivari/CQF/ML and Data Science/Module 4/USDJPY Upside Forecasting"
.venv/bin/python workstation/research/usdjpy_replay.py --research-root "$FORECAST_ROOT"
"/Users/saireddivari/CQF/.venv/bin/python" workstation/research/usdjpy_replay.py \
  --research-root "$FORECAST_ROOT" \
  --verify-model-on "$HOME/Library/Application Support/CQF/private_data/jquants/reserved/usdjpy_features_full_reserved.csv"
```

The optional `--private-audit` switch writes the date-by-date decision and modeled fill evidence to a local path you choose. The repository contains aggregate results and code. Its reproducible work ends with the saved primary holdout. A new prospective forecast needs a fresh, point-in-time snapshot of market, rates, positioning and calendar inputs, plus an actual delivery timestamp. A timestamped bid/ask feed with adequate size and a supervised calendar would permit a forward execution test. Neither the proxy losses nor the original classifier's AUC answer what that forward trial will earn.
