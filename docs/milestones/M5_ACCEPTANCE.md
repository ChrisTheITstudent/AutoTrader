# M5 acceptance review

## Decision for the synthetic offline registry

**M5 closes for the synthetic offline influence registry only when
Chris explicitly approves the reviewed closing revision and it merges.**
Until then M5 remains open. The closing PR records the exact revision,
base, checks and decision under the [owner protocol](../../CONTRIBUTING.md).
This decision covers the registry and its evidence checks. It confers
no trading or learning permissions and does not start M6.

An influence is a measurement, such as the quantity offered for sale
at the five lowest ask prices. The registry records its calculation,
version, unit, lifecycle, input identities and timing. It can withhold
a result and explain why. None of these measurements is a trade signal.

## What the evidence supports

| [M0 objective](../requirements/M0.md#trading-and-learning) | Verified in the simulator | Boundary |
|---|---|---|
| Identify and manage influences | [Definitions and stages](M5.md#definitions-and-stages) cover 14 reviewed measurements in seven families. Discovery, observation and retirement are timestamped. | The registry recognises all 17 family names. Ten have no installed calculation. Installing a formula requires a code review and version. |
| Prevent use of future or stale inputs | [Timing checks](M5.md#timing-and-evidence) use only earlier receipts. A late receipt cannot refresh the original event. The maximum age is 15,000 ms, inclusive. | The observation cutoff is separate from provider and trading controls. A result establishes what was available to the simulator only. |
| Experiment and validate | [Five schedules](M5.md#sampling-and-recovery) use the same source events. Two pinned scenarios, a separate window audit and hand-checked calculations test reproducibility. | These are on-demand experiment records. They neither validate predictive value nor change a formula's eligibility. |
| Monitor evidence quality | [Hourly coverage](M5.md#reading-hourly-coverage) separates inactive, unavailable and repeated readings. [Whole-run counts](M5.md#counting-shared-inputs) identify shared inputs across hours and formulas. | There is no background monitoring service. Counts cannot establish independence. |
| Reproduce and inspect evidence | [Version checks](M5.md#replaying-earlier-evidence) preserve v1 reports. V2 adds measurements and overlap. A separate comparison binds each schedule, source and report to the trial. | Verification requires original inputs and separately retained digests. A checksum alone cannot establish source authenticity. |

### Recovery and completeness

The controlled stream lasts two minutes. Each symbol has 120 expected
trade IDs and 120 expected book IDs. In the 30-second interruption,
30 IDs in each affected stream are deliberately absent. On the BTC
three-trade average, sampling every second uses all 90 received trades.
Sampling every five seconds uses 54. The other 36 arrived but did not
contribute to any successful five-second reading of that formula.

The three new trades first form a usable window at 62,011 ms. The
one-second schedule observes it at second 63 and the five-second schedule
at second 65. A still-valid older window never counts as recovery. The
[boundary cases](SPRINT.md#sprint-3-results) cover too few new trades
and no return at all. No input is invented to repair a gap.

The event inventory is known because the simulator generated it. The
fixture uses fixed receipt delays and one event per second per stream.
Nothing here selects a real-world sampling frequency. Earlier delayed,
out-of-order and conflicting observations remain covered separately in
the [replay tests](../../backend/tests/test_influence_replay.py).

### Verification record

- [PR #85](https://github.com/ChrisTheITstudent/AutoTrader/pull/85#issuecomment-8083281519)
  introduced the registry and traceable replay.
- [PR #86](https://github.com/ChrisTheITstudent/AutoTrader/pull/86#issuecomment-8091249256)
  extended the catalogue and preserved the original report format.
- [PR #87](https://github.com/ChrisTheITstudent/AutoTrader/pull/87) integrated the sampling experiment at
  [the tested commit](https://github.com/ChrisTheITstudent/AutoTrader/commit/880c29d1044308e58ee52882e1b57b4373ba17ab).
  [PR checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52009367948)
  and [main checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52009783300)
  record backend, frontend and Compose status.
- The implementation passed 158 focused tests. Local backend testing
  passed 1,642 tests and skipped the PostgreSQL server test because the
  binaries were absent. PR CI passed 1,643 backend and six frontend tests,
  including recovery from 19 PostgreSQL server crashes. The existing
  Starlette TestClient deprecation warning remains. No Windows runtime
  was exercised. The reviews were AI-assisted self-reviews.
- An early expectation counted all 120 trades on the two-second
  baseline. Trade 0 only appeared in a withheld window. The corrected
  [test](../../backend/tests/test_influence_sampling.py) checks that
  exact ID and the 119 successful inputs. The full suite was rerun.

## Limits that carry forward

The ten families without formulas are execution, market regimes,
seasonality, correlations, macroeconomics, news, sentiment, asset events,
on-chain data and portfolio. They remain in the project backlog.
Continuous feeds, outcome labels, actual versus hypothetical opportunity
analysis, strategy validation, performance monitoring, weights and
activation are outside this decision. Future studies must keep later
outcomes out of earlier measurements and use mature labels. There is
no evidence of profitability or suitability for real trading.

The [failed M4 historical comparison](M4_ACCEPTANCE.md#historical-result-and-decision)
and original evidence remain unchanged. No historical requests or fills
are accepted. No new public collection, broker access, spending,
automatic restart after a critical stop, live trading, real-money
execution or autonomous learning is authorised.

Keep AUD 50 simulated starting capital and every risk and provider
threshold. The [M4 decision](M4_ACCEPTANCE.md#m4-decision-for-the-offline-simulator)
retains the 0.5% estimated loss limit, 2% daily suspension, 10% peak-loss
stop and the existing exposure cap, including its AUD 25 ceiling.
