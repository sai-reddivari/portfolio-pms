# Institutional Multi-Strategy opening mandate

**Paper inception: October 1, 2026.** One USD account receives $10 million for three sleeves. The 27 target lines are discretionary model allocations chosen for a historical simulation. The chosen weights use no subsequent returns, realized economic releases or contract settlement outcomes. They are an illustrative reconstruction, with no claim that these orders were submitted in 2026.

| Sleeve | Share of opening capital | Budget | Construction |
| --- | ---: | ---: | --- |
| Global Macro | 40% | $4,000,000 | 12 listed instruments spanning foreign equities, nominal and inflation-linked sovereign bonds, emerging-market dollar debt and gold |
| US Equities | 35% | $3,500,000 | Eight US stocks across technology, banking, consumer, energy, health care, industrials and utilities |
| US Fixed Income | 25% | $2,500,000 | 70% of this sleeve in corporate bond ETFs, 10% in investment-grade floating-rate notes, 10% in US Treasuries and 10% in US municipals |

The target file supplies each symbol, fund or company name, instrument subtype, weight **within its sleeve**, sleeve weight and economic exposure label. The opening dollar target equals account capital × sleeve weight × instrument weight. TLT has 16% of Global Macro, or 6.4% of the portfolio ($640,000). Each sleeve's weights sum to 100%. A single funded account supports all sleeves; the three budgets are allocations of that same capital. [Opening targets](targets.csv)

## Portfolio construction

Global Macro holds TLT for US long-duration exposure and TIP for exposure to US inflation-linked Treasuries. IGOV adds developed non-US government bonds with foreign-currency exposure; EMB holds US dollar-denominated emerging-market debt. A higher US real yield can hurt TIP as well as nominal Treasuries. Buying an inflation-linked bond fund therefore provides a different payoff from buying an event contract with a stated CPI strike. [TLT](https://www.ishares.com/us/products/239454/ishares-20-year-treasury-bond-etf) · [TIP](https://www.ishares.com/us/products/239467/ishares-tips-bond-etf) · [IGOV](https://www.ishares.com/us/products/239830/ishares-international-treasury-bond-etf-igov) · [EMB](https://www.ishares.com/us/products/239572/ishares-j-p-morgan-usd-emerging-markets-bond-etf)

Global Macro also owns six country ETFs (Japan, Germany, United Kingdom, Canada, Australia and Mexico), a broad emerging-markets ETF and GLD. EWW deliberately adds Mexico exposure on top of any Mexico allocation within EEM. All securities settle in USD. A portfolio-level FX attribution would need dated fund currency holdings or an estimated currency sensitivity. Reporting EWJ's full market value as yen delta would overstate what we know. GLD contributes a separate gold allocation. [EWJ](https://www.ishares.com/us/products/239665/ishares-msci-japan-etf) · [GLD](https://www.spdrgoldshares.com/usa/gld/)

US Equities allocates 17% to MSFT, 15% to JPM, 14% to AMZN, 12% to XOM, 11% each to UNH and CAT, and 10% each to PG and NEE. The mix gives the PM simultaneous cyclical and defensive exposures. The entire opening book is long and fully funded, so subsequent sales can exercise FIFO, partial closures and realized P&L without a stock-borrow assumption.

US Fixed Income allocates 25% to LQD, 20% to VCIT, 15% to VCSH and 10% to HYG, making corporate debt central to the sleeve. FLOT provides a floating-rate component alongside fixed-rate corporate debt. IEF adds intermediate Treasury duration, and MUB adds municipal credit. The holdings are shares of listed funds: fixed-income economic exposure, share-denominated positions, and cash distributions when entitled. Some USD credit issuers can be domiciled abroad. [VCIT](https://advisors.vanguard.com/investments/products/vcit/vanguard-intermediate-term-corporate-bond-etf.html) · [FLOT](https://www.ishares.com/us/products/239534/ishares-floating-rate-bond-etf-flot) · [MUB](https://www.ishares.com/us/products/239766/MUB)

At target weights, direct stock and equity-ETF exposure is **54.2%** of total capital, bond ETF exposure is **41.0%**, and gold is **4.8%**. These are first-level market-value classifications before rounding, fees and residual cash. DV01, spread duration and constituent or currency exposure require additional dated inputs.

## Opening trade and valuation conventions

Assign the sleeve on every fill and retain the batch ID, instrument ID, paper execution time, quantity, fee and unadjusted opening price. Use the US listing's October 1 as-traded open for simulated execution. Size whole-share orders using September 30 as-traded closes, after reserving 1% of each sleeve's budget. At execution, use a $0.005/share commission with a $1 minimum and a 1% notional cap, rounded to cents. The batch must fit available cash including fees. The October 1 close is the first end-of-day valuation. Present the target weight alongside the actual funded weight so the PM can explain cash and rounding. A bar's opening print is a paper execution assumption; the public bar by itself provides no fill-size or queue evidence.

The fund's initial cash contribution is an external flow. First-day investment P&L includes the move from actual simulated fills to the close and fees. Subsequent sessions include positions carried into the day, later fills, cash receivables from distributions, and properly adjusted lot quantities after splits. Someone buying at the open on an ordinary ex-dividend date generally misses that distribution. An ETF's underlying bond coupons flow through its own portfolio; the PMS books the listed ETF's distributions once. Use gross and net position market values as the first exposure report, and reconcile the combined sleeves to account cash and NAV.

## Event-hedge research follows opening positions

Start from the actual positions on a nominated decision date. Aggregate their market values by sleeve and risk driver, then write down a portfolio loss scenario and a counterexample before selecting a contract. The prior TLT exercise below provides a useful template for payoff calculations, liquidity checks, loss attribution and a failed hedge. Its January 2026 contract settled before this portfolio opened. [Prior TLT/CPI research](tlt_cpi_hedge.md)

| Candidate scenario | Exposures to examine first | How the hedge can fail |
| --- | --- | --- |
| Hotter-than-expected US CPI and rising yields | TLT, TIP, IEF, LQD and rate-sensitive equities such as NEE | Long rates or credit spreads can rise when the specific CPI threshold fails. |
| US growth shock and wider credit spreads | HYG, LQD, JPM, CAT and the global equity sleeve | Credit may reprice before a contract's measurement window, or equities may rally on policy easing. |
| US dollar strength or overseas policy surprise | EWJ, IGOV and the other foreign-equity funds | The contract may pay on a policy decision while the local currency, local assets and the USD-priced ETF move in different directions. |

At decision time, identify a then-trading market, exact settlement language, cutoff, timestamped buy-side ask and available size. Record the hedge budget and the covered sleeve group. Model positive and negative settlement, fees and carry alongside the same underlying position shocks. If an executable contract does not plausibly reduce the identified loss at the proposed size and price, record a pass. Future hedges can be tagged to a strategy and grouped in reports across the whole account.
