# SaiFi Investment Lab

**Paper Trading Workbench** is a local Python and PostgreSQL application for following a paper investment decision from order and fill through cash, positions, valuation and risk. Four illustrative portfolios share the workstation. Each pairs a booked portfolio with research specific to its mandate, so a reviewer can compare a proposed trade with what the portfolio actually owns.

## Trace an investment decision from research to results

[Trading Insights](saifi_review/insights.py) pairs simulated fills, separates trading costs from investment results and shows how individual holdings affected each portfolio. [Research Decisions](saifi_review/decisions.py) compares a proposed hedge with leaving the portfolio alone. A declined proposal stays outside booked returns.

- [Portfolio limits and sizing](saifi_decisions/policy.py) checks sleeve weights and shared exposures. Three budgets test how fees, available size and cash affect the protection a contract can provide.
- [Private hedge review](saifi_decisions/README.md) keeps research separate from approval. A paper purchase requires a current book and a fresh check of terms, price, available quantity and funding.
- [Interactive review](saifi_review/README.md) runs in the browser from a dated export. Text to Trade uses scripted examples. The published review cannot submit an order. The private snapshot, credentials, schedules and account records are excluded from this repository.

## Portfolios

| Portfolio | A question to explore | What the dashboard shows |
| --- | --- | --- |
| SAIX Index Tracker | What did the ETF sell to pay a redemption, and what did tighter tracking cost? | Follow the November 18 cancellation of 10,000 ETF shares through constituent sales, settlement and payment. Compare the booked full-replication policy with a cash-first replay on the same flows. Inspect active weights and six-factor exposures. |
| Multi-Strategy Allocation Fund | Which losses would an event-contract hedge offset in a conventional portfolio? | Global Macro, US Equities and US Fixed Income hold listed investments. A portfolio overlay can hedge across sleeves. Fed and GDP contract scenarios show the premium, conditional payout and loss remaining under stress. |
| Event Contracts and Perps Trading Book | Given a contract I own, what does a second trade protect? | Binary outcomes and long/short perpetual futures roll up to one portfolio. The Contract Payoff Lab pairs positions through settlement rules. For example, ten Notre Dame semifinal NO contracts cost a modeled $3.15 and pay $10 on a quarterfinal exit. Changing the quantity recalculates the scenario while the booked championship holding stays at 338. |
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

## Chicago temperature monitor

