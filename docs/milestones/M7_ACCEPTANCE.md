# M7 acceptance review

## Decision for synthetic offline strategy comparisons

**M7 closes only after Chris approves the reviewed closing revision
and that revision merges.** Under the [owner protocol](../../CONTRIBUTING.md)
this accepts the ability to test and compare fixed rules on invented
markets. Neither rule qualifies for activation. M8 remains unstarted.

## What the tests showed

[Momentum and mean reversion](M7.md#how-the-rules-decide) each made a net
gain on only one of the three test days. At baseline costs, holding BTC beat
momentum on the continuation day. Mean reversion beat both holdings
on the reversal day. Cash won on the mixed day. With higher costs
both rules stayed in cash on the mixed day. Each rule still lost more on
its losing day than it gained on its winning day.

A profit factor of 1 means that the money gained on winning trades
exactly covered the money lost on losing trades, after costs. These
are closed trades from separate AUD 50 accounts. Practice is excluded.

| Rule | Cost case | Closed trades | Gains in AUD | Losses in AUD | Profit factor |
|---|---|---:|---:|---:|---:|
| Momentum | Baseline | 5 | 0.11707843 | 0.26869540 | 0.436 |
| Mean reversion | Baseline | 5 | 0.15298251 | 0.29562346 | 0.517 |
| Momentum | Stress | 4 | 0.07728678 | 0.29036178 | 0.266 |
| Mean reversion | Stress | 4 | 0.11315494 | 0.30829586 | 0.367 |

Both rules lost more than they gained. Neither reached the provisional
[1.3 profit factor gate](../requirements/M0.md#provisional-live-gate).
These short, dependent scenarios cannot establish profitability, the
60 days of extended paper trading, 500 legitimate simulated trades,
continuous performance or live readiness. No rule was fitted, selected
for deployment or adjusted to a profit target.

## Evidence against M0

The [sprint board](SPRINT.md#m7-sprint-1-goal) maps the work to the
[trading requirements](../requirements/M0.md#trading-and-learning)
and [performance measures](../requirements/M0.md#owner-profitability-preference---23-december-2026).

| Work | Result | Boundary |
|---|---|---|
| M7-01 and M7-02. Rules and timing | [Four fixed days](../../backend/app/strategies/fixtures.py) supply two entry opportunities each. Both rules use only earlier M5 receipts. Changing later liquidity left the entire earlier decision intact. | One practice day and three prearranged test days share a design. No inference about real markets. |
| M7-03. Net estimate | [Rule tests](../../backend/tests/test_strategy_rules.py) check the spread, adverse movement, fees, currency conversion and the decision to abstain. [One positive forecast](M7.md#worked-example) became a simulated loss. | Both cost schedules and the conversion rates are illustrative. |
| M7-04. Execution and safety | [Fault tests](../../backend/tests/test_strategy_faults.py) confirm that M4 can refuse a positive estimate. Failed purchases cannot create short sales. An unsold position blocks another entry. Suspension and emergency stops persist. | Exact lot and fill-or-kill orders only. No automatic restart, forced liquidation or bypass. |
| M7-05. Comparisons | The [paired checks](../../backend/tests/test_strategy_comparison.py) require matching periods, evidence, cost assumptions and feasible passive purchases. Missing a pair withholds the combined result. | Five isolated accounts per day and cost case. No balance rolls into a new day. |
| M7-06. Accounting | The [results](M7.md#net-results-in-aud) include loss days and sampled drawdown. Separate calculations matched net AUD, returns and drawdowns for all 40 trials, including practice, and 32 isolated hypothetical outcomes. | Conservative exit values on open holdings are estimates. Hypothetical outcomes never enter the strategy balances. |
| M7-07. Reproduction | [Experiment tests](../../backend/tests/test_strategy_experiment.py) detect altered inputs, removed decisions and changed reports. The [offline demonstration](../../backend/scripts/strategy_demo.py) reproduced the pinned report byte for byte. | The digest checks consistency. The full record stays in memory. Each day has 44 samples with gaps of up to an hour. |
| M7-08. Review | The review below records the corrections, verification and remaining uncertainty. | Chris retains the closing decision. This decision covers synthetic comparisons only. |

## Review and integration

- [PR #91](https://github.com/ChrisTheITstudent/AutoTrader/pull/91)
  merged at [the verified revision](https://github.com/ChrisTheITstudent/AutoTrader/commit/dd9280e87595ebf362aa5799f8cbc2c535135cc5).
  See [PR CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52020108918),
  [main CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52020738930)
  and the integration record on PR #91.
- All 74 focused tests passed with warnings treated as errors. The
  local backend suite passed 1,765 tests. One PostgreSQL crash test
  required binaries available in CI. PR CI passed 1,766 backend and
  six frontend tests, including 19 PostgreSQL crash scenarios, plus
  Compose recovery checks. The existing Starlette TestClient warning
  remains. Ruff and native and Windows-target type checks passed.
  No Windows runtime, historical replay or new data collection.
- Review separated entry records from later outcomes, detected changes
  inside nested inputs and ensured a simultaneous stop precedes an exit.
  Regression checks passed. The guide now distinguishes purchases
  from sales and identifies the best baseline result on each day.
  All 30 scored daily results and 16 summary figures matched the report.
  Reviews were AI-assisted self-reviews. The closing PR records its own
  checks and owner decision.

## Restrictions carried forward

Retain AUD 50 simulated starting capital, the 0.5% estimated loss limit,
2% daily suspension, 10% peak-loss stop and 50% maximum exposure with
the AUD 25 ceiling. All provider checks, execution rules, emergency
stops and recovery conditions continue to apply. A qualification at
one instant cannot establish the next midnight's eligibility.

Keep the original evidence and the [failed M4 historical comparison](M4_ACCEPTANCE.md#historical-result-and-decision).
No additional data collection, spending, broker access, activation,
live trading, real-money execution, borrowing, leverage, shorting,
autonomous learning or optimisation.
