# M13 tracking and chart requirements

Chris requested [monitoring across all tabs](https://github.com/ChrisTheITstudent/AutoTrader/pull/98#issuecomment-8118155893).
This is a future design for a separately authorised paper trial. M10
replays fixed synthetic records. M11 checks only the private local
service. [M12](M12.md) illustrates market costs in Profit lab. These examples never start M13. An updating display grants no authority
to place orders, train a model or collect data.

## What Chris should see

- One overview compares all accounts side by side. Keep a status and
  last verified update visible for every tab, including accounts
  outside the current view. Never total the simulated balances.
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
