# SaiFi Investment Lab

**PaperTrading Portfolio Workbench** is a local Python and PostgreSQL application for following a paper investment decision from order and fill through cash, positions, valuation and risk. Four illustrative portfolios share the workstation. Each pairs a booked portfolio with research specific to its mandate, so a reviewer can compare a proposed trade with what the portfolio actually owns.

## Portfolios

| Portfolio | A question to explore | What the dashboard shows |
| --- | --- | --- |
| SAIX Index Tracker | What did the ETF sell to pay a redemption, and what did tighter tracking cost? | Follow the November 18 cancellation of 10,000 ETF shares through constituent sales, settlement and payment. Compare the booked full-replication policy with a cash-first replay on the same flows. Inspect active weights and six-factor exposures. |
| Multi-Strategy Allocation Fund | Which losses would an event-contract hedge offset in a conventional portfolio? | Global Macro, US Equities and US Fixed Income hold listed investments. A portfolio overlay can hedge across sleeves. Fed and GDP contract scenarios show the premium, conditional payout and loss remaining under stress. |
| Event Markets Trading Book | Given a contract I own, what does a second trade protect? | Binary outcomes and long/short perpetual futures roll up to one portfolio. The Contract Payoff Lab pairs positions through settlement rules. For example, ten Notre Dame semifinal NO contracts cost a modeled $3.15 and pay $10 on a quarterfinal exit. Changing the quantity recalculates the scenario while the booked championship holding stays at 338. |
| USD/JPY Upside Strategy | How does a research forecast become an executable FX decision? | Compare an 88-round-trip historical replay with a separately funded prospective paper strategy. Inspect the model inputs, decision clock, entry and exit rules, execution assumptions, and results in yen and dollars. |

For SAIX, the tracking index holds 20 reference shares of each of ten stocks. Fund and index weights can move together without requiring a trade. A capital event, a 10-basis-point active weight in a name, or investable cash reaching 25 basis points of NAV triggers review. The cash-first policy allows a 5-basis-point correction band. Both policies record decisions and simulated fills, so differences in fees and residual exposure can be traced to individual orders. [Rebalancing implementation](workstation/strategies/saix.py)

## From trade to browser

| Step | What happens | Where to look |
| --- | --- | --- |
| Identify and price | The security master resolves the instrument and its identifiers. Pricing configuration distinguishes provider, field and price basis. FMP, J-Quants and FRED supply listed-market and reference series. Kalshi supplies event-market history. | [Security schema](workstation/security_master/schema.sql) · [Daily price loader](workstation/market_data/daily_prices.py) · [Kalshi history](workstation/market_data/history.py) |
| Book | Booking assigns the trade to a portfolio, account and sleeve. PostgreSQL links fills, cash movements and fees by booking ID. Open lots carry the remaining quantity and basis. The listed-trade importer recognizes a repeated external trade ID and rejects conflicting economics. | [Booking](workstation/accounting/booking.py) · [Listed-trade import](workstation/accounting/trade_import.py) |
| Value and reconcile | Listed paper fills use the as-traded open and EOD holdings use the as-traded close. Adjusted prices support return research. A dividend creates a receivable before payment moves it into cash. Event contracts use outcome-specific marks. Perpetuals report signed exposure separately from posted margin. | [Valuation](workstation/accounting/valuation.py) · [Corporate actions](workstation/accounting/corporate_actions.py) · [ETF reconciliation](workstation/reports/saix_book.py) |
| Serve and explore | Python report functions read the book. A read-only web application serves HTML and JSON, including `/retail` and `/retail.json`. A separate exporter embeds dated reports and browser-side controls in a portable ZIP. | [Web routes](workstation/web/routes.py) · [Offline export](workstation/web/export.py) |

## Run locally

