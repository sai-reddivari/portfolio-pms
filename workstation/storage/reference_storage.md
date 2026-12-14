# Reference data in the local warehouse

The security master, dashboard history, pricing rules and corporate-action reports read from the PostgreSQL schema `paper_ref`. A security keeps its integer instrument ID when an observation moves between the acquisition store, the trade ledger and the report. Portfolio valuation continues to use the policy and data recorded by the individual booking and replay workflows.

## Publish an acquisition

After updating the local workshop master, price capture or distribution history, publish the completed acquisition with:

```sh
.venv/bin/python -m workstation.storage.reference_sync
```

The portfolio database must already have the booking and Kalshi schemas. The routine reads the workshop catalog, its portable seed bars and any private local captures present. Incremental writes retain newer price timestamps. The whole update commits in one PostgreSQL transaction. Market data providers still acquire into local SQLite files. These files serve as acquisition inputs and an offline workshop seed. A provider refresh becomes visible in PostgreSQL after publication. Fresh PostgreSQL Kalshi instrument metadata and daily quote revisions are visible directly through the master and resolved-mark views. Readers need only the PostgreSQL database.

## Tables and readers

| Relation | Contents |
| --- | --- |
| `paper_ref.security_master` | Instrument ID, name, provider symbol, subtype and type, source, currency pair, exchange and setup method. Also includes newly discovered Kalshi instruments. |
| `paper_ref.instrument_price_series` | Field-level research configuration, including vendor column, native calendar, units, role and availability rule. |
| `paper_ref.pricing_rule` | A purpose, field and basis for each subtype, with a currency-specific rule taking precedence over the wildcard. Each subtype maps to one instrument type. |
| `paper_ref.daily_price_data` | Listed instrument, FX and index observations with source, field units, endpoint and acquisition timestamp. Benchmark seed closes fill otherwise missing as-traded observations. |
| `paper_ref.resolved_price` | One observation per instrument and date with native OHLCV, adjusted OHLC, Kalshi quote and last-trade fields as applicable. An empty native close remains empty even when adjusted prices exist. Kalshi dates use the New York session that ended at the bar cutoff. |
| `paper_ref.corporate_action`, `paper_ref.action_coverage` | Provider event and latest verified acquisition ranges, including ranges with zero corporate actions. |
| `paper_ref.action_entitlement` | Dated EX and PAY amounts and holding quantity per action, account and sleeve, aggregated from the booked phases. |

The HTML and JSON expose the same reports at `/securities`, `/prices`, `/pricing-rules` and `/corporate-actions`. Append `.json` to a route for structured data. A price window contains at most 30 calendar dates and identifies missing observations. Corporate-action entitlement totals reflect the selected cutoff, including cash still due. Run the report regressions with `.venv/bin/python -m unittest workstation.reports.reference_test`.
