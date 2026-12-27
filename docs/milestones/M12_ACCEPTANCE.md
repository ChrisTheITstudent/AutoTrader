# M12 acceptance review

## Decision for synthetic offline multi-market comparison

**M12 closes only after Chris approves the reviewed closing commit and
it merges.** The [owner protocol](../../CONTRIBUTING.md) applies.
This decision covers the invented cost and availability comparisons
in [Profit lab](../USER_GUIDE.md#compare-markets) across crypto, US
and ASX shares, an exchange-traded fund, foreign exchange and a commodity.
No real prices, providers, executable instruments, signal or continuous
service are added. M13 has not started.

## Owner checks

Choose **Profit lab**, **Compare markets**, **Opening** and **ASX
share**. The $30.03 outlay leaves $19.97 in the illustration. The cost
exceeds the remaining-cash exposure cap and the stressed loss of
$0.36969 exceeds the initial $0.25 allowance. No cash changes hands.
Try **US share**, **Later session** and **FX delay**. The USD example
loses its estimate while the separate USDT conversion remains usable.
The [guide and screenshots](../USER_GUIDE.md#compare-markets) cover
both cases. No private data or Windows command is needed for the decision.

## Sprint evidence

| Work | Verified result | Boundary |
|---|---|---|
| M12-01. Catalogue | [Seven examples](M12.md#instruments-and-evidence) cover the six categories already listed by diagnostics. Identical ARC symbols remain separate by venue. Whole and fractional quantities follow their own steps. | No claim that an instrument is offered, can be bought fractionally or has these hours, fees or minimums. |
| M12-02. Evidence | [Clock and identity tests](../../backend/tests/test_market_comparison.py) reject mixed sources, invalid prices, repeated sequences, out-of-order frames and incomplete schedules. Missing or delayed evidence hides dependent values. Immediate replay after interruption reproduced the original file. | Fixed snapshots only. No holiday calendar, continuous history, provider qualification or inference during gaps. |
| M12-03. Costs | [Pricing tests](../../backend/tests/test_market_pricing.py) cover conservative settlement rounding, minimums, two-sided depth, conversion and exact loss boundaries. Separate fraction calculations matched all 25 numeric rows. | Standalone estimates from an empty AUD 50 account. No posting, shared liquidity consumption, latency, partial settlement, corporate actions or ongoing risk decisions. |
| M12-04. Dashboard | [Frontend tests](../../frontend/src/markets.test.tsx) exercise every selection. Chromium on Linux verified tool switching, loss of conversion, recovery, changed input refusal, calculator persistence, account separation and 11 widths from 320 to 1,280 pixels. A private restart rejected the old code and retained both startup events. | Windows first use is unverified. A matching digest assumes a trusted build. A displayed price grants no authority. |
| M12-05. Handover | Rechecked the user, technical, security, architecture and operating guides and four changed screenshots. The [M13 design](M13_MONITORING.md#market-coverage-on-every-account) preserves automatic account tracking and charts with leg timestamps and visible gaps. | No M13 tracker or trial was activated. |
| M12-06. Review | [Implementation and checks](#implementation-and-checks) identify the engineering revision. The closing PR records its own review, CI, owner decision and integration result. | AI-assisted self-review. Only Chris can authorise the milestone decision. |

## What the 49 rows mean

The [reproduction check](M12.md#reproduce-the-dashboard) verifies
the entire reviewed file. Every row uses the same starting assumption.
The categories below describe observations, never individual trades.

| Observation | Priced only | Limit reached | Data gap | Session closed |
|---|---:|---:|---:|---:|
| Opening | 4 | 2 | 0 | 1 |
| Interruption | 0 | 0 | 6 | 1 |
| Recovery | 4 | 2 | 0 | 1 |
| Later session | 4 | 1 | 0 | 2 |
| FX delay | 2 | 0 | 3 | 2 |
| Session end | 3 | 1 | 0 | 3 |
| Weekend | 2 | 0 | 0 | 5 |
| **Total** | **19** | **6** | **9** | **15** |

All 25 numeric estimates have a positive round-trip cost. The example
measures the cost of immediate resale at unchanged quotes. It provides
no future returns, market rankings or evidence of profitability.
Compare bar lengths within an observation only. The scale can change.

## Implementation and checks

[PR #101](https://github.com/ChrisTheITstudent/AutoTrader/pull/101)
at `601295a0720c582b62decac4acc471a17a9d40f0` merged on
[main](https://github.com/ChrisTheITstudent/AutoTrader/commit/31c6e69a6e103b44978ae17c03246abe979a3ef3).
The complete tree and 42 changed files matched the reviewed copy.
[PR CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52103310626)
passed all three jobs. See [main CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52104144345)
and the integration record on PR #101.

- CI passed 2,003 backend tests including 19 PostgreSQL server crash
  cases, 43 frontend tests, production build, both dependency audits,
  Compose access, audit and recovery checks. One existing Starlette
  TestClient deprecation warning remains.
- Local checks passed 75 focused backend tests including the 42 new
  cases. The full local backend run passed 2,002 tests and skipped
  the PostgreSQL binary check covered by CI. Ruff, strict native and Windows-target type checks,
  all 43 frontend tests and the build passed. PostgreSQL server and
  Docker checks ran in CI. Windows-target typing does not exercise
  a Windows runtime.

## Controls carried forward

Keep AUD 50 simulated capital per independent account across assets.
Keep the 0.5% estimated loss limit, 2% daily suspension, 10% drawdown
stop, 50% exposure and AUD 25 ceiling with the lower cash and equity
constraints. Preserve every [M4 limit and recovery rule](M4_ACCEPTANCE.md),
the failed historical comparison, [M7 losses](M7_ACCEPTANCE.md) and
[M9 outcome](M9_ACCEPTANCE.md). No extra funding, leverage, borrowing,
shorting, pooling, spending, broker access, data collection, real-money
execution, live trading, autonomous learning or continuous optimisation.

[Qualification](../requirements/M0.md#simulation-accounts-and-qualification)
remains 0 of 30 learning days, 0 of 60 subsequent paper days and 0 of
500 qualifying trades. All performance gates, independent checks and
explicit owner approvals remain in force.