Use Python 3.11+ and an installed PostgreSQL distribution with `initdb`, `pg_ctl` and `postgres`. If the PostgreSQL executables are outside your PATH, set `PMS_TEST_PG_BIN` to their directory. From the repository root run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-runtime.txt
.venv/bin/python -m workstation --port 8793
```

Open [the workstation directory](http://127.0.0.1:8793/). Startup prepares a local PostgreSQL cluster, publishes the reference benchmark, books the retail example and attempts pending Kalshi price requests. Use the sidebar for positions, trade history, cash, security master, pricing, corporate actions and benchmarks.

The checkout includes the portable workshop catalog and benchmark seed. The fully populated review edition also draws on local price history, corporate actions, portfolio bookings and research inputs. The prospective FX book requires eligible forecasts and quotes. Reproducing its historical book requires the original research inputs configured via `USDJPY_RESEARCH_ROOT`. [FX policy and replay](workstation/research/usdjpy_policy_and_replay.md)

### Populate dated listed-security books

With the configured vendor credentials and source inputs available, the following commands use the reporting cutoffs of the December 2026 edition. The loader stages acquisitions in SQLite and publishes reference data for the PostgreSQL reports.

```sh
.venv/bin/python -m workstation.market_data.daily_prices --through-us 2026-12-09 --through-japan 2026-12-10
.venv/bin/python -m workstation.accounting.corporate_actions --through 2026-12-09
.venv/bin/python -m workstation.accounting.institutional --through 2026-12-09
.venv/bin/python -m workstation.reports.saix_book
```

To import trades for the institutional book, supply a CSV with the header `external_id,trade_date,sleeve,symbol,quantity`. Positive whole quantities buy and negative quantities sell. The instrument must be configured with a verified price for the session.

```sh
.venv/bin/python -m workstation.accounting.trade_import my-trades.csv
```

### Research inputs in this checkout

The SAIX dashboard reads the derived security exposures and covariance tables, instrument crosswalk and checksums. Regenerating the estimates requires the original price capture and factor returns. The [factor methodology](workstation/research/SAIX_Benchmark_StandardFrenchFactor/saix/README.md) and dated source manifests identify those inputs. The USD/JPY dashboard and offline export use the feature definitions, aggregate replay results, public exhibits and two research papers. Private worked examples and producer handoff notes stay local.

## Run the checks

```sh
.venv/bin/python -m unittest workstation.saix_replay_test workstation.reports.related_contracts_test
```

The ETF tests reconstruct shares and cash from activity and check that future prices cannot change an earlier decision. The related-contract tests check that actual holdings take precedence over previews. On a seeded local database with verified price history, run the import test to exercise FIFO partial sales, repeat imports, conflicting IDs and rollback of an unaffordable or oversold batch.

```sh
PMS_TEST_PAPER_DB=1 .venv/bin/python -m unittest workstation.accounting.trade_import_test
```

## Review offline

From a populated local workstation, create the reviewer edition or refresh the SQLite inspection copy.

```sh
mkdir -p output
.venv/bin/python -m workstation --export-demo output/paper-portfolio-demo.zip
.venv/bin/python -m workstation.storage.snapshot
```

Unzip the reviewer edition and open `index.html`. Date selectors, payoff scenarios and the Paper Trade Lab run in the browser against the exported snapshot. They work with the workstation offline and leave its PostgreSQL ledger untouched. To see newer data, refresh the local books and export a new edition.

| Location | Purpose | Git |
| --- | --- | --- |
| `workstation/` | Application, SQL schemas, tests, input definitions and selected research used by reports | Versioned source and inputs |
| `workstation/etf_workshop.sqlite` | Portable catalog and benchmark seed used by the workshop and tests | Versioned seed |
| `.local-runtime/` | Local PostgreSQL cluster, acquired histories and machine-specific state | Ignored |
| `output/` | Reviewer bundles, videos, generated guides, operational receipts and the inspectable `workstation_postgres.sqlite` snapshot | Ignored |

The lab is an independent research and practice project. Fills are simulated and the reviewer edition uses dated market inputs. [Reference-data storage](workstation/storage/reference_storage.md) · [Institutional mandate](workstation/research/multistrategy_mandate.md) · [Hedge research](workstation/research/strategy_hedge_candidates.md)
