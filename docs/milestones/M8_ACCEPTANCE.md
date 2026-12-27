# M8 acceptance review

## Decision for synthetic offline machine learning

**M8 closes only after Chris explicitly approves the reviewed closing
revision and that revision merges.** The [owner protocol](../../CONTRIBUTING.md)
reserves that decision for Chris. The scope is a fixed offline study of
synthetic forecasts. No model qualifies for deployment. M9 was outside this approval.

## Finding

The challenger estimated the probability of a positive hypothetical
round trip after costs. It improved on the frozen model but underperformed
the earlier success rate under both cost assumptions. A lower Brier
score means a smaller average squared probability error.

| Final test | Earlier success rate | Frozen reference | Challenger | Challenger correct |
|---|---:|---:|---:|---:|
| Baseline | 0.246259 | 0.389416 | 0.254281 | 27/48 |
| Stress | 0.246482 | 0.374242 | 0.249689 | 25/48 |

At baseline the challenger classified all 48 outcomes as positive.
It got 27 correct because 27 were positive. That accuracy alone gives
no evidence that it can distinguish a gain from a loss. Removing
either measurement reduced average probability error in both cases.
The [full results](M8.md#final-results) include all six comparisons.

## Evidence against M0

The [sprint](SPRINT.md#m8-sprint-1-goal) addresses the offline predictor,
evaluation and recovery parts of [M0](../requirements/M0.md#trading-and-learning).

| Work | Evidence | Limits |
|---|---|---|
| M8-01. Target | [Independent arithmetic](../../backend/tests/test_learning_labels.py) matched all 192 pairs of input values and 384 hypothetical outcomes after costs. Eight also matched M7 replays through M4. | Two cost cases on the same observations. No model requests or portfolio returns. |
| M8-02. Timing | [Tests](../../backend/tests/test_learning_experiment.py) reject stale, tied and future inputs, immature training labels, mismatched cases and incomplete evidence. | The schedule uses invented half-second quotes and a fixed three-second horizon. |
| M8-03. Fitting | [Model checks](../../backend/tests/test_learning_model.py) reproduce the first two weight updates, probability estimates and subsequent updates after restoration. | Each run starts from scratch with the same learning rate and ordering. No retained training service. |
| M8-04. Later periods | The [schedule](M8.md#how-the-experiment-works) keeps both assets together. Changed future prices altered scores while preserving previous predictions and all fitted weights. Blocks 6 and 7 use one fit trained on blocks 0 through 5. | Neither final block contributes a training label. The patterns are constructed and known to the experiment designers. |
| M8-05. Scores | Rechecked 1,440 probabilities across both cases, six comparisons and five forecast blocks. Checked the final scores and correct counts against individual outcomes. | Only 24 distinct input pairs across 48 final rows. No estimate of market performance or statistical independence. |
| M8-06. Drift and recovery | [Error alerts](M8.md#drift-and-recovery) flagged blocks 5 and 6 in both cases. Restore reproduced every frozen forecast. Changed, truncated and wrong-case checkpoints were rejected. | The diagnostic cannot trigger a change in weights or policy. The drill restores a reference in memory only. |
| M8-07. Evidence | The [demonstration](../../backend/scripts/learning_demo.py) reproduced the pinned record. Removing a prediction and recalculating the digest still failed verification. | The digest checks consistency against the fixed implementation. It cannot establish external authenticity. |
| M8-08. Review | The implementation and review evidence below cover the synthetic scope. | Explicit approval and merge are required for closure. No subsequent milestone is authorised. |

## Review record

- [PR #93](https://github.com/ChrisTheITstudent/AutoTrader/pull/93)
  merged at [the verified revision](https://github.com/ChrisTheITstudent/AutoTrader/commit/b3746f50dc8ad2578473be2e3cff9e4b8f9a521c).
  See [PR CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52080930816),
  [main CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52081534692)
  and the integration record on PR #93.
- The first schedule repeated all 24 final-block examples of symbol,
  features and exit price from earlier blocks. We discarded those
  results. The new schedule separates return magnitudes and refuses
  shared input pairs across blocks. Within-block dependence remains.
- All 74 focused tests passed with warnings as errors. Ruff and
  strict type checks for native and Windows targets passed.
  An inherited proxy caused 15 client setup failures. A test launcher
  using standard input stalled during child process creation. A fresh
  local run with external connections blocked and proxy discovery
  excluded passed 1,839 tests. One PostgreSQL test required binaries
  unavailable locally.
  PR CI passed 1,840 backend and six frontend tests including 19
  PostgreSQL crash cases, plus Compose recovery and both dependency
  audits. The existing Starlette TestClient warning remains.
  No Windows runtime, new data collection or historical replay.
  Reviews were AI-assisted self-reviews. The closing PR records
  its checks and the owner decision.

## Restrictions carried forward

Retain AUD 50 simulated starting capital, the 0.5% estimated loss
limit, 2% daily suspension, 10% peak-loss stop and 50% maximum
exposure including the AUD 25 ceiling. Preserve every provider check,
execution control and recovery rule. No collection, spending, broker
access, model activation, live trading, real-money execution,
leverage, borrowing, shorting, autonomous learning or optimisation.

The original evidence, [failed M4 historical comparison](M4_ACCEPTANCE.md#historical-result-and-decision)
and [M7 losses](M7_ACCEPTANCE.md#what-the-tests-showed) remain intact.
The study supplies no new evidence for the [live gate](../requirements/M0.md#provisional-live-gate).
It cannot demonstrate profitability or continuous paper trading.
