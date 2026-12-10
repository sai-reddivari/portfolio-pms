# A Treasury ETF sleeve hedges the CPI release

**Research proposal for approval.** The sleeve, its holdings and every fill below are hypothetical. Market identifiers, dated closes, exchange quote/trade observations and the official result are historical. This is a separate USD portfolio from SAIX and from the retail Lutnick tickets. The fixture has no position or cash effect.

## Portfolio decision

A small USD mandate enters January 12, 2026 holding 1,000 TLT shares and $12,330 cash. TLT’s $87.67 closing price implies $87,670 of long-duration Treasury exposure and a $100,000 opening NAV. Measure P&L from this mark; no acquisition cost or lifetime P&L is asserted. An inflation surprise could push long yields higher and TLT lower. Long-end term premium, real yields, growth and other news also move the ETF. [iShares product description](https://www.ishares.com/us/products/239454/ishares-20-year-treasury-bond-etf) · [SEC-filed January 12 price cross-check](https://www.sec.gov/Archives/edgar/data/1114446/000183988226001925/ubs_424b2-01092.htm)

At 4:02 p.m. Eastern on January 12, the PM chooses the December monthly CPI threshold above 0.3%, with a maximum 25 basis points of NAV ($250) at risk and 500 contracts. Buy YES at up to $0.43. Cancel any unfilled balance at 7:30 a.m. Eastern January 13, one hour before the scheduled CPI publication. Research chooses this rule retrospectively; the replay consumes only then-available inputs at each step. At decision time Kalshi's historical minute bar closed at a YES bid of $0.40 and ask of $0.43. Display the midpoint only with its valuation convention; buying uses the ask or the paper fill rule below. [Timestamped exchange quote](https://api.elections.kalshi.com/trade-api/v2/historical/markets/KXCPI-25DEC-T0.3/candlesticks?start_ts=1768251660&end_ts=1768251780&period_interval=1)

**Why this strike?** The adjacent YES above 0.2% cost $0.76 ask ($0.70 bid) at the same time. The lower strike covers a broader event but leaves at most $0.24 per contract above premium before fees. The $0.43 ask on the higher strike leaves $0.57 when the event occurs. The two contracts have distinct IDs and mutually compatible outcomes. Approve one strike before replay; showing both is a sensitivity comparison. [Alternative quote](https://api.elections.kalshi.com/trade-api/v2/historical/markets/KXCPI-25DEC-T0.2/candlesticks?start_ts=1768251660&end_ts=1768251780&period_interval=1)

## Replay evidence and limits

The fixture includes one deterministic conservative volume cap per subsequent public print. Allocate at most 10% of each qualifying non-block YES-taker print, rounded down to whole contracts, until 500 or the time limit. Actual matching priority and order book depth are unknown. The historical tape belongs to other participants; every simulated fill is marked as such. The 10 resulting child fills total 394 contracts. Cancel 106. Aggregate premium is $162.22. Estimated taker fees are $6.72, using the published quadratic model at a 1× multiplier, rounded up per child fill to cents. The January 2026 customer fee schedule and any intermediary surcharge are unverified; this is a simulation parameter. Assume no additional settlement fee. [Historical prints](https://api.elections.kalshi.com/trade-api/v2/historical/trades?ticker=KXCPI-25DEC-T0.3&min_ts=1768251720&max_ts=1768307400&limit=1000) · [Series fee metadata](https://api.elections.kalshi.com/trade-api/v2/series/KXCPI) · [Kalshi fee schedule](https://kalshi.com/fee-schedule)

Trading closed at 8:29 a.m. Eastern January 13. At 8:30 BLS reported +0.3%. Equality fails the strict greater-than test. Kalshi recorded NO and official settlement at 11:48:15 a.m. Eastern. The 394 YES contracts expire for $0. Book zero cash settlement and remove the open contracts. Terminal equity marking uses January 13's $87.82 unadjusted close. The provider's chart has no distribution or split event in this holding interval. [BLS release](https://www.bls.gov/news.release/archives/cpi_01132026.htm) · [Official market result and settlement timestamp](https://api.elections.kalshi.com/trade-api/v2/historical/markets/KXCPI-25DEC-T0.3) · [TLT market closes](https://query1.finance.yahoo.com/v8/finance/chart/TLT?period1=1768176000&period2=1768435200&interval=1d&events=div%2Csplits)

| Scenario at common valuation cutoff | TLT P&L | Binary net P&L | Combined |
| --- | ---: | ---: | ---: |
| Historical marks and result, TLT rises $0.15; CPI equals strike | +$150.00 | −$168.94 | −$18.94 |
| Stress: TLT loses 1.0%, CPI above strike | −$876.70 | +$225.06 | −$651.64 |
| Basis-risk stress: TLT loses 1.0%, CPI equals or falls below strike | −$876.70 | −$168.94 | −$1,045.64 |

The hedge covers about 25.7% of the illustrated $876.70 loss when it pays. The $1 unit payout caps the gain even if TLT plunges. The historical unhedged NAV was $100,150.00; modeled ending cash $12,161.06 plus $87,820.00 ETF value gives $99,981.06. These single observations do not estimate hedge effectiveness or forecast performance.

## Integration boundary

The JSON proposal is for internal review. Use its timestamps, partial fills, taker fees, strict strike and terminal cash to test the shared ledger in a new portfolio. A confirmed order must record the decision before fills, cap cumulative premium plus fees, enforce the cutoff, and protect one execution/settlement ID per event on replay. Display TLT’s USD market value and the contract's cash-at-risk and conditional payout separately. Do not sum binary payout as long-bond notional. Omit post-decision observations, official results and final NAV from as-of responses before their respective times. Mark the binary at a sourced quote or show an unavailable/stale mark prior to settlement. Cite and regenerate sourced data locally or use clearly labeled generated fixtures for a public download until redistribution permissions for the market data are confirmed.

[Proposed research fixture](./tlt_cpi_hedge_proposal.json)
