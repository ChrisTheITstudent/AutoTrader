# M12.3 acceptance review

## Decision for synthetic offline model evaluation

M12.3 closes only when Chris approves the exact reviewed closing
commit and it merges. The [owner protocol](../../CONTRIBUTING.md)
applies. The scope covers synthetic evaluation only. **Keep the
primary fixed. No model has qualified.** Adaptive lost at both
cost settings. An apparent advantage for Consensus was sensitive
to three early sales and to execution costs.

## What Chris can verify

Use [Profit lab > Competition](../USER_GUIDE.md#compare-competing-models).
Replay the earlier episodes or choose End to see the entire study.
All nine accounts receive the same observations at each decision.
Every episode restarts at AUD 50. Zero credit.

- At **Adaptive, Baseline, 10**, the selector followed Ensemble
  after reviewing earlier outcomes. The forecast was positive and
  the sale lost AUD 0.14688990. At 11 it selected Cash.
- At **Ensemble, Baseline, 12**, four completed sales in the previous
  six episodes had a mean absolute forecast error of AUD 0.08515016.
  The latest six contained three completed sales with an error of
  AUD 0.18324824. Both a forecast warning and a loss alert are visible.
- At **Consensus, Baseline, 36**, the highest probability group
  predicted about 88% wins on average. Only three of its five sales
  made money. At **Stress** this rule made no purchase.
- At **Adaptive, Stress, 36**, the realised total was negative even
  though the loss alert never appeared. There were too few sales close
  together to meet the alert conditions. Never treat silence as proof
  of profitability.

## Financial comparison

Mean net AUD per episode including conservative closing estimates.
The middle column keeps every baseline choice and applies the higher
costs. The last column changes forecasts and selection history to
match the stress scenario. The two stress columns answer different
questions. Do not add the balances or treat the means as daily returns.

| Model | Baseline | Same choices at higher costs | Stress |
|---|---:|---:|---:|
| Logistic | -0.00002619 | -0.00658510 | -0.00190676 |
| Cash | 0.00000000 | 0.00000000 | 0.00000000 |
| Hold BTC | -0.02689399 | -0.04580180 | -0.04580180 |
| Hold ETH | -0.02496901 | -0.04388726 | -0.04388726 |
| Ensemble | -0.00501350 | -0.01675071 | -0.01258514 |
| Forest | -0.00550169 | -0.01601335 | -0.01231355 |
| Consensus | +0.00137682 | -0.00190676 | 0.00000000 |
| Reversal | -0.02109967 | -0.02883519 | -0.02883519 |
| Adaptive | -0.00699380 | -0.01156124 | -0.00447609 |

### Completed sales and open positions

Realised totals below sum **completed** results for the same method
across independent trials. Profit factor divides gains by absolute
losses and is undefined without losses. Open includes missed sale
limits. Loss alerts count flagged episode endings, including
overlapping windows.

| Model | Baseline sold / open | Realised AUD | Factor | Alerts | Stress sold / open | Realised AUD | Factor | Alerts |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Logistic | 10 / 2 | +0.20416737 | 1.463 | 8 | 5 / 1 | +0.18958818 | 1.958 | 0 |
| Cash | 0 / 0 | 0 | Undefined | 0 | 0 / 0 | 0 | Undefined | 0 |
| Hold BTC | 0 / 36 | 0 | Undefined | 0 | 0 / 36 | 0 | Undefined | 0 |
| Hold ETH | 0 / 36 | 0 | Undefined | 0 | 0 / 36 | 0 | Undefined | 0 |
| Ensemble | 18 / 3 | +0.03799815 | 1.039 | 20 | 12 / 2 | -0.16248740 | 0.813 | 11 |
| Forest | 16 / 3 | +0.02042340 | 1.025 | 19 | 13 / 4 | -0.16802241 | 0.808 | 13 |
| Consensus | 5 / 1 | +0.28907627 | 2.824 | 0 | 0 / 0 | 0 | Undefined | 0 |
| Reversal | 12 / 2 | -0.60567904 | 0.107 | 24 | 10 / 4 | -0.66276647 | 0.053 | 23 |
| Adaptive | 6 / 0 | -0.25177697 | 0.360 | 8 | 3 / 0 | -0.16113931 | 0.473 | 0 |

Consensus made its three gains in episodes 1, 3 and 4. Episode 11
left 0.060 units unsold at a loss estimated at AUD 0.23951087.
That leaves AUD 0.04956540 across the 36 baseline observations
including the mark. Omitting **any one** of those three wins reverses
the sign. Recomputing the mean after dropping each observation in
turn gives a range from -0.00328188 to +0.00825932. This sensitivity check
uses the recorded decisions throughout.

Adaptive directly selected Cash 22 times at baseline and 25 times
under stress. The selected models declined another eight proposals
in each profile. The remaining six and three sales explain the
realised totals. Trading less reduced the stress loss relative to
the same baseline choices. Neither approach beat cash. A favourable
profit factor alone cannot qualify a model.

## Evidence and limitations

| Sprint item | Verified | Boundary |
|---|---|---|
| M12.3-01. Registry | [Version tests](../../backend/tests/test_competition_registry.py) cover registration, uniqueness, supersession, retirement, rollback and immutable primary and benchmark roles. | Reviewed algorithms only. Registry histories remain in memory. No promotion or deployment. |
| M12.3-02. Replay | [Full reproduction](../../backend/scripts/competition.py) rebuilds 36 fresh pairs, 2 costs and 9 ledger alternatives per pair and profile. | Each profile shares the same 36 episodes. The 648 outcomes reuse the same paths and earn zero qualifying trades. |
| M12.3-03. Selection | [Timing and replay tests](../../backend/tests/test_competition.py) check prior signals, matched histories, score calculations, cash fallback and refusal of changed checkpoints. | The selector is one fixed experiment. No fitting on new outcomes or permanent replacement. Recovery uses a trusted in-memory checkpoint and deterministic replay. |
| M12.3-04. Accounting | A separate arithmetic check matched all outcomes, fees, drawdowns, 72 selections, 648 loss flags and nine fixed-choice stress means. Forecast checks reused the frozen estimators. | Conservative open estimates remain uncertain. No account compounds. No statement about market performance. |
| M12.3-05. Dashboard | [Frontend tests](../../frontend/src/competition.test.tsx) and Linux Chromium covered rankings, probability ranges, forecast and loss warnings, all 18 model and cost combinations, keyboard, pointer and playback. Checked 20 widths from 320 to 1,366 pixels, missing or altered evidence and earlier tools. Refreshed ten screenshots. | A reviewed local copy is required. A running replay earns no credit. Windows runtime remains unverified. |
| M12.3-06. Acceptance | Compare [implementation verification](#implementation-verification) and the closing PR. Require the exact revision, owner approval, unchanged base and passing checks. | Automated self-review grants no human approval. |

## Implementation verification

[PR #107](https://github.com/ChrisTheITstudent/AutoTrader/pull/107) at
`f53bd57262730996226a09a3bd928726d991d624` merged at
[the reviewed implementation](https://github.com/ChrisTheITstudent/AutoTrader/commit/e1286ba9e273638823d1a4bf33d9179dee15b87a).
The [AI-assisted self-review](https://github.com/ChrisTheITstudent/AutoTrader/pull/107#pullrequestreview-6521798536)
and [PR checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52121565147)
cover 51 changed files. All 458 files match the reviewed implementation.

- Passed 2,055 backend tests including 19 PostgreSQL crash cases,
  60 frontend tests, the full competition rebuild, strict typing,
  lint, build, dependency audits and Compose controls.
- Fifteen earlier tests failed during local mock HTTP client setup
  because the inherited SOCKS proxy lacked optional support.
  Excluding that proxy setting for the isolated test process
  reproduced 2,044 passing regression tests. The ten new backend
  tests passed separately. CI covered one local PostgreSQL skip.
  One existing Starlette TestClient warning remains.
- Verified strict typing with native and Windows targets, the
  production frontend build and all 60 local frontend tests.
  Windows execution and real market profitability remain unverified.
- Confirm [main checks](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52122647046)
  independently and record them on the implementation PR before
  the closing merge. Verify the approved closing revision on main
  and keep the integration record on the closing PR.

## Handover

Preserve the [failed M4 validation](M4_ACCEPTANCE.md#historical-result-and-decision),
previous negative results, AUD 50 for each independent account and
every safety threshold. No additional collection, autonomous
learning, activation, broker connection, execution service, real
funds, deployment or recurring cost. M13 remains unstarted.

A future authorised trial must track [all tabs and charts](M13_MONITORING.md),
including inactive tabs, verified timestamps, model versions, selection
cutoffs, failed sales and recovery gaps. Show how often each proposed
rule had sufficient evidence for an alert. Preserve separate realised
and estimated results and compare only matched periods. Track the
effect of changing the rule separately from the cost of executing it.
Retain the [qualification requirements](../requirements/M0.md#simulation-accounts-and-qualification).
Learning stays at 0/30 accepted days, followed by 0/60 additional
paper days and 0/500 legitimate trades. A materially changed candidate
requires fresh evidence. No automatic transition.
