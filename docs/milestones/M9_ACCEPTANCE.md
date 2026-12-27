# M9 acceptance review

## Decision for synthetic offline optimisation

**M9 closes only when Chris explicitly approves the reviewed closing
revision and that revision merges.** Under the [owner protocol](../../CONTRIBUTING.md)
this covers one repeatable offline search over invented data. It
authorises no deployment, automatic training, background optimisation,
ongoing observation or trading. [M10](M10.md) was outside that decision.

## What the comparison decided

The search retained the earlier success rate. All six alternatives
had higher error at both costs and a worse single-block result.
The closest alternative used only recent book sizes. It failed all
three tests. The two final blocks were generated after the choice
was locked. They are now known and must stay out of any future claim
of a fresh test.

| Held-out check | Baseline | Stress |
|---|---:|---:|
| Reference probability error | 0.243119 | 0.246130 |
| Two-input probability error | 0.282596 | 0.292186 |
| Correct classifications by each method | 28/48 | 27/48 |
| Reference quotes chosen | 0/24 | 0/24 |
| Two-input choices repriced without changing them | +AUD 0.22459435 | -AUD 0.25172405 |

Lower probability error is better. Equal correct counts hide
differences in the probabilities. The reference assigned the same
probability to both assets, so it could never distinguish them.
The [separate cost check](M9.md#what-the-hypothetical-quotes-show)
kept all 24 baseline choices and changed only fees and delays.
Fitting again for stress instead produced 20 choices and a loss of
AUD 0.20453926. These are diagnostic sums. No orders were placed
and no account earned or lost money.

## Evidence against M0

The [sprint](SPRINT.md#m9-sprint-1-goal) covers automated comparison and
validation within the [synthetic offline scope](../requirements/M0.md#trading-and-learning).

| Work | Evidence | Boundary |
|---|---|---|
| M9-01. Search | [Seven fixed methods](../../backend/app/optimisation/search.py), three validation periods and two cost assumptions. Only history and input selection vary. | No changing objectives, systems, risk limits or execution rules. |
| M9-02. Periods | [Schedule](../../backend/app/optimisation/schedule.py) and [rational arithmetic](../../backend/tests/test_learning_labels.py) verified 192 input pairs and 384 hypothetical outcomes. No full pair repeated across periods or M8. | Each block has 16 distinct pairs among 24 rows. Book values recur across periods. |
| M9-03. Validation | Independently reconstructed the [42 comparisons](M9.md#validation-results) and every validation forecast. Changing one answer in each validation period left its own forecasts, earlier results and the other cost case intact. | Training histories overlap. Searching multiple options can bias estimates. |
| M9-04. Refusal | [Ranking tests](../../backend/tests/test_optimisation_ranking.py) covered improvements, ties, losses, the last decimal, missing and extra trials and invalid sums. | The reference remains available only in complete comparisons. Errors abort the run. |
| M9-05. Final check | [Isolation tests](../../backend/tests/test_optimisation_experiment.py) stop a changed selection before test generation. Restoring the frozen records reproduced 192 final forecasts. Reversing a later label changed the score and left forecasts intact. | No promotion or persistent model. The known artificial pattern reverses in blocks 4 and 6. |
| M9-06. Costs | [Diagnostic tests](../../backend/tests/test_optimisation_diagnostic.py) covered abstention, losses, settlement and undefined profit factor. Recomputed 96 decisions across methods and costs. | No risk-approved fills, capital curve, market profitability claim or qualification credit. |
| M9-07. Reproduction | The [demo](../../backend/scripts/optimisation_demo.py) regenerated the [pinned report](M9.md#evidence-and-limits). Separate arithmetic reproduced all 46 states, 1,008 validation forecasts and 42 exact losses. | A digest confirms repeatability within the reviewed design. It does not authenticate a market source. |
| M9-08. Review | The implementation and checks below meet the bounded engineering criteria. | The owner retains the milestone decision. No subsequent milestone starts automatically. |

## Review record

- [PR #95](https://github.com/ChrisTheITstudent/AutoTrader/pull/95)
  at `81aeb314fd1b40ef6ebb64379909fa3c7b7249f7` merged on
  [main](https://github.com/ChrisTheITstudent/AutoTrader/commit/cad7d5a8c2de60a1a5144f90ca154cd095c895f5).
  All 21 changed files, the diff and the full tree matched the review.
  See [PR checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52085150382),
  [main checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52085875956)
  and the integration record on PR #95.
- Ruff and strict native and Windows-target type checks passed.
  All 55 focused tests passed with warnings treated as errors.
  The full local offline run passed 1,891 tests and skipped one for
  missing PostgreSQL binaries. PR CI passed 1,892 backend tests
  including 19 PostgreSQL crash cases, six frontend tests, build,
  dependency audits and Compose recovery. The existing Starlette
  TestClient deprecation warning remains. No Windows runtime,
  historical retest or market collection. Reviews were AI-assisted
  self-reviews. The closing PR records its own checks and decision.

## Restrictions and handover

Retain AUD 50 simulated starting capital, the 0.5% estimated trade
loss limit, 2% daily suspension, 10% peak-loss stop and 50% maximum
exposure with the AUD 25 ceiling. Preserve every provider, execution,
recovery and emergency control. No new collection, spending, broker
access, real funds, live orders, leverage, borrowing, shorting,
autonomous learning or continuous optimisation. Retain the original
historical evidence, [failed M4 comparison](M4_ACCEPTANCE.md#historical-result-and-decision)
and [M7 losses](M7_ACCEPTANCE.md#what-the-tests-showed).

Chris approved [separate simulation accounts and the learning period](../requirements/M0.md#simulation-accounts-and-qualification).
In M10, distinguish the evidence type and account version on every
tab. Compare identical time windows without combining capital, days,
returns or trades. Preserve a separate learning history. A frozen
candidate needs at least 30 prior learning days, then at least 60
separate forward paper days and 500 legitimate simulated trades.
The [other gates](../requirements/M0.md#provisional-live-gate) still
apply. M9 contributes zero to each count. No clock has started.
