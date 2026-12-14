# CPI event hedge for the institutional portfolio

**Paper proposal for review, with zero fills booked.** A long November CPI YES contract would pay if headline monthly inflation cleared a specific threshold. That payment could offset some duration and equity losses across all three sleeves. A one-cent contract sounds cheap, but 1,000 contracts cover only 1.05% of the portfolio loss in the stress below. This is a small tactical overlay. Broad protection would require a different size or instrument.

## Exposure at the December 9, 2026 close

The 27 closing positions have $9,778,889.17 of market value. Cash of $159,951.85 and unpaid distributions of $9,116.50 bring fund NAV to $9,947,957.52. Reproduce the positions with the institutional report, then multiply each position’s signed market value by its assumed return and sum by sleeve. Cash and receivables are flat in this one-session exercise. The shocks are illustrative PM assumptions. They imply neither a forecast nor a historical correlation. [Dated positions and balances](http://127.0.0.1:8793/institutional?date=2026-12-09)

| Sleeve | Closing market value | Assumed one-session move | Stress P&L |
| --- | ---: | --- | ---: |
| Global Macro | $3,894,380.98 | TLT −2%, TIP/IGOV/EMB −0.75%, GLD flat, all seven country and regional equity ETFs −1% | −$38,769.19 |
| US Equities | $3,388,400.28 | All eight stocks −1% | −$33,884.00 |
| US Fixed Income | $2,496,107.91 | HYG −1.5%, VCSH −0.25%, FLOT −0.10%, LQD/VCIT/IEF/MUB −1% | −$21,177.08 |
| **Fund** | **$9,778,889.17** | **0.94% of fund NAV lost** | **−$93,830.28** |

Total uses unrounded position results. TLT alone contributes $13,207.92 of the loss, leaving most of the stress elsewhere in the book.

## Proposed paper ticket and price evidence

Buy up to **1,000 YES** in **KXCPI-26NOV-T0.3**, at a limit of **$0.01 per contract**, in a separately attributed institutional hedge sleeve. November 2026 CPI must rise by **more than 0.3%**, at single-decimal precision. A 0.3% print settles NO. The market was open during the December 9 observation and was scheduled to close December 10 at 8:29 a.m. New York time. The BLS release was scheduled a minute later. [Venue market rules](https://external-api.kalshi.com/trade-api/v2/markets/KXCPI-26NOV-T0.3) · [BLS December release calendar](https://www.bls.gov/schedule/2026/12_sched.htm)

On December 9 the hourly candle ending **5:00 p.m. New York time** reported a one-cent closing YES ask and zero volume. At **7:54:30 p.m. New York time** two prints at one cent totaled 1,870.38 contracts. Separately, at **2:56 a.m. New York time on December 10**, visible NO bids at $0.99 totaled 5,299.83 contracts, implying a one-cent YES ask at that instant. These are three separate observations. Only the last measures displayed size, and even that size can be withdrawn before a paper order reaches it. Model the 1,000 as a conditional execution scenario, ignore unfilled quantity and cancel before the release. [Historical hourly quotes](https://external-api.kalshi.com/trade-api/v2/series/KXCPI/markets/KXCPI-26NOV-T0.3/candlesticks?start_ts=1796821200&end_ts=1796878799&period_interval=60) · [Historical prints](https://external-api.kalshi.com/trade-api/v2/markets/trades?ticker=KXCPI-26NOV-T0.3&min_ts=1796792400&max_ts=1796878799&limit=3) · [Venue order book, changes live](https://external-api.kalshi.com/trade-api/v2/markets/KXCPI-26NOV-T0.3/orderbook?depth=1)

A full 1,000-contract fill uses $10 premium. Under the series’ unit fee multiplier, a single taker fill costs $0.70 using 7% × 1,000 × $0.01 × $0.99 rounded up to the cent. Total cash at risk is $10.70. Multiple executions can change fee rounding. Hold to settlement and assume ordinary $1 YES or $0 NO payouts. [Series fee type and multiplier](https://external-api.kalshi.com/trade-api/v2/series/KXCPI) · [Kalshi fee schedule](https://kalshi.com/fee-schedule)

| Settlement and book behavior | Underlying P&L | Net hedge P&L | Combined P&L |
| --- | ---: | ---: | ---: |
| CPI > 0.3%, stressed holdings | −$93,830.28 | +$989.30 | −$92,840.98 |
| CPI ≤ 0.3%, same holdings stress | −$93,830.28 | −$10.70 | −$93,840.98 |
| CPI ≤ 0.3%, holdings flat | $0.00 | −$10.70 | −$10.70 |

The second row is the important failure case. A credit-spread selloff or a rise in real yields can hurt the holdings even if CPI misses the strike. The contract pays on a published statistic. Its value as a hedge depends on what caused the fund to lose money. If the PM approves a future ticket, compare the whole fund with and without its hedge sleeve and retain the timestamped quote, depth and fee calculation with that proposal.
