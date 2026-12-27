# M12.1 acceptance review

## Decision for synthetic offline exit management

**M12.1 closes only when Chris approves the exact reviewed closing
commit and it merges.** The [owner protocol](../../CONTRIBUTING.md)
applies. This review covers the [offline experiment](M12_1.md) and
[Exit lab](../USER_GUIDE.md#compare-exits). No trading rule or model
has been selected for use. M13 has not started.

## What the owner can verify

Open **Profit lab > Exit lab**. In **Rise and fade**, **Baseline**,
**Hybrid**, the trailing floor is crossed at the 11.5 second review.
The sale settles at 12 seconds. Switch to **False reversal** to see
what selling before a rebound can cost. In **Missed limit**, **Stress**,
**Frozen model**, the lot remains open after the request. The
[walkthrough](../USER_GUIDE.md#compare-exits) includes both screenshots.
These checks need no owner command, private records or data collection.

## Sprint evidence

| Work | Evidence | Limits |
|---|---|---|
| M12.1-01. Decisions | [Rule boundaries](../../backend/tests/test_exit_replay.py) cover the adaptive target, trailing floor, reversal, net edge, hybrid priority, 55% threshold, deadline and benchmarks. Two additional diagnostic cases isolate opposing trailing and reversal decisions. | Defaults are hypotheses. They are neither optimised nor active. No future high enters a decision. |
| M12.1-02. Replay | [Reconstruction](M12_1.md#rebuild-and-verify) reproduced 256 independently verified synthetic ledgers. A separate arithmetic check reconciled 472 marks, 418 reviews and 128 policy outcomes. Changed future prices left earlier decisions alone. Unknown orders, thin depth, missing prices, tampering and manual stops before and during settlement were exercised. | Eight later paths reused under two cost assumptions. One matching purchase per case. No historical or continuous evidence, discretionary entries, forced sale or retry. |
| M12.1-03. Learning | [Frozen model tests](../../backend/tests/test_exit_learner.py) cover label maturity, episode separation, immutable counts, invalid inputs and fallback. Each profile has 48 training pairs and 42 scored later pairs. Error fell below the constant forecast on both. | Six unpaired observations per profile were excluded only from probability scoring. Labels overlap. The model matched Net edge on mean AUD under both profiles. |
| M12.1-04. Dashboard | [Frontend tests](../../frontend/src/exits.test.tsx) cover all 128 outcomes, gaps, open lots, timing and file verification. Linux Chromium checks covered pointer and keyboard reviews, selectors, switching tools, narrow layouts down to 320 pixels, changed data refusal and clean reload. | A trusted local build is required. Windows first use remains unverified. The chart has no order or training capability. |
| M12.1-05. Handover | Reviewed owner, technical, security, architecture and operating guides, six refreshed or added screenshots and [future automatic tracking across tabs](M13_MONITORING.md#inspect-a-simulated-exit). | No active tracker, live feed, broker, learning period, qualification or real funds. |
| M12.1-06. Acceptance | [Implementation and checks](#implementation-and-checks) record the engineering result. The closing PR records the review, CI, owner decision and integration evidence separately. | AI-assisted self-review provides no independent human sign-off. Only Chris may approve closure. |

## How much evidence supports these choices

The [main comparison](M12_1.md#results-and-failure-cases) keeps the
unfilled sale in each reported mean. As a diagnostic, keep every
baseline request time fixed and look up the same request in the
stressed ledgers. Then compare with the decision actually taken
under stress. The arithmetic below uses all eight paths including
open estimates. Amounts are AUD per case. These additional checks
were performed after seeing the ties, with no retuning.

| Policy | Baseline | Stress at original times | Stress with new decisions | Changed requests |
|---|---:|---:|---:|---:|
| Fixed 2s | -0.011810 | -0.031524 | -0.031524 | 0 |
| Adaptive target | +0.023533 | +0.003784 | -0.012469 | 4 |
| Trailing | +0.027460 | +0.007707 | +0.007707 | 0 |
| Reversal | +0.027460 | +0.007707 | +0.007707 | 0 |
| Net edge | +0.024655 | +0.004905 | +0.004905 | 0 |
| Hybrid | +0.006142 | -0.013590 | -0.001820 | 1 |
| Frozen model | +0.024655 | +0.004905 | +0.004905 | 0 |
| Hold | +0.000307 | -0.018634 | -0.018634 | 0 |

For reproduction, pair each baseline scenario with the same indexed
`episode(window(i), STRESS)` for i from 8 to 15 in
[replay](../../backend/app/exits/replay.py). For each policy, select
`sales[REVIEWS.index(request)]` using the baseline request offset, or
`hold` if absent. Average the eight net amounts. Repeat with the
stressed request offsets to check the third numeric column.

Three checks illustrate why the result is insufficient for promotion.

- **Dependence on one path.** Remove each scenario in turn without
  refitting. The stressed mean for Trailing and Reversal ranges from
  -0.024254 without Steady climb to +0.048123 without Fast decline.
  Both rules traded at the same times on these cases. The positive
  average depends on which paths are included.
- **Unfilled sales.** Looking only at Hybrid's seven completed stressed
  sales would give a positive mean of 0.014945. Including the marked
  loss on the eighth case changes that to -0.001820. Excluding difficult
  sales would obscure exposure. The open estimate could change again.
- **Entry risk.** In Fast decline under stress the pre-entry estimate
  was 0.24111923 against an allowance of 0.25000000. Entry cost
  9.02882566 and the final sale returned 8.75362272, a realised loss
  of 0.27520294. The allowance tests an estimate. It cannot fix the
  eventual sale price. No limit was relaxed.

## Implementation and checks

[PR #103](https://github.com/ChrisTheITstudent/AutoTrader/pull/103) at
`82adc83b9aa8e20a7d3e52d4f8a2681f7ae73257` merged on
[main](https://github.com/ChrisTheITstudent/AutoTrader/commit/b62c59b3cc03d2782f820537909813b7c31eaa50).
All 412 tracked files match the reviewed tree. The
[AI-assisted review](https://github.com/ChrisTheITstudent/AutoTrader/pull/103#pullrequestreview-6521289229)
and [PR checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52109304378)
cover 44 changed files. The [main checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52110029352)
and integration record on PR #103 must also pass before closure.

- PR CI passed 2,021 backend tests including 19 PostgreSQL server
  crash cases, 47 frontend tests, build, dependency audits and
  Compose access, audit, persistence and recovery checks.
- The full local backend suite passed 2,020 tests with one PostgreSQL
  skip covered by CI. One existing Starlette TestClient deprecation
  warning remains. Ruff, strict native and Windows-target type checks,
  all 47 frontend tests, the production build and guide links passed.
- A separate arithmetic check recalculated the practice counts,
  later labels, 418 displayed probability fields including unavailable
  terminal forecasts, all 16 model decisions and both Brier scores
  from the synthetic price offsets. No fitting or activation occurred
  in the browser. Windows-target typing cannot verify the owner host.

## Controls and handover

Keep AUD 50 simulated starting capital per independent account, the
0.5% estimated entry risk, 2% daily suspension and 10% peak stop.
Exposure remains limited to the lowest of AUD 25, remaining cash and
50% of the lower pre-purchase and projected equity. All [M4 controls](M4.md),
the [failed historical comparison](M4_ACCEPTANCE.md#historical-result-and-decision),
[M7 losses](M7_ACCEPTANCE.md) and [M9 outcome](M9_ACCEPTANCE.md)
remain intact. No leverage, borrowing, new funds, collection, execution
service, live trading, broker permission, autonomous learning, model
promotion, external deployment or new cost.

Keep 0 of 30 learning days, 0 of 60 separate qualifying paper days and
0 of 500 legitimate trades. A future authorised trial must handle the
case where a sale is pending during an outage. Keep the position
visible until reconciliation, preserve the chart gap and count only
confirmed fills once. The [M13 plan](M13_MONITORING.md) grants no
authority to start that work.
