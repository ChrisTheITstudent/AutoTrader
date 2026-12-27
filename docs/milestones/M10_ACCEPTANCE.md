# M10 acceptance review

## Decision for the synthetic offline dashboard

**M10 closes only when Chris approves this reviewed revision and it
merges.** The [owner protocol](../../CONTRIBUTING.md) reserves the
decision for Chris. The milestone covers a customisable, local,
read-only display of synthetic evidence. You can inspect the
same account at different times, compare alternatives and practise
the future qualification review. No version is activated. No M11
implementation or M13 trial starts with this decision.

## What Chris can verify

Open the [user guide](../USER_GUIDE.md#check-the-screen).
At the close of Continuation, Primary has equity of AUD 50.1171,
Stress has AUD 50.0773 and Cash still has AUD 50.0000. In Reversal,
Primary ends at AUD 49.7491. Those balances belong to different
accounts or windows. No capital is pooled. At the end of Continuation,
BTC hold has AUD 50.1357 of equity but no realised gain. It still
holds the asset.

The [M13 walkthrough](../USER_GUIDE.md#how-i-would-use-this-in-m13)
shows 30 illustrative learning days, 60 separate paper days and
480 simulated closes at day 90. Day 95 reaches 500 example closes.
Actual counters remain at **0 of 30 learning days, 0 of 60 paper
days and 0 of 500 legitimate simulated trades**. Nothing here proves
profitability or qualifies an account for real funds.

## Evidence against M0

The [sprint](SPRINT.md#m10-sprint-goal) addresses [dashboard and audit](../requirements/M0.md#dashboard-and-audit)
and the approved [simulation accounts and qualification](../requirements/M0.md#simulation-accounts-and-qualification)
within the synthetic scope.

| Work | Evidence checked | Limits |
|---|---|---|
| M10-01. Source records | [M7 projection](../../backend/scripts/dashboard_demo.py) and [M9 study](../../backend/scripts/dashboard_research.py) reproduced the committed fixtures from their pinned reports. Both digests must match before the account view opens. | The reviewed bundle is the trust boundary. No arbitrary import or runtime ledger writer. |
| M10-02. Isolated accounts | [Replay checks](../../frontend/src/replay.test.ts) reconcile 792 post-event marks in 18 account-window records. Switching tabs while playing preserves the common cursor and holdings. The M9 study shows the fitted weights and forecast drift separately. | Two idle accounts share the same journal digest. Keep account, window and rule version with it. Records are fixed examples. |
| M10-03. Display settings | [Layout checks](../../frontend/src/layout.test.ts) and browser tests cover reordering, add, hide, restore, widths, precision, rows, per-tab persistence, reset and denied storage. | Settings stay in the local browser. Split widgets need available space and an adjacent split widget. No shared or remote profiles. |
| M10-04. Accounting | [Ledger checks](../../backend/tests/test_dashboard_demo.py) cover 34 fills and 18 decisions to enter or abstain. Compared open values, exits, weekly unavailability, costs, drawdown and exact account exports. | No partial or rejected fills on these windows. AUD exports are for practice. No tax filing or production audit service. |
| M10-05. Progress | [Rehearsal tests](../../frontend/src/rehearsal.test.ts) exclude a duplicate, different account, changed version and unfilled order. [Research tests](../../frontend/src/research.test.ts) preserve zero credits and distinguish matched choices from refitting. | No learning, real-time observation, approved forward evidence, eligibility decision or activation. |
| M10-06. Faults | Changed fixture bytes were rejected. Unavailable digest support hid accounts. An interrupted or stalled local API hid old diagnostics. Recovery restored local values. Accounts and Profit lab made no API requests. | Loopback only. No remote access, user authentication, continuous resource monitoring or public deployment. System diagnostics require the separate local API. |
| M10-07. Guidance | Refreshed [user instructions](../USER_GUIDE.md), nine screenshots, [developer notes](M10.md), [profit guide](M3_PROFIT.md), architecture, security and M9 handover. Updated [future guide review](../../AGENTS.md#milestone-documentation). | Tested in Chromium on Linux. First use on the owner's Windows computer is still unverified. |
| M10-08. Review | Engineering checks and the implementation record below cover this bounded scope. The closing PR carries its own CI and decision. | Explicit approval of the reviewed closing commit is required. |

## Implementation and review

- [PR #97](https://github.com/ChrisTheITstudent/AutoTrader/pull/97)
  at `2d88882d2d8f873e4f555104d3ec2fc1e3c6767c` merged at
  [the reviewed tree on main](https://github.com/ChrisTheITstudent/AutoTrader/commit/56cce6f00719da16a87f9e3e05903c0cd0ba4f4b).
  The complete diff and all 50 changed files matched. See [PR CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52091824136)
  and [main CI](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52092730768).
  Reviews are AI-assisted self-reviews.
- PR CI passed 1,900 backend tests (including 19 PostgreSQL crash
  cases) and 31 frontend tests. The build, dependency audits and
  Compose recovery checks also passed. The full isolated local suite passed 1,899 backend
  tests with one skip for absent PostgreSQL binaries. The existing
  Starlette TestClient deprecation warning remains. Ruff, strict
  native and Windows-target typing and the local frontend suite passed.
- Chromium checks covered widths from 320 to 1,920 pixels, keyboard
  controls, replay, exports, settings, recovery and the separate
  progress example. Corrected the opening chart colour when the
  closing sign differs and added a five-second timeout for stalled
  diagnostics. Rechecked both cases. No Windows runtime, historical
  retest or collection was performed.

## Controls carried forward

Preserve AUD 50 simulated capital per independent scenario, the 0.5%
estimated loss limit per trade, 2% daily suspension and 10% peak
drawdown stop. Keep all [exposure limits](M4_ACCEPTANCE.md#m4-decision-for-the-offline-simulator),
including the 50% cap and AUD 25 ceiling. Retain all provider,
execution, recovery and emergency controls. Keep the original
historical evidence, [failed M4 comparison](M4_ACCEPTANCE.md#historical-result-and-decision),
[M7 losses](M7_ACCEPTANCE.md#what-the-tests-showed) and
[M9 no-change decision](M9_ACCEPTANCE.md).

No live trading, real funds, broker connection, spending, borrowing,
shorting, leverage, new collection, autonomous learning or ongoing
optimisation. Before any separately authorised forward trial, define
coverage and outage handling and recalculate progress from durable,
version-specific records. All [performance and approval requirements](../requirements/M0.md#provisional-live-gate)
remain in force.