On a populated local paper book, run `.venv/bin/python -m workstation.chicago --session YYYY-MM-DD --port 8794` for today or tomorrow in Chicago. [Chicago monitor](http://127.0.0.1:8794/chicago) polls Kalshi public markets and NWS roughly once per minute while the host is awake. Choose a saved cycle to inspect the inputs, paper decisions, positions, cash and midpoint P&L as recorded. The [stream audit](http://127.0.0.1:8794/stream-audit.json) compares ledger rows with the event log.

The default is observation only. A local file named `.local-runtime/chicago-paper-YYYY-MM-DD.enabled` opts in to simulated entries for that specific next-day session. Removing the file pauses entries. The [illustrative policy](workstation/strategies/chicago_weather.py) assumes a 2°F forecast error and requires at least 5¢ estimated edge per contract after fees. Each daily high and low permits one purchase capped at ten whole contracts and $5 including fees. The worker verifies depth at the opposing bid before booking against retail paper cash. NWS readings never settle a contract. No broker orders are submitted.

Each cycle records source and receipt times where available, the decision and confirmation, then checkpoints the book in PostgreSQL. External feeds are read before taking booking locks. Security-master registration is idempotent and separate from the paper cash transaction. Institutional paper execution has its own switch. The static reviewer edition does not run this monitor.

## Local paper operations

On a populated book with reconciled history, the same monitor checks for `.local-runtime/paper-operations-YYYY-MM-DD.enabled` at startup. This separate switch enables a ten-minute worker through the end of that Chicago date. To disable it, remove the operations switch and restart the monitor. The Mac must stay awake. The [operations dashboard](http://127.0.0.1:8794/operations) shows the last completed cycle and its timestamp. Reload to see a newer run.

The worker checks the opening ledger before processing eligible listed closes, binary settlements, contract marks and perpetual funding. It replays the book again before screening event contracts against institutional exposures. The [investment team](http://127.0.0.1:8794/investment-team) retains decisions. By default the worker checks open event markets against the closing exposures and records research proposals only. The USD/JPY check reports missing or late evidence and never submits an order. A successful audit verifies the recorded book, not historical coverage for missing observations.

### Institutional paper trial

The worker checks for `.local-runtime/institutional-paper-YYYY-MM-DD.enabled` at the start of each operations cycle. Use the monitor's end date. Removing that file stops new institutional paper fills from the next cycle. Existing positions continue through marking and settlement.

- [Event overlays](http://127.0.0.1:8794/operations#overlay) screen eight market series. Only oil and gold contracts against existing XOM and GLD exposures qualify for automatic paper purchases. Each requires a reconciled book, matching contract terms, fresh opposing size and available cash. The trial allows one purchase per sleeve, at most $50 each and $100 overall including fees. Settlements do not replenish this budget.
- [Core sleeve decisions](http://127.0.0.1:8794/operations#core) use five-session returns, a three-session cooldown and a 0.5% sleeve turnover limit. The rules record a plan before the next session. After that session closes, the worker can simulate a fill at the reported open if the evidence, price gap, inventory and cash checks pass. The pilot uses the 2026 calendar.

## Trading Desk

### Local portfolio desk

On the populated December 2026 workstation, run `.venv/bin/python -m workstation.paper_desk`
and open [Portfolio desk](http://127.0.0.1:8796/desk). The loopback server uses a separate
PostgreSQL database, `saifi_paper_desk`, on the workstation's private cluster. It reads
December 1–16 closes, SAIX reference shares and listed Multi-Strategy weights from the
reference workstation. Keep this write-enabled service private. The offline export excludes it.

Create a blank paper fund, copy a listed model or the SAIX basket, or import trades using the
five-column CSV above. In this desk CSV rows simulate fills at the dated close. Funding and opening
trades post together. The desk assumes whole shares, zero fees, long-only holdings, trade-date cash
and no corporate actions. AAPL uses synthetic marks. The portfolio start date sets the first
day of funding. Imported trades supply their own dates. Optional mandate presets describe
the owner's guidelines without enforcing limits or creating orders.

Use the tabs inside Portfolio desk for its own positions, trades and cash. The sidebar portfolio
reports still describe the original books. A pending cancel reserves its remaining quantity.
Each confirmed execution creates immutable fill and cash records. The allocation and business
date determine which trade under that order receives the fill. FIFO positions use one averaged
opening lot per buy trade. [Ideas · Beta](http://127.0.0.1:8796/desk#ideas) walks through a scripted
gold allocation from investor request to target, approval and simulated fills. [Portfolio Hedge · Beta](http://127.0.0.1:8796/desk#friday)
compares futures sizes before and after an Apple sale. Both run in the browser with fixed inputs.
Neither invokes live AI or posts to the ledger. Prior idea notes remain readable in Portfolios.

Run `.venv/bin/python -m unittest workstation.accounting.desk_test` after initializing the desk.
The database tests roll back their data. Run `node --test workstation/web/friday_test.js workstation/web/paper_oms_test.js workstation/web/ideas_demo_test.js`
for the browser calculations and order state changes.

### MES simulation

[Paper OMS](http://127.0.0.1:8794/paper-oms) lets you submit, amend and cancel a simulated MES limit order. Fill two of three, request cancellation, disconnect the phone and switch to support. Try both outcomes. The late fill changes the position before the simulated exit service confirms the added protection. The web page runs a single order chain with linked exits and a replayable history in the browser tab. The size and planned stop limits are illustrative. There is no broker connection, live price, margin calculation or entry in the PostgreSQL book.

### Order Recovery

Open [Order Recovery](http://127.0.0.1:8794/order-recovery) or `order-recovery.html` in the extracted reviewer edition. Start with **Fill during cancellation** and choose **Replay**. Watch how a flat account with four working orders becomes short one contract. Switch between the trader and support views to compare the evidence each has while the phone is offline. Reset and try **Close the position** to compare the two actions.

All six scenarios run on one simulated clock in the browser. They use synthetic orders and scripted support explanations. They have no access to a broker or the portfolio ledger.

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
