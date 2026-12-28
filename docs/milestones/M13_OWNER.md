# M13 - Your first test with live prices

Already using Paper accounts? Keep that session open. Use
[Horizon lab](../USER_GUIDE.md#compare-forecasts-in-horizon-lab) in
a separate window to see which positive outcomes the models missed.

For ongoing observation, simulation and research learning, use the
[forward dashboard](../USER_GUIDE.md#follow-paper-accounts-on-live-prices).
The original observation below is complete. Never restart it.

**Chris approved one read-only observation on his Windows PC.**
You can check whether live BTC, ETH and AUD prices reach the screen,
how often they arrive and what happens when an update is missing.
The session cannot trade, train a model or measure trading profit.
Chris confirmed that prices were visible. Do not repeat the session.
Use [Account replay](../USER_GUIDE.md#compare-the-recorded-session)
after the saved observation closes. The replay estimates the trades
each research account could have made. Its three-line chart follows
available cash, asset proceeds and total net worth. It cannot verify
actual fills or continue the feed.

## What is ready?

| Stage | Status |
|---|---|
| Owner decision | Approved for development and one local session of up to 30 minutes. Only Chris can start it. |
| Engineering checks | Use synthetic inputs to check the charts, warnings, isolation and shutdown. See the [sprint board](SPRINT.md#sprint-9-goal) and [observation guide](M13_OBSERVER.md) for verification evidence. |
| Windows observation | Completed with partial coverage. Keep the recording private. |
| Private comparison | Development approved. Twelve separate AUD 50 ledgers and delayed research updates work on synthetic fixtures. Check the [recording](M13_REPLAY.md) locally. |
| Forward operation | Chris approved the separate [Windows research session](M13_FORWARD.md). Windows verification is pending. No real money or qualification credit. |

## What to look for during the session

**Warning.** An old price can look current if the screen stops
updating. Never use this display to place an order. The timer
starts in the terminal. **Lock** and closing the page leave the
session running. To stop early, press **Ctrl+C** in the terminal.

1. Use the [Windows observation guide](M13_OBSERVER.md) for the reviewed version.
2. If the program requests an exchange login, trading key or payment, stop.
3. Check that **Market watch** shows **Live prices only**.
4. If you see a trading control or a simulated account, stop.
5. Use **Inspect readings** to compare all three charts at one time.
6. Select **Latest** to follow new readings.
7. Check the three price histories against the table below.
8. Keep the **Session code**, readings and screenshots private.
9. If the session stops early, do not start a second observation.

| Check | What it means |
|---|---|
| Price units | BTC/USDT and ETH/USDT show USDT per coin. USDT/AUD shows Australian dollars per USDT. A midpoint sits halfway between the bid and ask. It cannot confirm a sale. |
| AUD estimate | A coin price can stay available in USDT while its AUD estimate is missing. The estimate needs a valid conversion rate close enough in time to the coin price. |
| Source and age | Times use Brisbane time (AEST). Check the provider and the time of the market event. Receipt time tells you when the PC received it. A recent receipt can describe an older trade. |
| Health warning | A missing, stale, conflicting or future reading cannot supply a current price. Use the last valid time to see when the affected price was last available. |
| Coverage and gaps | Check how many two-second intervals had a usable price. Several intervals can use the same trade. If updates resume, the chart must leave the earlier gap visible. |
| End of session | The limit is 30 minutes, even when data are missing. A stopped session cannot start another observation automatically. |

## Why a separate display?

The [practice tracker](M11.md#m13-tracker-access) requires inactive
collectors. **Follow local** reads a recorded exercise. The
[one-time observer](M13_OBSERVER.md) uses the existing [M2 sources](M2.md)
separately. It leaves the practice checks and provider selection rules
in place. This approval excludes recurring collection and additional
sessions. It does not change AUD 50 per independent simulated account
or any safety threshold.

The previous five-minute Windows test ended. Its [M4 comparison](M4_ACCEPTANCE.md#historical-result-and-decision)
matched 17 of 148 decisions. It had no order ledger. Keep that failed
result and the original private files. The new price display cannot
reconstruct missing records or establish what a trade would have cost.

## What remains before I can watch it learn and simulate trades?

The forward simulator uses incoming market observations.
The funds, orders and fills stay simulated. Performance will
depend on the available prices, liquidity, fees and execution delays.
A price chart alone cannot establish profitability.

| Remaining work | Evidence needed before use |
|---|---|
| Establish reliable market evidence | Verify that original market events, local receipt times and decisions agree. Keep the M4 failure separate. Only the separate forward process may continue observation. |
| Connect the account histories | Check each account and version against the same observations. Verify pending and partial orders, charges, stops and recovery over continuous periods. A gap must stay visible on [every affected chart](M13_MONITORING.md#chart-behaviour). |
| Verify learning and performance separately | Agree how coverage, outages and trade identity count. Link each forecast to its model version and later verified outcome. Record learning progress and errors separately from gains, losses and costs. |
| Demonstrate sustained operation | Check the Windows host through browser closure, interruption, restart and loss of data. Show that no order repeats, no stop clears and no gap earns credit. The replay alone cannot establish unattended reliability. |
| Confirm the operating boundary | The owner approved all three research functions. Verify a safe start, pause and resume on Windows. Keep qualification and real orders disabled. |

## Account checks before operational simulation

Engineering also needs longer, repeatable recovery tests. The five
observations in [one continuation](M13_CONTINUATION.md) can verify
a short interval. They cannot establish coverage for a day.
Chris still needs to decide how a longer test should recognise one
continuous account and one unchanged candidate.

| Proposed check | What the rehearsal should demonstrate |
|---|---|
| Account identity | Link every observation to one account, run and strategy version. Compare accounts using the same market times. Keep balances and trade counts separate. |
| Coverage | State the expected observations and Brisbane day boundaries before a run. Mark an affected interval incomplete when required evidence is missing. A fresh value cannot repair the gap. |
| Restart | Verify the previous checkpoint, holdings, fees, reservations and stops before resuming. Withhold results when records conflict. A repeated delivery must count once. |
| Freeze | Record the chosen version and settings before the trial period. Keep the changing research account separate. Start fresh evidence after a material change. |

These are proposed operational tests. They do not define a production sampling
rate or permit any learning, collection, strategy activation or
operational simulation. Every synthetic rehearsal earns zero credit.

## When do the 30 and 60 days start?

The 30-minute price observation earns **zero learning days, zero
paper days and zero trades**. Neither period has started. There is
no verified start date for a qualifying trial. The forward research run also earns zero credit.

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
