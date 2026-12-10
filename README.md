# Paper portfolio workstation

A local Python workstation for booking simulated trades, inspecting positions and cash, and replaying an index-tracking ETF against its benchmark.

## Run locally

Use Python 3.11 or later and a local PostgreSQL installation with `initdb`, `pg_ctl`, and `postgres` available. The demo creates its own cluster under `.local-runtime/`. Run these commands from the repo root.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-runtime.txt
.venv/bin/python -m workstation
```

If PostgreSQL tools are outside your PATH, set `PMS_TEST_PG_BIN` to their directory. The server binds to loopback. The initial retail history import uses Kalshi’s public API. If pricing is unavailable, the booked positions and cash remain visible and the next launch retries. The SAIX replay uses the included SQLite seed and needs no API key.

| View | What you can inspect |
| --- | --- |
| [Retail](http://127.0.0.1:8792/retail) | A USD 5,000 funded paper account, its two event-contract fills, fees, closing marks and NAV |
| [SAIX full replication](http://127.0.0.1:8792/saix?policy=full-replication) | A ten-stock ETF replay with a subscription and redemption |
| [SAIX cash first](http://127.0.0.1:8792/saix?policy=cash-first) | An alternative rebalance policy applied to the same fund events |
| [Benchmark 1](http://127.0.0.1:8792/benchmarks/benchmark-1) | The reference basket, member weights and daily closes |

Retail fills and cash entries are persisted in PostgreSQL. The two SAIX policies are comparison simulations. Each view links to its JSON response. Press Ctrl+C to close the web server. To stop its database, use `pg_ctl -D ".local-runtime/etf-reporting/cluster" -m fast -w stop`.

## Verify and export

```sh
.venv/bin/python -m unittest workstation.saix_replay_test
.venv/bin/python -m workstation.retail_acceptance
.venv/bin/python -m workstation --export-demo paper-portfolio-demo.zip
```

Unzip the export and open `index.html` to view all three portfolio reports offline. See the [code map and portfolio rules](workstation/README.md) and the [learning notebooks](workstation/notebooks/). The notebooks additionally use pandas, NumPy, SciPy and a Jupyter kernel.
