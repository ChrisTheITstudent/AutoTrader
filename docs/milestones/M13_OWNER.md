# M13 - Readiness for a dashboard with live prices

**Owner testing starts with live market data.** Engineering handles
synthetic checks. Chris does not need to install or test a replay.
The current dashboard cannot display a running account driven by
new prices. No forward trial has started.

## Why the dashboard cannot use a live feed today

The [M2 adapters](M2.md) can read public market data. The earlier
approval covered one five-minute Windows observation. That run ended.
The [M4 comparison](M4_ACCEPTANCE.md#historical-result-and-decision)
matched 17 of 148 decisions. It cannot support a claim about trading
performance. Keep the failed result. Do not reconstruct missing data.

[Local practice](M11.md#m13-tracker-access) requires inactive
collectors. The [application](../../backend/app/main.py) checks this
at startup and on tracker reads. **Follow local** follows a recorded
exercise. Switching on a collector in that profile would invalidate
the check. A fresh price is also insufficient to establish a fill,
an account balance or a model result.

## Next decision for Chris

Consider a separate, **read-only Windows observation dashboard**.
The proposal below requires approval before implementation. Starting
collection is a separate decision. No service starts with this guide.

| Proposed boundary | What the first test should show |
|---|---|
| Start and stop | Chris starts one local session. Stop on request or after 30 minutes, whichever comes first. No scheduler, automatic restart or background subscription. |
| Public inputs | Existing free public BTC/USDT and ETH/USDT sources and USDT/AUD references only. Show the source, pair, observed time, receipt time and age. No credentials, paid service or account access. |
| Screen | Label the view **Live prices only**. Show both price histories, source health, coverage and the last verified point in Brisbane time. Keep balances, decisions and performance from replays out of the live view. |
| Interruptions | Display a gap on missing, stale or conflicting evidence. Withhold any affected conversion. Resume at the next valid point without filling the gap. Show when the session ends. |
| Evidence | Keep a separate bounded local record of original events, receipt times, repeated confirmations and decisions on availability. Check it offline against what the screen displayed. Preserve old evidence. Do not upload raw data. |
| Isolation | Keep the existing practice guard. Use a separate authenticated local reader. Prove it cannot place an order, alter a balance, train a model or earn credit. Test refusals and shutdown before connecting. |

Approval for this view would not approve operational paper trading,
ongoing data collection or learning. The display needs no trading
keys. A price-only test cannot produce meaningful simulated profit
and loss. That needs a separate account engine with verified fills.

## What remains before I can watch it learn and simulate trades?

A future forward simulation would use incoming market observations.
The funds, orders and fills would stay simulated. Performance would
depend on the available prices, liquidity, fees and execution delays.
The separate experiments above cannot establish profitability.

| Remaining work | Evidence needed before use |
|---|---|
| Establish reliable market evidence | Resolve the [failed historical comparison](M4_ACCEPTANCE.md#historical-result-and-decision). Only 17 of 148 decisions matched. The original run had no order ledger. Keep the failure on record. Additional collection needs separate approval. |
| Connect the account histories | Check each account and version against the same observations. Verify pending and partial orders, charges, stops and recovery over continuous periods. A gap must stay visible on [every affected chart](M13_MONITORING.md#chart-behaviour). |
| Verify learning and performance separately | Agree how coverage, outages and trade identity count. Link each forecast to its model version and later verified outcome. Record learning progress and errors separately from gains, losses and costs. |
| Demonstrate sustained operation | Check the Windows host through browser closure, interruption, restart and loss of data. Show that no order repeats, no stop clears and no gap earns credit. The replay alone cannot establish unattended reliability. |
| Obtain separate operating decisions | Chris must approve the data scope, learning and operational paper trading before each can start. No current approval activates a rule or authorises these services. |

## Account checks before operational simulation

Engineering also needs longer, repeatable recovery tests. The five observations in [one continuation](M13_CONTINUATION.md)
can verify a short interval. They cannot establish coverage for a day.
Chris still needs to decide how a longer test should recognise one
continuous account and one unchanged candidate.

| Proposed check | What the rehearsal should demonstrate |
|---|---|
| Account identity | Link every observation to one account, run and strategy version. Compare accounts using the same market times. Keep balances and trade counts separate. |
| Coverage | State the expected observations and Brisbane day boundaries before a run. Mark an affected interval incomplete when required evidence is missing. A fresh value cannot repair the gap. |
| Restart | Verify the previous checkpoint, holdings, fees, reservations and stops before resuming. Withhold results when records conflict. A repeated delivery must count once. |
| Freeze | Record the chosen version and settings before the trial period. Keep the changing research account separate. Start fresh evidence after a material change. |

These are proposed tests. They do not define a production sampling
rate or permit any learning, collection, strategy activation or
operational simulation. Every synthetic rehearsal earns zero credit.

## When do the 30 and 60 days start?

You can inspect the replay **before either period begins**. The
waiting periods apply to a future candidate. There is no verified
start date for that work.

1. After approval and setup, observe at least **30 accepted learning
   days**. Check coverage and missing outcomes. Time with a browser
   open does not count.
2. Choose one candidate and freeze its version and settings. Start
   its separate forward paper record with AUD 50 and zero credit.
3. Require **at least 60 further accepted paper days and 500 legitimate
   simulated trades** for that frozen version. Never force trades or
   pool different accounts to reach the count.

The earliest possible review is after 90 accepted days. Gaps,
insufficient trades or changes to the candidate can delay it. The
[other requirements](../requirements/M0.md#provisional-live-gate)
include positive net performance after costs, a profit factor of at
least 1.3, stress tests, benchmark comparisons and independent safety
checks. No result can automatically start live trading.
