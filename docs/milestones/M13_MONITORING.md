# M13 tracking and chart requirements

## M13.1 companion charts

[Horizon lab](M13_1.md) keeps the three account lines visible across
Learning, Accounts, Costs and Health. Use the account, cost profile
and observation time to compare with the original dashboard. The
selected forecast has its own market, period and model. Account
rankings use the original results. Predictions never update a balance.

Keep up to 120 recent two-second points. Retain older points in
10-second buckets up to an hour, 30-second buckets up to four hours
and two-minute buckets up to a day. Each bucket uses the latest point.
Preserve breaks between segments. Sampling can hide intrabucket highs
and lows. Use the original run for exact decisions. The learning
cursor covers the latest 32 scores and shows actual elapsed time.
Check the time and status. An active source older than six seconds
is stale. A paused source supplies history only.

## Account value at a glance

Keep **available AUD**, **total net worth** and **total asset value**
together on one AUD scale while the owner reads other views. Show
the selected independent account, profile and observation time.
Deduct reserved buy cash only from availability. Include it in
net worth. Value holdings at estimated net sale proceeds. Show
missing marks as gaps. Distinguish current and inspected times.

The [private replay](M13_REPLAY.md) and [practice tracker](../USER_GUIDE.md#follow-the-synthetic-tracker)
exercise this display with recorded and synthetic histories respectively.
The [forward display](M13_FORWARD.md) keeps the same lines across tabs
as observations arrive. A display cannot operate the feed or grant credit.

Chris requested [monitoring across all tabs](https://github.com/ChrisTheITstudent/AutoTrader/pull/98#issuecomment-8118155893).
[M13 engineering](M13.md) uses synthetic tests. Chris approved
[one Windows observation](M13_OBSERVER.md) with live public prices.
It shows synchronised price histories, source availability, gaps
and age. The subsequent approval covers the isolated paper writer,
ongoing observation and learning. Native Windows acceptance, longer
monitoring, complete evidence and qualification remain open.

[Owner testing](M13_OWNER.md) requires actual incoming prices. Keep
price status separate from simulation results. The [new chart](../USER_GUIDE.md#inspect-the-next-interval)
shows a verified synthetic interval after a late confirmation. It
does not meet the requirement for live tracking across all tabs.

## What the synthetic tracker can establish

[Open the tracker in Accounts](../USER_GUIDE.md#follow-the-synthetic-tracker).
Preview the bundled history or follow a separately started local
publisher through [M11 protected reads](M11.md#m13-tracker-access).
The requirements below remain the checklist for a future authorised
trial. A synthetic test can only demonstrate the behaviour it exercises.

| Area | Sprint 1 scope | Still required for a forward trial |
|---|---|---|
| Accounts | Show successive points of the reviewed M7 ledger. Compare six separate AUD 50 simulations. | Reconcile each frozen version against original time-stamped market, order, cost and stop evidence. |
| Continuity | Follow a verified journal independently of the browser. Practise interruptions and sampling changes. | Establish coverage, outage accounting, duplicate handling and restart continuity for the entire trial. |
| Models | Keep Learning and Profit lab separate. Inspect [market costs](M12.md), [exit choices](M12_1.md), [machine learning](M12_2.md) and [competition](M12_3.md) on synthetic records. | Link each decision, forecast and verified outcome to the same account, model and period. |
| Progress | Keep all cadence and qualification exercises at zero actual credit. | Verify accepted learning days and subsequent paper evidence for one frozen candidate. Retain all gates and explicit owner control. |

The three M7 windows each contain 44 observations spanning just
under 24 hours. They cannot provide a rolling day or week of account
history. The chart spaces observations equally, even as their time
intervals change. A request becomes visible only after a confirmed
fill. A stop drill tests the display. An operational tracker still
needs continuous order and stop records, including pending requests
and each partial or refused fill.

## What Chris should see

- One overview compares all accounts side by side. Automatically
  refresh status and the last verified update for every tab, including
  accounts outside the current view. Never total the simulated balances.
- On each trading tab show simulated starting capital of AUD 50,
  available cash, open positions, conservative equity, realised profit,
  open gains or losses, costs, return, drawdown and exposure. Show
  profit per minute, hour, day, week and since the run began. Keep
  potential and projected results separate. Show unavailable when
  there is insufficient history.
- Show completed trades, winning and losing trades, win rate, average
  result and profit factor when defined. Separate orders, fills,
  partial fills, refusals, missed opportunities and qualifying trades.
  Each transaction should reveal time, quantity, price, fees, outcome
  and reason. Show strategy version and risk or stop state.
- Show progress for Learning and validation error over time. Keep
  changing model weights and forecast accuracy separate from account
  returns. Mark trading metrics inapplicable to a study without a
  ledger. Cash and passive accounts keep their own histories.

For a future authorised model account, link a forecast to its version,
asset, decision time and intended sale time. Compare it with a verified
outcome only when the evidence is complete. Show the number of missing
outcomes alongside forecast errors. Keep the hypothetical result of a
skipped proposal out of profit and trade counts. The [ML lab examples](../USER_GUIDE.md#compare-machine-learning-accounts)
restart at AUD 50 each episode and cannot supply ongoing account history.

## Follow a primary and its challengers

For a future authorised comparison, identify the frozen primary and
each approved challenger before the period begins. Use separate
ledgers on the same timestamped evidence, including the cash and
passive benchmarks. Compare identical periods and cost assumptions.
Label stress scenarios separately. Show the effect of higher costs
on unchanged decisions separately from the effect of changing the
decision. Show elapsed coverage and the number of completed trades
alongside any ranking. A lead based on one unsold gain should be
easy to identify.

For each model, group forecasts by probability range and compare
the predicted and observed frequencies of profit. Show the number of
verified outcomes and how many were missing. Link an alert to its
reference period and recent errors. Show [how many comparisons](M12_3.md#deterioration-and-recovery)
had enough verified outcomes for that test. Where none qualify,
show insufficient evidence. If a rule chooses between models,
log the rule version, available alternatives, selection reason and
evidence cutoff before evaluating the result. A later market label or
fill cannot justify an earlier choice.

Keep changes in ranking separate from decisions to replace the
primary. Retain the losing records and versions after retirement or
rollback. Reconcile outstanding positions and stops before resuming.
An alert or strong challenger result can trigger review only. A changed
candidate needs fresh forward evidence and cannot inherit another
version's days or trades. The [Competition replay](../USER_GUIDE.md#compare-competing-models)
allows practice with this comparison and earns zero credit.

## Chart behaviour

1. Update the selected account automatically. Show the AUD 50 reference
   line, buy, sell and stop markers and details on selection. Switch
   between equity, net profit or loss and drawdown. Offer short ranges
   through all available history. Let Chris inspect an older point and
   return to the latest verified one.
2. Overlay selected accounts on a shared time axis using the same
   verified inputs and compatible periods. Distinguish a conservative
   mark from a realised result. Never rank accounts on unmatched data.
3. Show the latest verified timestamp, data age and connection state.
   Leave an explicit gap when coverage is lost. A flat line implies
   an observed unchanged value. Avoid extending a line across an outage.
   Recheck freshness after sleep and mark stale results promptly.

## Inspect a simulated exit

For any separately approved exit rule, make its history available on
each applicable account tab. Select a review to see the rule version,
decision time, last verified net estimate, peak seen so far and reason
to hold or request a sale. Show the active target, trailing floor or
estimated benefit of waiting when the rule uses one. Keep estimates
separate from the account's realised result.

Mark the request and each confirmed fill at their own times. Explain
refusals, stops and remaining quantities. If a price, conversion rate
or order status goes missing, leave a gap in the affected chart and
keep the open quantity visible. Reconcile pending requests before
showing a position as closed after restart. Count a confirmed fill
once even if the first reply was lost. The [offline example](../USER_GUIDE.md#compare-exits)
can show what happened after a sale. A current decision must never
display a later peak as though it were already known.

## Market coverage on every account

Use a distinct venue, instrument, quantity rule and quote currency for
each position. Preserve the market and conversion timestamps behind
each AUD value. USD and USDT cannot substitute for each other. Separate
scheduled closure, trading halt, missing price and stale conversion.
If a required holding cannot be valued, show the last verified time and
an explicit gap in current equity and profit. Never drop the holding,
assume an unchanged value or join lines across missing observations.

A future tracker must reconcile holdings, costs, cash, relevant
corporate actions and all stops after reopening or restart. Align the
comparison with the same verified observation periods. Include health
for each leg even when another account remains current. The M12 cost
bars are standalone examples. Never count them as fills, profit or
qualification. No new market is authorised for ongoing observation.

## Continuity across Brisbane midnight

The [synthetic recovery cases](M13_BOUNDARY.md) preserve the difference
between the latest account state and a valid daily return. A future
display should show an unverified day boundary beside its last verified
time and current exposure. Withhold dependent period results and any
ranking that spans the gap. Retain verified fills, fees and open lots.
Do not silently switch to a new account, release a suspension or infer
a daily opening balance from a later price.

The [isolated midnight study](M13_PROTOTYPE.md) retains the last
verified close separately from full-period performance. A future
monitor must show the covered interval and distinguish an open lot's
estimated exit value from realised cash. The study has no dashboard
feed, qualification authority or access to a running account.

The [synthetic M4 and M6 exercise](M13_INTEGRATION.md) processes the
previous day's close before any new-day price with the same timestamp.
A future chart must preserve that order. Show the first close as the
next opening. Do not count a closing record as a fill or include a
price after the final close in the result. The exercise supplies no
data to the tracker.

The [Midnight viewer](../USER_GUIDE.md#inspect-the-midnight-chart)
in Profit lab demonstrates the required ordering with a saved file.
Records 14 and 15 have the same Brisbane time. A chart selection
changes only the inspection point. The two-day result always refers
to the full example. Missing values break the line. A future trial
still needs independently verified records for each ongoing account.

The [Orders view](M13_ORDERS.md) keeps the close at record 9 separate
from the same-time update at record 10. In the higher-cost examples
the answer can arrive at record 11. The selected record and the
result for the entire window have separate displays. The dashboard
must retain unresolved quantities and distinguish available cash
from confirmed cash. The examples are local and read-only.

The [later evidence](M13_LATE.md) view shows event, receipt and
confirmation times separately. It never changes the order displayed
at the original time. A future tracker must retain this distinction
on every account and withhold any period that includes a gap.

[Adaptive exit comparison](M13_ADAPTIVE.md) distinguishes review
time, request and fill. It uses a local file. Preserve the future
automatic status, account charts, profit, fees, holdings, trades
and progress on all tabs. A faster experimental review must never
imply a faster feed, a completed sale or additional credit.

## Checks before any future trial

Use synthetic tests first. Switch tabs during activity, close the
browser, interrupt updates, inject delayed and duplicate observations,
restart the local service and reopen the dashboard. Verify continuity
by account, journal and frozen version. Check that no trade is repeated,
no stop resets, no outage receives assumed credit and no old values
appear current. The future paper process must be independent of the
browser. No remote access or uptime promise is implied.

Require at least 30 accepted learning days, freeze the candidate, then
require at least 60 additional paper days and 500 legitimate simulated
trades. Keep every [qualification requirement](../requirements/M0.md#provisional-live-gate).
Define coverage, outages, trade identity and restart reconciliation
before any future run. A new material version needs fresh evidence.
There is no automatic transition to live trading. See the
[walkthrough](../USER_GUIDE.md#how-i-would-use-this-in-m13).
