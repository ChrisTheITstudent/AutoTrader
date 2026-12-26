# M6 acceptance review

## Decision for synthetic offline backtesting

**M6 closes only when Chris explicitly approves the reviewed closing
revision and that revision merges.** The [owner protocol](../../CONTRIBUTING.md)
keeps this decision separate from routine development. The decision
covers the synthetic offline engine only. It grants no permission for
trading, learning, historical validation or the start of M7.

## Evidence against the requirements

The [worked example](M6.md#reading-one-replay) traces a purchase from
AUD 50 through simulated settlement and shows the difference between
cash and estimated exit equity. The [M0 requirements](../requirements/M0.md)
call for chronological tests, realistic costs, independent controls
and comparisons against cash and a feasible passive holding.

| Question | Verified result | Limit |
|---|---|---|
| Can later data change an earlier decision? | [Timing tests](../../backend/tests/test_backtest_experiment.py) changed later prices and checked earlier records. Inputs tied with a request are excluded. A stale window withheld a request and new observations restored it. | Only the specified test schedule and M5 inputs are exercised. No prediction is fitted. |
| Who can authorise a fill? | [M4](M4_ACCEPTANCE.md#m4-decision-for-the-offline-simulator) rechecks recorded provider evidence, risk and settlement. The probe cannot approve its own request. Partial, cancelled, rejected, pending and filled outcomes remain distinct. | Synthetic primary observations and illustrative venue filters only. |
| Can the ledger be reconciled? | Cash plus cost basis equals AUD 50 plus realised profit or loss after every event. [Return checks](../../backend/tests/test_backtest_returns.py) include before and after fill values, conservative exit estimates, loss days and drawdown. | No invented exit for unpriced holdings. Price changes between samples remain unknown. |
| Are the comparisons fair? | [Three days](M6.md#matched-comparisons) with three accounts and two cost assumptions produced 18 verified trials. Both later days use fixed requests and separately reported outcomes. An unfilled passive entry prevents comparison. | Practice is excluded. The two holdouts share a design. They cannot estimate the probability of a future profit. |
| What happens when evidence fails? | [Eleven controls](M6.md#reproducing-the-record) cover refusals, interruptions, recovery and stops. Unknown orders invalidate a pending request. Missing exit depth prevents a return. Peak loss and emergency stops terminate replay. | A later good tick cannot erase a gap. There is no automatic resumption after a terminal stop. |
| Can the result be rebuilt? | [Two retained digests](../../backend/scripts/backtest_demo.py) cover the comparison and fault reports. Both reproduce from code. Tampered inputs, omitted requests and changed reports fail checks. | Reports and isolated ledgers are generated in memory. Digests check consistency only. |

## Important findings

In the first holdout, a baseline gain of AUD 0.00039014 became a loss
of AUD 0.03928470 under stress. In the second, both scenarios lost
money. One baseline loss day became two under stress. These results
describe invented paths. Neither the sign nor size of these results
is evidence of an investment opportunity.

Each synthetic day starts a separate AUD 50 account. No balance is
rolled forward. M4 v2 qualifies a provider check only at the instant
recorded. In a separate continuous replay, the midnight boundary
remained unverified and the subsequent purchase was refused. No
midnight price was inferred, and the safety policy was unchanged.
The 43 samples per comparison day allow gaps of up to one hour.

## Review record

- [Implementation PR #89](https://github.com/ChrisTheITstudent/AutoTrader/pull/89)
  merged at [the verified revision](https://github.com/ChrisTheITstudent/AutoTrader/commit/a4c93c055b89db925fdf12d44426372f728afaf2).
  See [PR CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52014166947),
  [main CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52014549367)
  and the integration record on PR #89.
- All 49 focused tests passed with warnings treated as errors.
  Local backend testing passed 1,691 tests. The missing PostgreSQL
  binaries caused one skip. PR CI passed 1,692 backend and six
  frontend tests, including 19 PostgreSQL server crashes and Compose
  recovery checks. The existing Starlette TestClient warning remains.
  Windows-target type checks passed. No Windows runtime was exercised.
- Review identified decimal precision sensitivity in intermediate
  calculations. The fix and low-precision regression tests passed.
  An independent check of all 18 trial results matched the ledger,
  net equity, returns and drawdowns. In a delayed-trade check at the
  request layer, a receipt at 1,505 ms was first usable at 1,506 ms.
  A test originally treated 0.06 and 0.060 as different quantities.
  The corrected test checks their exact numeric value. Whole-report
  verification still compares every byte. Reviews were AI-assisted
  self-reviews. The closing PR records its own checks and owner decision.

## Restrictions carried forward

Keep AUD 50 simulated starting capital, the 0.5% estimated loss limit,
2% daily suspension, 10% peak-loss stop, 50% exposure limit including
the AUD 25 ceiling, and all provider, execution and recovery controls.
No leverage, borrowing, shorting, real-money execution, broker access,
new collection, spending, autonomous learning or activation.

The [M4 historical comparison failed](M4_ACCEPTANCE.md#historical-result-and-decision).
All original evidence is preserved. This exercise does not establish
historical results, continuous paper-trading duration, strategy
performance or live readiness. Keep the fixed diagnostic requests
and references separate from any future M7 strategy evaluation.
