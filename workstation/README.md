# SAIX workshop

## Code map

Start at [__main__.py](__main__.py) to see how the local service starts. To follow a request, open [web/routes.py](web/routes.py).

| Question | Code |
| --- | --- |
| Where is the security master defined? | [security_master/schema.sql](security_master/schema.sql) and [security_master/setup.py](security_master/setup.py) |
| How are trades, FIFO lots and cash booked? | [accounting/booking.py](accounting/booking.py) and [accounting/booking.sql](accounting/booking.sql) |
| Where do prices come from? | [market_data/kalshi.py](market_data/kalshi.py), [market_data/history.py](market_data/history.py) and [market_data/price_history.py](market_data/price_history.py) |
| How are retail positions valued? | [reports/retail.py](reports/retail.py) reads the ledger and computes marks, market value, NAV and P&L. |
| Where do SAIX orders and simulated fills come from? | [strategies/saix.py](strategies/saix.py) sizes orders and runs the daily replay under the selected policy. |
| Where do the web pages, JSON responses and ZIP come from? | [web/views.py](web/views.py) renders HTML, [web/routes.py](web/routes.py) serves requests, and [web/export.py](web/export.py) writes the offline bundle. |
| Where is database setup? | [storage/postgres.py](storage/postgres.py) prepares PostgreSQL and [storage/migrations.py](storage/migrations.py) applies schema definitions. The SQLite workshop database remains at `workstation/etf_workshop.sqlite`. |
| Where are the hands-on exercises? | The [portfolio notebook](portfolios.ipynb) contains the portfolio exercise. |

Retail is a booked PostgreSQL portfolio. SAIX publishes its full-replication replay to the book. The cash-first replay remains available for comparison. Later workshop design notes below describe the original replay assumptions. See the [workstation README](../README.md) for the current reporting and booking workflow.

## USD/JPY research pricing configuration

The SQLite security master contains the study's FX pairs, listed funds and reference indices. Open the
`research_price_defaults` view to see one research close per instrument. The
`instrument_price_series` table lists all configured fields, secondary observations, units, source
calendar, research timing assumptions and vintage notes. For example, USD/JPY has an FMP daily close,
a FRED reference rate and a Bank of Japan Tokyo midpoint under the same instrument ID.
The FMP fund series use the study's dividend-adjusted endpoint. Portfolio accounting continues to
use its existing valuation marks. Dated observations and actual receipt times belong in history.

The seed database includes these definitions. To reapply them from the research inventory:

```sh
python3 -m workstation.market_data.research_pricing path/to/usdjpyInputs.csv
```

The importer uses the field-level series IDs and validates the provider and text vendor IDs. It
preserves adjusted-field fallbacks and recognizes the zero-padded J-Quants codes. Conflicting
existing definitions require review. Economic releases, rate series, positioning and calendars
stay in the source inventory for separate handling.

## Benchmark and pricing

Benchmark 1 begins at the September 30, 2026 close with 20 reference shares of each of its ten USD listings. On any session, multiply reference shares by the unadjusted close to obtain each constituent’s dollar contribution. Divide by the total basket value to obtain its current weight. The basket value is in dollars. Its return from inception is the basket value divided by its inception value minus one. This is a price-return series. A split requires a corresponding change to reference shares to maintain continuity. The current report assumes a fixed basket and does not process corporate actions.

The notebook and FMP loader share the workshop SQLite database. The price loader requests a date range once per ticker and checks every expected session, including early closes. Its calendar covers 2026 US equity exchange sessions. Prices are saved in a single transaction after validation. A missing observation or a conflict with a saved price stops the load. The FMP key stays in the existing local key file or the FMP_API_KEY environment variable.

From the repo root:

```sh
.venv/bin/python -m workstation.price_history 2026-09-30 2026-12-02
.venv/bin/python -m workstation.demo
```

