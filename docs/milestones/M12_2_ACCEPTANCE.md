# M12.2 acceptance review

## Decision for synthetic offline ML evaluation

**M12.2 closes only when Chris approves the exact reviewed closing
commit and it merges.** The [owner protocol](../../CONTRIBUTING.md)
applies. The software can test frozen decisions in isolated synthetic
replays. **No candidate demonstrated a robust improvement over cash.**
Do not select a trading model, start a learning service or advance a
qualification clock. M13 remains unstarted.

## What Chris can verify

Choose [Profit lab > ML lab](../USER_GUIDE.md#compare-machine-learning-accounts).
Compare the same episode and costs before switching either control.

- **Ensemble, Baseline, 11** predicted a 9.20 cent gain and lost
  20.62 cents on a completed sale during a reversal. Neutralising the
  latest move reduced that prediction by 4.90 cents.
- **Ensemble, Stress, 6** shows why an estimated gain cannot be booked.
  The sale did not fill. The account still had 0.060 BTC.
- **Leaf boost, Stress, 11** assigned 100% to a positive net if filled
  and lost 22.58 cents. Ordered boost made the same mistake. Fitting
  separate amounts and probabilities allows inconsistent estimates.
  The dashboard warns about extreme forecasts.
- **Logistic, Baseline** shows the only positive mean in the dashboard
  comparison. Three completed sales lost AUD 0.05338425 in total.
  One marked gain of AUD 0.07659203 in episode 6 reversed the sign.
  Omitting that episode gives a mean of -0.00232105 across the other
  23 cases. There is no positive realised total in that account.

The screenshots and verification record require no private records,
new collection or Windows commands from the owner.

## Sprint evidence

| Work | Verified | Limit |
|---|---|---|
| M12.2-01. Models | [Six small regressors](M12_2.md#accounts-and-decisions), logistic regression, an earlier win rate, ensemble, corrected and hybrid decisions and a frozen Q policy. [Tests](../../backend/tests/test_ml_estimators.py) check tree growth, ordered prefixes, derivatives, frozen fits and reproducibility. | CPU-only studies. [Package exclusions](#library-evaluation) remain explicit. No model selection, tuning on the test set or claim of production equivalence. |
| M12.2-02. Timing and decisions | Per cost profile, 96 training pairs of assets, eight earlier error-correction episodes, eight independent reference episodes and 24 later tests. [Timing tests](../../backend/tests/test_ml_lab.py) cover simultaneous pairs, future observations, missing evidence, liquidity and the sale deadline. | One 0.060-unit lot or cash per independent AUD 50 episode. Review at 2, 4 or 6 seconds from the purchase request. No concurrent holdings, adaptive risk sizing or multi-day account history. |
| M12.2-03. Evidence | [Rebuilt the pinned study](M12_2.md#reproduction) and all 432 ledgers. A separate arithmetic check reproduced the 768 account outcomes, open marks, fees, drawdown, fixed-choice results and forecast scores. The separate score check reused the underlying tree and neural estimators. | Only 20 of the 24 paired test episodes per profile had matched fills. Both assets and all three durations share those paths. Keep the other four episodes in account means. |
| M12.2-04. Recovery | [Two SQLite cases](../../backend/tests/test_ml_restart.py) each interrupted four writes. The control sale posted once. Unknown order status left the lot open with an equity gap even after restart. Both journals matched uninterrupted execution. | Earlier synthetic recovery diagnostic only. It supplies no model labels. PostgreSQL crash coverage is the existing M4 suite. |
| M12.2-05. Dashboard and guides | All 32 account and cost selections, keyboard, pointer, changed or missing evidence and 14 widths from 320 to 1,366 pixels checked in tests or Linux Chromium. Updated eight screenshots, owner guide, methods, security, earlier handovers and [M13 tracking](M13_MONITORING.md). | The six earlier Accounts replays stay separate. A trusted build is required. No market feed, account service, online fit or Windows runtime claim. |
| M12.2-06. Review | [Implementation verification](#implementation-verification) covers the engineering branch. The closing PR records its own review, required checks, owner decision and integration record. | AI-assisted self-review grants no human approval. |

## Financial comparison

Mean net AUD per independent episode including cash decisions and
open estimates. The middle column repeats the original choices under
higher fees and delays. The last column allows the decisions to change
using the separately fitted stress models. Do not sum account balances.

| Dashboard account | Baseline | Stress at fixed choices | Stress |
|---|---:|---:|---:|
| Cash | 0.000000 | 0.000000 | 0.000000 |
| Hold BTC | -0.045927 | -0.064809 | -0.064809 |
| Hold ETH | -0.045671 | -0.064556 | -0.064556 |
| Momentum | -0.014481 | -0.024308 | -0.024308 |
| Prior | 0.000000 | 0.000000 | 0.000000 |
| Logistic | +0.000967 | -0.002303 | -0.007010 |
| Forest | -0.005548 | -0.011252 | -0.010658 |
| Newton boost | -0.006596 | -0.012298 | -0.010063 |
| Leaf boost | -0.006596 | -0.012298 | -0.009017 |
| Ordered boost | -0.008119 | -0.010549 | -0.010549 |
| Neural net | -0.006596 | -0.012298 | -0.012298 |
| LSTM | -0.006485 | -0.011395 | -0.007010 |
| Ensemble | -0.006596 | -0.012298 | -0.002897 |
| Corrected | -0.007655 | -0.015005 | -0.012298 |
| Hybrid | -0.006596 | -0.012298 | -0.002897 |
| Q policy | -0.002596 | -0.004207 | 0.000000 |

**What changed under stress.** Ensemble's five completed baseline
sales all used six seconds. Under stress it completed two sales and
left one lot open, with 21 skipped entries. Different choices reduced
the average loss relative to repricing its original decisions.
The Q policy completed one four-second baseline exit and left one
open lot. Under stress it chose cash throughout. The six-second
forecast frequently dominated shorter horizons on the training
pattern and then faced reversals. These decisions do not establish
an optimal holding duration.

## Forecast quality

Prior produced the smallest mean absolute error in AUD and Brier
error among scored dashboard methods under both costs. It took no
positions. Forecast scores cover the same 120 filled alternatives,
even when the rule under evaluation would have stayed in cash.
The remaining 24 unfilled alternatives per profile provide no valid
sale label. Scores cannot measure the probability of obtaining a fill.

| Forecast | Baseline MAE | Baseline Brier | Stress MAE | Stress Brier |
|---|---:|---:|---:|---:|
| Prior | 0.05268492 | 0.16492188 | 0.05263650 | 0.12284603 |
| Logistic | 0.05367210 | 0.21259255 | 0.05446742 | 0.15415709 |
| Ensemble | 0.05763940 | 0.21436133 | 0.05715436 | 0.15638047 |
| Corrected | 0.05761704 | 0.21436133 | 0.05719410 | 0.15638047 |

In the baseline reversal block the ensemble's net MAE rose to
0.115482 from a reference of 0.023466. The turbulence block also
triggered an alert. Adjusting for earlier mistakes slightly reduced
overall baseline MAE but worsened mean net. In the stress profile
both deteriorated. The correction left probability unchanged.
No alert, unusually strong result or confidence estimate can
authorise retraining, override the risk engine or activate a rule.

## Library evaluation

The [CPU comparison](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52114654727)
verified wheel hashes and dependencies and matched the dashboard's
ledger fingerprints. Both variants of XGBoost-CPU 3.3.0 used eight
rounds, one thread and the same separate gain, loss and direction
targets. The results below are separate from the local dashboard.

| XGBoost growth | Costs | Sold | Open | Mean net AUD | Net MAE | Brier |
|---|---|---:|---:|---:|---:|---:|
| Depth-wise | Baseline | 5 | 2 | -0.005997 | 0.056043 | 0.225759 |
| Leaf-wise | Baseline | 5 | 2 | -0.006596 | 0.056996 | 0.219408 |
| Depth-wise | Stress | 4 | 2 | -0.010063 | 0.055594 | 0.150617 |
| Leaf-wise | Stress | 3 | 2 | -0.005469 | 0.057318 | 0.155317 |

The [first audit](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52114404109)
blocked LightGBM 4.7.0. Its dependency was removed. The CatBoost
Python package was excluded during dependency review. See the
[reasons and advisories](M12_2.md#optional-cpu-library-checks).
No audit exception was used. Both library performance comparisons
remain unverified pending safe packages and fresh review. The local
ordered and leaf-wise implementations have separate identities.

## Implementation verification

[PR #105](https://github.com/ChrisTheITstudent/AutoTrader/pull/105) at
`b764e4cc099903be30f311899e63f38ef1acf466` merged on
[main](https://github.com/ChrisTheITstudent/AutoTrader/commit/30768a40671f5c44879e4a321e6e5f256d04e74d).
The [AI-assisted review](https://github.com/ChrisTheITstudent/AutoTrader/pull/105#pullrequestreview-6521512695)
and [PR CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52114654713)
cover 56 changed files. All 439 tracked files matched the reviewed
tree. Verify the [main suite](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52115468358)
and [CPU replay](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52115468364)
and record the result on PR #105 before closing.

- PR checks passed 2,045 backend tests including 19 PostgreSQL crash
  cases, 52 frontend tests, build, lint, strict typing, dependency
  audits, Compose controls and the isolated CPU experiment.
- The local full run passed 2,044 backend tests with one skip for
  PostgreSQL binaries covered by CI. The existing Starlette TestClient
  deprecation warning remains. The optional engine dependency change
  was checked with Ruff, strict native and Windows-target typing and
  the updated CI run. Windows runtime and owner hardware remain
  unverified. All 52 local frontend tests and production build passed.
- Confirm both main runs independently, even though this closing
  revision changes documentation only. The isolated CPU workflow
  runs only on changes to its relevant code, lock or study.

## Handover

Keep all [existing risk rules](M4.md), AUD 50 per independent
account, the failed historical comparison and every earlier negative
result. No new data collection, autonomous learning, promotion,
broker permissions, execution service, borrowing, live trading,
real money, deployment or recurring cost. Keep learning at 0/30 days,
qualification at 0/60 separate paper days and 0/500 legitimate trades.

In any future authorised evaluation, record closed and marked results
separately, show probability reliability by confidence range and
track failed sale attempts. Use fresh, previously unseen paired paths
for a new candidate. Preserve automatic tracking, charts, model
versions, visible gaps and restart reconciliation on every applicable
tab. No later milestone starts automatically.
