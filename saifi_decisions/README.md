# Review Multi-Strategy hedges without giving the research process order authority

The local review compares one new contract at a time with the reconciled portfolio. The investor chooses a quantity and must confirm a paper purchase separately. A missing or older closing book can still support a dated scenario. Only the current New York closing book can support an approval. The public export contains neither private data access nor an approval form.

## Open the local services

Run from the repository root with the workstation Python environment and a prepared private PostgreSQL cluster. These steps assume populated paper accounts and independent backups. The legacy automatic trial has separate limits.

- Review the saved examples at http://127.0.0.1:8918/insights.html#research using saifi_review/preview.py.
- Open the private service at http://127.0.0.1:8921/. Use a trusted single-user machine. Do not forward the port. To restart it, run the following from the project root.

```sh
.venv/bin/python -B -m saifi_decisions.server
```

After both the fund and desk databases are initialized, the setup command is `.venv/bin/python -B -m saifi_decisions.store`. It adds the same check_order function and immutable journal format to the two paper databases. Desk orders retain allocation-specific lineage. Investor approvals and hedge receipts use distinct references tied to the original research slot and candidate number. The checks share size and price constraints. Each adapter retains its own native cash, settlement and instrument rules. This does not merge the two matching or accounting paths.

## Research and mandate checks

An optional local schedule runs at 09:15, 12:15 and 15:15 Chicago time on the original workstation. This repository installs no background tasks. Each scheduled run uses `python -m saifi_decisions.review scheduled`. A separate reviewer can supply one note on standard input to `python -m saifi_decisions.review note`. A manual review uses `python -m saifi_decisions.review review` and never submits an order. The private page reads the last 30 runs. The journal keeps prior ones. The research service does not operate the daily closing worker. A missing close, failed reconciliation or unavailable data can prevent trading.

The source for targets.csv is the workstation research allocation file. Version multi-1 uses invested core values for the 40/35/25 targets. Check single-name limits and the 65% corporate basket within each sleeve. Limits trigger a review only. The approach distinguishes drift from a new risk decision, informed by the September 9, 2026 SWIB board packet, pages 58 and 63-64. The actual thresholds are SaiFi design choices. Grouped market values do not measure statistical factor sensitivity.

Three policies use the same available depth, annual spending, open premium, cash and targeted loss. These are separate tests of one new purchase. They do not simulate three independent running funds. The conservative case limits reviewed buys. Overlap, an unverified settlement rule, a price change or a missing current close blocks execution. Only reviewed WTI, Brent and gold NO contracts can advance. Approval requires a new quote, the same position snapshot, the approved quantity, the same price, sufficient depth and same-sleeve funding. Settlement runs through the existing workstation process. The attribution view links an approved booking with its final payout net of entry cost. A rejected scenario never contributes to booked results.

## Regression checks

The local integration test uses only the restored saifi_control_test_v1 database and a temporary copy of the instrument master. It rolls back synthetic research, approvals and fills. The existing workstation registry tests require a separate blank scratch database. Run the integration test from the project root after setting PYTHONPATH as above.

```sh
.venv/bin/python -B -m unittest saifi_decisions.test_view saifi_decisions.test_flow workstation.accounting.desk_test workstation.strategies.overlay_review_test workstation.accounting.overlay_settlement_test workstation.strategies.core_pm_test
```

Never publish the local database backups, research evidence or this private service in the static release.