Open [Benchmark 1](http://127.0.0.1:8791/benchmarks/benchmark-1). Change the date to inspect holdings of the **reference basket**. The matching [JSON route](http://127.0.0.1:8791/benchmarks/benchmark-1.json?date=2026-09-30) returns the source, session, member prices, weights, and basket value. A non-session or unpublished date returns HTTP 404. Write methods return 405.

The publisher copies the saved membership and validated closes to a dedicated local PostgreSQL database in one transaction. The HTTP service uses a SELECT-only role on the benchmark view. The server binds to loopback, and the database listens on a private Unix socket. The local launcher uses PostgreSQL binaries on your PATH or in the directory specified by PMS_TEST_PG_BIN. Install Python dependencies from the repository root. To refresh the running service after acquiring December 3 prices, use `.venv/bin/python -m workstation.demo --end 2026-12-03 --publish-only`. Press Ctrl+C in the serving terminal to stop HTTP. To stop the dedicated database, run `pg_ctl -D ".local-runtime/etf-reporting/cluster" -m fast -w stop`.

## Fund rules for the hands-on build

These rules describe the planned fund. The published benchmark view contains observed market prices and calculated index weights. It does not book fund events.

| Event | Accounting or decision rule |
| --- | --- |
| September 30 seed | SAIX ETF Portfolio, entity type Fund, entity ID 1001. Link Benchmark 1. Simultaneously receive $10 million in USD cash and issue 400,000 ETF shares. Initial NAV per share is $25. |
| October 1 opening load | Simulated start-of-day allocation valued at the September 30 closes. Buy the largest affordable equal whole-share count across the ten stocks. At the saved closes this is 7,470 shares each, $9,998,819.10 principal, $373.72 fees and $807.18 residual cash. |
| Daily close | Mark stocks and benchmark from the same session. Fund NAV equals holdings value plus cash less outstanding liabilities. Divide by ETF shares outstanding for NAV per share. Compare stock value as a fraction of fund NAV against its contemporaneous benchmark weight. |
| Trade proposal | Review on any capital event, an absolute stock-weight gap of at least 10 bp, or unreserved investment cash of at least 25 bp of NAV. Aim for 5 bp on corrections, subject to whole shares and available cash. Calculate whole-share buys and sells from target quantities minus existing quantities. A price move shared by fund and index can require zero trades. |
| Timing | After the daily close, determine the proposed orders using the information available then. Simulate later rebalances at the next trading session’s close. The final session can have pending orders. Cash and fees must be affordable at execution. At simulated execution, process sells first and reduce the lowest-priority buys until the basket and fees fit the buying power allowed by the paper account. Record any unfilled quantity. Use the decision-time priority and instrument ID to break ties. |
| November subscription | November 1 is Sunday. Process the requested $1 million cash creation at the November 2 close, at pre-flow NAV per share. Workshop convention is to issue whole ETF shares and return the cash remainder. Confirm that issuance alone preserves NAV per share. Use the November 2 signal for November 3 closing fills. |
| November redemption | Cancel 10,000 ETF shares at the November 18 pre-flow closing NAV and recognize the cash payable. Sell the required stock at the November 19 close and pay once proceeds settle. Model settlement explicitly in the simulator. |
| Trading costs | Simulation uses $0.005 per stock share, $1 minimum and 1% notional cap per order. SEC fee on sales is $20.60 per million of proceeds. CAT is $0.000003 per share on both sides. FINRA TAF is zero during the Q4 2026 holiday. Round daily aggregates for each fee type to cents. Modeled fills assume zero extra slippage. |
| Reconciliation | Opening cash plus net subscriptions plus sale proceeds minus purchases and fees equals ending cash before other cash events. Positions roll forward by signed fills. Record only one instance of each fund event on a rerun. Fund return comes from per-share NAV and distributions. Decide dividend and split handling before interpreting realized tracking error. |

Market data and fee references: [FMP endpoint](https://site.financialmodelingprep.com/developer/docs/stable/historical-price-eod-non-split-adjusted), [NYSE calendar](https://www.nyse.com/trade/hours-calendars), [IBKR commissions](https://www.interactivebrokers.com/en/pricing/commissions-stocks.php), [SEC fee advisory](https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2), [FINRA Q4 fee filing](https://www.sec.gov/files/rules/sro/finra/2026/34-106409.pdf).

## Multi-asset workstation implementation design

These decisions define the build. The existing local benchmark report is described above.

| Component | Behavior |
| --- | --- |
| Booking | Manual entry and replay import share one Python booking function. One durable booking ID groups a fill and its cash entries in one PostgreSQL commit. A unique source, source-account and external fill ID prevents duplicate imports. Non-trading cash events have their own booking IDs. |
| Positions and lots | Aggregate by portfolio, account, sleeve and instrument ID. Match FIFO within that key with deterministic execution ordering. Close opposite lots before opening any residual. Retain the lot-to-fill matches. |
| Event contracts | One internal instrument per Kalshi binary market ticker. Preserve series and event IDs for grouping. Retain the native execution, signed YES-equivalent quantity and price basis. Report held YES or NO quantity and its marked value. Reconcile cash and collateral at the account level across sleeves. |
| Market data | The planned read-only Kalshi adapter resolves market terms, retrieves historical and current prices, and ingests resolution and payout. Record mark basis, observation time and source. A missing mark leaves a visible position and an incomplete valuation. |
| Interest | Version the prediction-market program by account and effective date. Use available cash and last-trade position values at the program cutoff. Accrue provisionally by component, validate monthly account eligibility, reconcile the account total and clear the receivable on payment. Perpetuals have separate programs. |
| Daily history | Store immutable, revisioned PostgreSQL snapshot runs by portfolio and cutoff, with child holding and cash rows. Preserve effective and recorded times, input watermark, mark IDs and valuation policy. Rebuild affected dates on a backdated booking. |
| SAIX experiment | Compare a whole-share full-replication proposal with a cash-first proposal using the same flows, prices and fees. The review triggers are 10 bp absolute active weight, 25 bp available cash relative to NAV, or a capital event. Target a 5 bp band on corrections and flag infeasible targets. Model a paper redemption of 10,000 ETF shares at the November 18 pre-flow closing NAV, with November 19 closing sales and payout after settlement. |
| Release | Publish Positions, Activity and Exceptions behind a reviewer URL. Provide a one-command seeded local launch. The interactive demo should let each visitor book a paper fill in an isolated book and inspect its effects. |

In the first parallel work wave, the event-portfolio research assignment starts with a proposed portfolio, identifies material risks, then evaluates candidate event contracts against explicit scenarios with and without a hedge sleeve. Portfolio relationships are expressed through sleeves and report filters.

Venue references include [Kalshi market sides](https://help.kalshi.com/en/articles/13823806-buying-yes-vs-selling-no), [order-book representation](https://docs.kalshi.com/getting_started/orderbook_responses) and [interest terms](https://help.kalshi.com/en/articles/13823847-apy-on-kalshi).

## Parallel build and acceptance

Build the workstation as modules in one Python application with one PostgreSQL writer for booking. Use the existing ETF workshop as the starting point. Reuse its tested benchmark calculations and keep the notebook input database available as a reproducible seed. A fresh runtime should rebuild from migrations and demo inputs.

1. The integration owner publishes the first migration, the fill and capital-event inputs, the mark and settlement records, and one equity and one binary-contract example with expected cash and positions. This owner also coordinates schema changes and the HTML/JSON report contracts.
2. Start three workstreams together. The accounting agent implements booking, cash entries, FIFO and revisioned snapshots. The SAIX agent implements capital events, proposals and simulated fills against the agreed inputs. The event-portfolio researcher selects exposures and historically eligible markets with timestamped evidence, proposes quantities and fees, and supplies a fixture and hedge scenarios for review. The integration owner builds provider adapters and the durable pricing-job path. Research can start while interfaces are being prepared.
3. For an unseen instrument with sufficient verified identity and booking terms, write its reference row, fill, cash effects and a pricing request in the same transaction. If identity or payout terms are ambiguous, retain the import in a visible unresolved queue. Workers claim committed jobs, retry temporary failures, deduplicate marks and schedule price refreshes by instrument. A completed mark makes the affected book eligible for revaluation. Record pending work durably so a process restart can resume it.
4. Integrate the two examples through the real PostgreSQL booking path before bulk replay. Then publish Positions, Activity and Exceptions from common reporting queries, run the approved demo inputs, verify a clean one-command launch and provision the reviewer URL. Isolate any visitor paper trades from the reference books.
5. Accept on a reconciled equity fill and a reconciled binary fill. Replay identical inputs twice. Verify one economic booking per fill, one set of cash movements, FIFO partial closure, retained quantity during a price outage, correct NAV after mark recovery, redemption settlement and a revised snapshot after backdating.

The optional factor experiment exports point-in-time security betas, residual-risk estimates, factor covariance, units, model version and availability dates. Use lagged information for decisions and the current benchmark membership for exposure aggregation. Test a restricted-constituent subscription against both existing SAIX policies, comparing cost, residual exposures and subsequent tracking error. Keep experimental proposals separate from the reference fund's booked replay.

## Run the retail book and SAIX replay

From the repository root in the workshop environment, run:

```sh
.venv/bin/python -m workstation
```

Open the [retail paper portfolio](http://127.0.0.1:8792/retail) or the [SAIX replay](http://127.0.0.1:8792/saix). Both have JSON links. The retail screen reads the funded PostgreSQL book, shows the position and cash effects of each simulated ticket, and values open contracts at the closing midpoint, with a last-trade fallback. Missing closing marks leave NAV pending. The viewer reads through the reporting role.

The retail fixture uses the two December 9 screenshot quotes, 100 contracts per leg, and an opening cash deposit of $5,000. The simulator rounds each modeled taker fee up to whole cents. The first import creates verified binary instruments in the workshop security master and commits the market references, paper fills and pricing requests to PostgreSQL. Public Kalshi daily data is fetched after the booking commits. Raw responses are parsed into versioned bars. Reruns retry failed requests. The cutoff is the next New York midnight. To refresh through another completed session run `.venv/bin/python -m workstation.retail --through YYYY-MM-DD`. Ongoing refresh currently requires running that command. The program supports the scoped two-market example and fully funded binary fills. Automatic cross-sleeve allocation, settlement ingestion, interest and backdated rebuilds are future work.

The SAIX page previews simulated fills, fund events, fees and cash under the two policies. The replay reads the local FMP workshop data and doesn't post trades to PostgreSQL. Import one selected strategy run through a future equity booking adapter. The institutional [Treasury hedge research](research/tlt_cpi_hedge.md) and its [fixture](research/tlt_cpi_hedge_proposal.json) are proposals for review.

Export the booked retail view as a standalone HTML file or verify the two workstreams:

```sh
.venv/bin/python -m workstation --export-html retail-paper-portfolio.html
.venv/bin/python -m workstation --export-demo paper-portfolio-demo.zip
.venv/bin/python -m workstation.retail_acceptance
.venv/bin/python -m unittest workstation.saix_replay_test
```

The acceptance check uses the initial demo dates, a temporary copy of the instrument catalog and a rolled-back PostgreSQL transaction. It exercises an interrupted price load and a repeated import. The standalone HTML opens without a server. Starting the local application requires the workshop seed, PostgreSQL binaries and Python environment described above.

## Review the SQLite data before migration

Open `workstation/etf_workshop.sqlite` in a SQLite viewer. The `price_coverage` view has one
row per instrument. Its local counts and dates describe the portable seed; private coverage
describes the refreshed vendor store.
Research field counts describe configured vendor fields. A blank research default is expected for
SAIX stocks, which use benchmark closes. The Kalshi status points to the PostgreSQL bar store.
Two providers quoting the same security on one date count as two observations and one session.
First and last dates alone cannot establish that every session in between is present.

| Follow this instrument | Open these tables or views | What to check |
| --- | --- | --- |
| ABNB | `security_master_directory` → `price_coverage` → `closing_prices` → `benchmark_weights` | Use instrument ID 1 for the price rows and ticker ABNB for the weight. At inception, 20 reference shares × $160.65 = $3,213, or about 12.00% of the basket. |
| USD/JPY | `price_coverage` → `instrument_price_series` | Filter on instrument ID 11. Compare FMP's default close with the BOJ Tokyo midpoint and FRED reference rate. Read the field, units and availability rule for each. |
| Kalshi contracts | `price_coverage` → PostgreSQL `paper_market.latest_daily_bars` | Match IDs 12 and 13 to the same market tickers in `paper_market.instrument`. SQLite close counts exclude those bars. |

To inspect coverage in a SQL editor:

```sql
SELECT symbol, coverage_status, sqlite_sessions, sqlite_first_session, sqlite_last_session,
       research_default_series
FROM price_coverage
ORDER BY instrument_id;
```

## View and refresh daily price data

Open `.local-runtime/market-data/daily_price_data.sqlite` and select `daily_price_data`.
Filter by symbol and date. `AS_TRADED` open is the simulated execution price; `AS_TRADED` close
is the end-of-day mark for listed securities. Research returns use `ADJUSTED` equity/fund bars.
FX pairs use `FX_SPOT`; published indices use `PRICE_INDEX`. Unavailable vendor fields are null.
`daily_price_returns` derives open-to-close and close-to-prior-close returns within each source
and basis. Raw close returns across an ex-dividend date or split require the corporate-action
ledger to interpret portfolio P&L.

A row represents the latest completed-session observation for one instrument, source and price
basis. It records the endpoint and retrieval time. The FMP loader maps both adjusted and unadjusted
endpoint-specific field aliases into OHLC. For J-Quants it maps O/H/L/C; FRED supplies a level
only. Prices cover the research inputs from October 22, 2020 and the paper books from September 30,
2026, subject to source coverage. The full store is local and Git-ignored.

From the repository root, set the end dates to completed native sessions:

```sh
python3 -m workstation.market_data.daily_prices --through-us 2026-12-09 --through-japan 2026-12-10
```

Supply one or more symbol arguments to refresh just those instruments. The loader updates verified
overlapping observations in place and publishes `daily_price_coverage` metadata to the portable
workshop catalog. Open that table for coverage by instrument and basis, or `price_coverage` for
one row per instrument. The catalog's own `daily_price_data` contains the existing portable SAIX
seed dates. `closing_prices` is a compatibility view for existing workshop readers. Research-only
captures live separately under `workstation/research/.local-runtime/`.
