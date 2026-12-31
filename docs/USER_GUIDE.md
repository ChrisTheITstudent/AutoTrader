# AutoTrader AI on Windows

**M13 · 31 December 2026**

## Start Trial D with Horizon Lab

**Keep all earlier runs closed.** Trial C stopped before publication.
Preserve the original programs, folders, checkpoints and stop markers.
Never retry an old start. Trial D uses fresh simulated AUD 50 accounts.
It imports no earlier funds, trades or learning. It cannot place real
orders or grant qualification credit.

**Use two private, standard PowerShell windows.** Use the same local
Windows profile. Check that ports 8765 and 8766 are free. Allow at least
2 GiB free after setup. Close unnecessary workloads if the PC is busy.
Do not update the old programs. The new launchers use two fresh checkouts.

1. In the first window, run the reviewed **Trial D paper** block once.
2. Wait for **Horizon Lab prepared** and then **Forward paper only**.
3. [Open Paper accounts](#open-paper-accounts) on port 8765.
4. Check that prices and the observation count advance.
5. In the second window, run the matching **Trial D Horizon** block once.
6. Wait for **Horizon lab only**. Check the second code privately.
7. Type `http://127.0.0.1:8766/` in a separate browser tab.
8. Use only the lab code on this page. Select **Open lab**.
9. Check **Following**. Compare the same observation, profile and account
   in both displays. A difference in the time can change the value.
10. In **Strategies**, select a **Strategy horizon**. Check both profiles.
    All ten intervals run together. The selector changes only the display.

![Trial D synthetic example with a 30 second horizon and four independent accounts.](images/trial-d-horizons.png)

The paper program alone collects prices and saves decisions. The lab
rebuilds its studies from verified paper events in memory. It can take
time to catch up. The first **Provider storage busy** notice records a
missed observation. Check that further observations arrive. If the paper
display slows, press **Ctrl+C** once in the lab window only. Check the
paper display again. A lab failure cannot authorise another paper start.

If a launcher or guard stops, preserve all files. Do not retry. For a
paper stop, follow the [stop procedure](#if-the-paper-process-stops-unexpectedly).
For a lab failure, check the paper terminal. Share only the diagnostic
JSON line. Never share codes, file paths or terminal images.

## Start Trial C

**Historical only.** Preserve `%LOCALAPPDATA%\AutoTrader-M13-Trial-C`.
The old launcher has no recovery path. Do not start it again.

## Start Trial B

**Historical only.** Trial B stopped. Preserve its checkout and
`%LOCALAPPDATA%\AutoTrader-M13-Trial-B`. Never rerun its handover.
The [current trial](#start-trial-d-with-horizon-lab) checks these files at startup and
during operation.

## Continue Trial A

The [supervised continuation](milestones/M13_LINKED_PAPER.md) stopped.
Keep its folder, the separate claim and both parent copies. Do not
repeat the continuation, recovery or first-start commands.

## Start with Trial A

**Trial A stopped during its first stability check.** Keep Trial A
and Horizon lab stopped. Preserve the entire `AutoTrader-M13-Trial-A`
folder and the program that created it. Do not install a change into
that program. Follow the [unexpected stop procedure](#if-the-paper-process-stops-unexpectedly).
Wait for a new handover before any launch.

**Warning.** Leave the earlier simulation stopped. Keep its program,
`%LOCALAPPDATA%\AutoTrader-M13-Forward-v1` and both checkpoints intact.
Do not run an earlier start or recovery command.

The original first-start procedure is retained for reference only.

1. Start [Paper accounts](#open-paper-accounts) alone with the reviewed
   **Forward** command for Trial A. Use it once.
2. Check **Run** and **Started** for a new identifier and start time.
   Keep these details private.
3. Check that **Last update** advances as prices arrive.
4. Check **Observations** and **Eligible for comparison**. The counts
   can differ if an observation lacks usable prices.
5. Check **Learning** in **Baseline** and **Stress**. Research updates
   start at zero and need eligible observations before they increase.

Trial A stores its own history in `%LOCALAPPDATA%\AutoTrader-M13-Trial-A`.
It starts each of the twelve accounts in each profile with AUD 50.
It imports no earlier positions, balances, fills or learning. A strategy
can act before you first open its dashboard. **Cash** stays at AUD 50.

Keep the lab closed for the first stability check. If the trial stops,
follow the [unexpected stop procedure](#if-the-paper-process-stops-unexpectedly).
Never repeat the first start to recover a session.

## Compare the four research strategies

**Trial D.** Select **Control** for the original four strategy timings.
The new **Strategies** tab is separate from the twelve paper accounts
in the simulator. The following images use invented prices.

![Four hypothetical accounts with net returns, paid fees, loss overruns and current position checks.](images/horizon-strategies.webp)

**Baseline** and **Stress** each have four independent AUD 50 control
accounts and four additional accounts for each of ten intervals. Each
fixed interval requires eight scored forecasts and a current net forecast
above 0.10% on the selected coin. The strategy and risk checks still apply.
Gaps can delay the first score. The time limit does not guarantee a sale.
The lab tests the same observations under different fees and delays.

| Strategy | What it tests |
|---|---|
| Bottom Reversal | Buy after a dip and two rises. Test a recovery towards the earlier price. |
| Peak Exit | After a gain, request a sale on two consecutive declines. |
| Dynamic Trailing | Raise the exit floor as net gains increase. Allow for recent price variation. |
| Adaptive Entry and Exit | Compare forecasts after recent errors. Combine the selected time limit with peak and trailing exits. |

**Net P&L** includes paid fees and estimated sale costs. Do not
deduct fees again. **Position P&L** estimates the result if the current
holding could be sold now. The **Loss budget** starts at AUD 0.25 for
an AUD 50 account and can change for later purchases.

**An exit can fail or fill late.** A loss trigger requests protection.
It cannot guarantee a maximum sale loss. An **Overrun** means a closed
trade lost more than its budget. For example, a loss of AUD 0.36 with
a budget of AUD 0.25 has an overrun of AUD 0.11. A dash can indicate
a missing value or no position. The [strategy rules](milestones/M13_STRATEGIES.md)
explain each decision and its limits.

## Compare all ten horizons

**Separate offline report.** You can open a synthetic HTML
report in your browser. It contains invented prices and needs no login.
Do not run an earlier handover to obtain the comparison.

![Independent accounts by strategy and forecast horizon. The lower rows need more observations.](images/horizon-comparison.png)

1. Check the **Synthetic data** or **Paused copy** label.
2. Select **Baseline** or **Stress**.
3. Select a strategy and forecast interval. Use the arrow keys to move.
4. Compare net profit, fees, completed trades, worst drawdown and loss
   overruns. An open holding can still change value.
5. Check the forecast counts for BTC and ETH. Compare the original
   strategies and benchmarks at the bottom of the report.

**Warm-up** means there are too few scored forecasts. **No signal**
means the entry conditions did not coincide. **No fill** means a signal
did not produce a purchase. **Unpriced** means the current value is
unknown. Do not treat a missing result as zero profit.

The [comparison guide](milestones/M13_COMPARISON.md) explains the
80 experiments and the separate checks for a verified paused copy.

## Compare forecasts in Horizon lab

**Historical only.** Use the [paired Trial D procedure](#start-trial-d-with-horizon-lab).
Do not start the Trial A commands described below.

Use Horizon lab to compare ten forecast periods from five seconds
to four hours. It reads the Trial A paper accounts and rebuilds
research from verified prices. A forecast in this lab cannot change
the running simulator, submit orders or earn qualification credit.

**Warning.** Trial A has not passed the stability check. Keep the lab
closed. Use the lab only after a new handover and a successful check.
Keep both terminals and their codes private. Never enter an exchange
password or an API key. Leave Trial A running. Closing the lab cannot
stop the simulator.

1. Check for at least 2 GiB of free disk space. In a second local
   PowerShell window, use the reviewed **Lab** command for the same
   revision. See the [setup checks](milestones/M13_1.md#protect-the-active-run).
2. Wait for **Horizon lab only**. Type `http://127.0.0.1:8766/` in
   your browser address bar. Check the port before entering the code.
3. Enter the code from the **lab** terminal. Select **Open lab**.
   Do not use your paper dashboard code. The lab code changes hourly.
4. Wait for the lab to verify the saved history. A long history can
   take several minutes. Check **Following** and the latest time.
   **Paused** or **Stale** means you are looking at earlier evidence.
5. Select **Baseline** or **Stress**. Select an account and a history
   range. The three-line chart stays visible across tabs. It shows
   the selected account’s latest net worth, available AUD and asset
   value. A separate profit chart in **Accounts** makes small changes
   easier to see. A gap breaks the line. Earlier points are sampled.
6. Select **Learning**. Choose a market, horizon and model. The lab
   grades this choice independently of the account shown above.
7. Select **Lock** when you leave the screen. Press **Ctrl+C** once
   in the **lab** terminal to close only the companion.

The three lab examples below use invented prices. Your results will differ.

![Forecast and error charts with the condition, horizon and model comparisons.](images/horizon-learning.webp)

### Read the learning results

**Next target** counts down to the next example due, including warm-up.
A forecast needs a later valid observation. On a regular two-second feed,
the five-second forecast normally has a six-second result. The lab
does not invent a price between samples. The cursor under the two
charts shows the actual elapsed time. Use the arrow keys on the slider
to inspect the last 32 scored predictions. Choose **Latest** to resume.

- **Predicted vs actual** compares net returns after estimated costs.
  One basis point (bp) is 0.01%. A result of 20 bp means 0.20%.
- **Learning progress** compares the model’s average error with an
  unchanged-price estimate that includes the same costs. Lower is
  better. A falling error can also mean quieter price movements.
- **Opportunities by market condition** counts profitable outcomes
  the model identified or missed. A false signal predicts a gain when
  the outcome is zero or negative. If every outcome is unprofitable,
  always waiting also scores 100%. Compare the return on positive
  signals with the result of leaving the funds in cash.
- **Compare horizons** shows results for one market and model. Check
  how many forecasts were scored before comparing errors. With regular two-second prices,
  the first four-hour score takes just over eight hours from the start
  of usable history. A gap can delay it further.
  Different periods overlap and can share prices. A dash means unavailable.

### Check results, costs and health

- **Accounts** ranks the trial's accounts by net profit
  after estimated exit costs. Check the selected account’s reasons below
  the table. A wait, a blocked request and a missing price have different
  meanings. A forecast never guarantees a fill.
- **Costs** compares the same fill times, quantities and prices under
  different fee assumptions. Maker pricing assumes the same fills were
  possible. The immediate USDT estimate excludes currency conversion
  at both ends. The account comparison includes the cost of starting
  with AUD and valuing any remaining USDT. Retaining USDT adds currency
  exposure. Check fees and fills alongside net results.
- **Health** shows the recorded time span, missed intervals, eligibility,
  lab uptime, ledger size and free disk space. Preserve the trial
  folder if a check fails. Never reset a balance to resume a run.

![The selected account with the profit chart and original account rankings.](images/horizon-accounts.webp)

![Matched fee assumptions and retained USDT estimates for the same fills.](images/horizon-costs.webp)

If the lab reports an error, preserve the original files. Check the
[recovery instructions](milestones/M13_1.md#protect-the-active-run).
Do not run a second copy of the paper simulator.

## Follow paper accounts on live prices

Choose **Paper accounts** to see what each strategy would buy or sell
as public prices arrive. The prices come from the market. The money,
orders and fills are simulated. Each strategy starts with its own
**AUD 50**. No money moves between accounts.

Only the [forward simulator for Windows](milestones/M13_FORWARD.md)
has approval for ongoing public observation, paper trading and automatic
research updates. You start it on your PC. It cannot send an order to
an exchange. It cannot qualify a strategy for real trading.

| If you want to… | Use… |
|---|---|
| Compare ten intervals in Trial D | [Horizon Lab](#start-trial-d-with-horizon-lab) |
| See accounts change as prices arrive | [Open Paper accounts](#open-paper-accounts) |
| Inspect the original 30-minute recording | [Account replay](#compare-the-recorded-session) |
| Practise with invented data | [The offline dashboard](#your-first-practice-session-on-windows) |
| Pause collection and keep the history | [Pause](#pause-and-resume-the-simulation) |
| Block this run permanently | [Emergency stop](#stop-the-simulation-permanently) |

### Open Paper accounts

**Use only the Trial D handover.** Do not repeat an earlier command.

**Warning.** Closing the browser leaves observation, simulation and
research running. There is no 30-minute time limit. Keep the PowerShell
window and the saved records private. Never enter an exchange password,
account details or an API key. If the address or screen differs from
the steps below, stop before entering the code.

1. Follow the [Trial D startup checks](#start-trial-d-with-horizon-lab).
2. Wait for **Forward paper only** in PowerShell.
3. Type `http://127.0.0.1:8765/` in the browser address bar.
4. Check for **Paper accounts** and **Simulated funds**.
5. Enter the latest 43-character code from PowerShell in **Session code**.
6. Select **Open dashboard**.
7. If you copied the code, clear the clipboard and its history.

Do not save the code in your browser, a file or a message. Select
**Lock** before leaving the screen. The code changes hourly.
To reconnect, use the latest code in the same PowerShell window.

The dashboard waits for the first observation. The simulator checks
prices every two seconds. Check **Last update** and **Sample age**.
Times use Brisbane time (AEST). **Observations** compares saved samples
with scheduled checks. **Eligible for comparison** shows how many
samples had enough evidence for the strategies to compare prices.

The three screenshots below use invented prices. They show how to read
the dashboard. They provide no evidence of a strategy's likely return.

![Paper accounts with the three balance lines above twelve strategies and a profit chart.](images/forward-overview.webp)

### Read the three balance lines

Select **Hold BTC** under **Independent accounts**. The top chart stays
visible as you scroll through the other panels. It follows the selected
account and cost profile.

| Line | What it tells you |
|---|---|
| **Available AUD** (dashed) | How much cash is free after reserving money for pending purchases. |
| **Asset value** (dotted) | How much the holding could return in AUD after estimated sale and conversion costs. |
| **Net worth** (solid) | Available cash plus reserved cash plus asset value. |

For example, AUD 40 available, AUD 2 reserved and AUD 8.05 in assets
give a net worth of AUD 50.05. The estimated gain is five cents.
A reservation can lower available cash before any purchase fills.
When an account holds only unreserved cash, two lines overlap.

1. Choose **Cash** under **Compare with**. Cash keeps its AUD 50.
2. Select **Net P&L** to compare gains and losses after costs.
3. Switch to **Drawdown** to see the fall from each account's earlier peak.
4. Click either chart to inspect a time. You can also focus the slider
   and use the arrow keys. The charts show up to 120 recent intervals.
5. Look for **Inspect** in the tracker. The charts, balances and
   selected account's activity now show that time. The account list,
   **Comparison**, **Markets** and **Learning** still show the latest update.
6. Select **Follow latest** or **Latest** to follow new observations again.

### Check what each strategy did

- **Decisions** shows recent requests, waits, refusals and risk blocks.
  A fill records a simulated purchase or sale. A request can expire
  before it fills. In the account list, an amber dot marks a gap or
  pending request. A red square marks a risk block.
- **Trades** shows up to 40 recent simulated fills through the selected
  time. Compare the quantity, price, fees and change in cash. A sale
  realises a gain or loss. An unsold holding can still change in value.
  Fees are already included. Do not subtract them again.
- **Comparison** shows the latest results under both cost profiles.
  Scroll sideways for closed trades, losses and worst drawdown.
  Select **Stress** under **Cost profile** to inspect the higher fees
  and longer delay. A strategy may skip a trade under Stress. Each
  profile keeps independent accounts. Never add their balances together.

Compare gains with **Cash**, **Hold BTC** and **Hold ETH** over the
same period. The hold accounts aim to keep one small purchase each.
The active strategies target a sale at the fifth interval. The actual
fill depends on later prices, available quantity and the risk checks.
The experimental trailing exits in **Profit lab** do not control these
accounts.

**Market gap** means a check lacked usable evidence or the run was
interrupted. Inspect **Decisions** for the reason. Missing observations
break the chart lines. A dash means unavailable. The app may know how
much cash remains while it cannot value the holding. The minute, hour,
day and week results need a complete period for that account.

If the latest update is six seconds old, the page hides the figures.
The page also hides them if verification fails.
Check PowerShell before reconnecting. Do not start a second process.
If the simulator reports a failure, keep the original files for review.

### Check what the models learned

Open **Learning**. Each model estimates the net return on a purchase
and sale ten seconds apart. The simulator scores an earlier forecast
when its outcome becomes available. It then updates the research model.
An interruption can discard a forecast. Waiting for more history is normal.

![Learning shows four research models with scores, errors, updates and forecasts for BTC and ETH.](images/forward-models.webp)

Compare **Scored**, **Discarded** and **Pending** before comparing
accuracy. **Mean absolute error** is the average size of a forecast
error. **Adaptive** uses earlier errors to choose a forecast. A model
can correctly predict a loss every time. Check **Profitable targets**
and the account's net profit separately. Overlapping forecasts can
use the same prices. Only a simulated fill changes the holding.

**Qualification** stays at zero. This research cannot count towards
the [30 accepted learning days, 60 subsequent paper days and 500
legitimate simulated trades](#how-i-would-use-this-in-m13).
No model can promote itself to real trading.

### Compare public markets

Open **Markets**. The accounts can simulate buying Bitcoin (BTC) and
Ether (ETH). Prices use Tether (USDT). USDT/AUD supplies the conversion
to Australian dollars. The simulator only observes SOL, XRP, BNB and ADA.

![Markets shows six pairs, quote age, minimum AUD, estimated round-trip costs and the conversion quote.](images/forward-markets.webp)

**Cost rank** compares an immediate purchase and sale under Baseline,
even when you view a Stress account. Rank 1 means the lowest estimated
cost among eligible pairs. It says nothing about the next price move.
One basis point (bp) is 0.01%. Check the state and age of the quote
before comparing costs. A missing rank can mean that the quote is old
or the smallest eligible purchase exceeds the spending limit.

### Pause and resume the simulation

**Warning.** A pause leaves open holdings in the account. Prices can
change while the simulator is off. It cannot recover missed observations.

1. If the lab is open, close it with **Ctrl+C** in the lab window.
2. In the simulator's PowerShell window, press **Ctrl+C** once.
3. Wait for **Trial D paused. Keep all files. No qualification credit.**
4. Wait for the PowerShell prompt before closing the window.
5. Keep the Trial D folder, every earlier folder, the claim and each checkout.

If the confirmation is missing, treat the session as interrupted.
Trial D has no resume command in this release.
The first start command cannot resume the trial. Never edit a database,
clear a stop or reset a balance.

### If the paper process stops unexpectedly

1. If the lab is still open, close it with **Ctrl+C** in the lab window.
2. Wait for the simulator prompt. Preserve all programs, run folders and backups.
3. Look for **Copy only the following JSON line for troubleshooting.**
4. Copy the complete line that starts with `{"scope":"m13_paper_stop"`.
   Include the final brace. A long line can wrap on the screen.
5. Keep the code, screenshot, saved files and other terminal output private.
6. If no line appeared, check `%LOCALAPPDATA%` for a new
   `AutoTrader-M13-Stop-*.txt` file. Use only the matching JSON line.
   If it is missing, report the bracketed detail or say it is unavailable.
   Do not start the program to obtain a report.

The [stop report](milestones/M13_PROVIDER_INSPECTIONS.md#read-a-stop-report)
describes the failed check. A timeout can occur while the program waits
for a database connection or while it inspects files. The last published
count is a troubleshooting clue. A replay must verify saved progress.

In Trial D, `incident_aest` gives the fault time in Brisbane when available.
`last_publish_to_incident_ms` excludes the later shutdown delay.
`skipped_after_capture` is part of `busy_slots`. Do not add them together.
The report can also include a `pc` section.
The latter summarises recent CPU load, memory, disk activity, timing
and selected Windows event categories. It can help explain a delay.
A missing value or `null` means the measurement was unavailable.
There is no separate PC report to collect. Nothing is sent automatically.
Keep Windows logs private.

`file_check/validation` means a file safety check failed. A later
inspection can find normal files even when the check failed earlier.
Never delete a temporary database file to try to correct this.

The original pinned writer does not emit this extra line. Never install
an updated script into that checkout. A successful replay verifies
committed results. It does not grant permission to resume.

The [offline review](milestones/M13_INTERRUPTION.md) compares a saved
history with its checkpoint. A match cannot replace a clean pause.
Keep both copies intact. Never rerun a first-start command.

If the interruption spans Brisbane midnight, the next observation
cannot supply a missing closing valuation, even for a cash-only account.
The existing risk rules block new purchases on affected accounts.
Later prices cannot clear this block. Research can continue after a
verified restart. An eligible sale still requires all normal checks.

### Stop the simulation permanently

**Warning.** This command permanently stops Trial D.
Use it only for an emergency after the Trial D folder exists.
Never put the marker in an archived or original folder.
For a normal break, [pause instead](#pause-and-resume-the-simulation).
If the command fails, do not assume the stop took effect.

1. Open another PowerShell window with the same Windows user account.
2. Create the file named `STOP` in the existing Trial D folder.

~~~powershell
New-Item -ItemType File -Path (Join-Path $env:LOCALAPPDATA 'AutoTrader-M13-Trial-D\STOP') -ErrorAction Stop
~~~

3. Check that the simulator stops in the first PowerShell window.
4. If it continues to run, press **Ctrl+C** in that window.
5. Keep the entire folder for review. Never remove or rename `STOP`.
   Do not restart the simulator.

The file has no extension. A file named `STOP.txt` cannot stop the
simulation.

## Compare the recorded session

The original 30-minute Windows observation is complete. Keep that
recording separate from Paper accounts. Follow the [private replay
procedure](milestones/M13_REPLAY.md#run-the-private-comparison-on-windows).
The new **Account replay** opens on your computer. It reads a closed
recording. Pressing **Play** repeats the history. It cannot collect prices.

![Account replay with three balance lines and independent accounts. These are invented prices.](images/account-replay.webp)

1. Compare **Intervals sampled**, **All three prices available** and
   **Eligible paired observations**. A displayed price alone cannot
   support a simulated purchase.
2. Select an account. Keep **Cash** as a comparison first. All twelve
   accounts start separately at AUD 50. Use **Play** or move the time
   control to inspect the same instant across accounts.
3. Watch the three AUD lines as you read the details. **Available AUD**
   is cash you can spend. **Asset value** estimates how much selling
   the holding would return after costs. **Net worth** includes both
   and any cash reserved for a pending purchase. For example, with
   AUD 40 available, AUD 2 reserved and AUD 8.05 in assets, net worth
   is AUD 50.05 and the estimated gain is five cents.
4. Open **Decisions** to see why an account waited or a request failed.
   Open **Trades** for later estimated fills, charges and cash changes.
   An open holding has no realised sale profit.
5. Open **Final comparison**. Compare **Baseline** with **Stress**.
   The second profile has higher fees and a longer minimum delay.
   Do not subtract fees twice. Do not rank provisional results.
6. Open **Model results** to check how many forecasts were scored,
   discarded or still pending. Correctly predicting direction does
   not guarantee a profitable fill. A new replay starts the research
   models again. It cannot change a deployed rule.

The estimates use the [saved quotes and research assumptions](milestones/M13_REPLAY.md#account-and-cost-assumptions).
The two markets are the first supported pair. We have no recorded
evidence that other markets perform worse. This replay earns no
learning days, paper days or qualifying trades.

## Your first test with live prices

**The permission for the original observer is used.** The instructions
below describe that session. Do not run its start command again.

[Market watch](milestones/M13_OBSERVER.md) is the original display. It shows Bitcoin and Ether prices in USDT and the value of
one USDT in Australian dollars. You can inspect all three charts at
the same time. Each chart shows gaps, the source and the age of its
latest price. The screen below uses invented values for illustration.

![Market watch with the three charts and their individual coverage counts.](images/market-watch.webp)

**Warning.** The session runs for up to 30 minutes from the terminal.
Closing or locking the page does not stop it.

1. Keep the [original Windows procedure](milestones/M13_OBSERVER.md#start-the-approved-session) for reference only.
2. Check the [owner checklist](milestones/M13_OWNER.md#what-to-look-for-during-the-session).
3. To stop early, press **Ctrl+C** in the terminal.
4. Keep the [local result](milestones/M13_OBSERVER.md#stop-and-check-the-result) private.

A live price cannot tell you whether a simulated sale would fill.
Market watch has no accounts, profit calculation, learning or orders.
For ongoing public observation, use [Paper accounts](#follow-paper-accounts-on-live-prices).

## Your first practice session on Windows

The remaining examples are offline engineering checks. No owner
replay test is required.

**Start with [Accounts > Tracker > Preview](#follow-the-synthetic-tracker).**
Watch six accounts use the same invented market history. Each account
starts with **AUD 50** in simulated funds. AUD means Australian dollars.
The dashboard cannot accept deposits, make withdrawals or place orders.
This exercise cannot start a learning period or a paper trial.

If the dashboard is open, [check the screen](#check-the-screen) first.
You can also use the screenshots without running any commands. They show
the actual dashboard with offline examples. Your browser's file buttons
may differ. The Windows setup still needs a first check on the owner's PC.

| To do this | Use this section |
|---|---|
| Compare balances and inspect trades | [Follow the synthetic tracker](#follow-the-synthetic-tracker) |
| Inspect the daily close on a chart | [Profit lab > Midnight](#inspect-the-midnight-chart) |
| Follow a pending purchase or sale | [Midnight > Orders](#follow-an-order-across-midnight) |
| Inspect a late answer without changing the original | [Later evidence](#inspect-a-late-reply) |
| Inspect a fresh valuation after confirmation | [Next interval](#inspect-the-next-interval) |
| Compare faster reviews and temporary dips | [Adaptive exit comparison](#compare-exit-review-times) |
| Compare tighter trailing exits | [How much profit could a trailing exit give back?](#how-much-profit-could-a-trailing-exit-give-back) |
| See why a daily result can be unavailable | [Compare the two midnight results](#compare-the-two-midnight-results) |
| Practise the learning and qualification checks | [How I would use this in M13](#how-i-would-use-this-in-m13) |
| Compare a changing selection with a fixed strategy | [Competition](#compare-competing-models) |
| Compare forecasts with results for 16 independent accounts | [ML lab](#compare-machine-learning-accounts) |
| Check why a rule requests a sale and what it earns after costs | [Exit lab](#compare-exits) |
| Explore six market categories | [Compare markets](#compare-markets) |

You can also check practice settings, try a weekly calculation and open
a saved example. The [M12 review](milestones/M12_ACCEPTANCE.md#what-the-49-rows-mean)
identifies missing prices, limits and gaps in the evidence. The
[dashboard review](milestones/M10_ACCEPTANCE.md) and
[M11 acceptance review](milestones/M11_ACCEPTANCE.md) explain the tests
and their limits.

## Open a separate practice copy

Use a fresh copy of the reviewed **main** branch. Keep previous test
folders and results intact. **Leave market data collection off in the practice copy.**

| What you want to try | Setup steps |
|---|---|
| **Accounts**, **Preview** or **Profit lab** | Steps 1 to 3, then 5 and 6. Skip step 4. |
| **Local system** or **Follow local** | Steps 1 to 6. Keep both PowerShell windows open. |
| Only the counting or midnight exercise | Steps 1 to 3, then the first two commands in step 4. No server or dashboard is required. |

To open PowerShell in a folder, click the folder path in File Explorer.
Type **powershell** and press Enter. Use a standard window without
administrator rights. Run one line at a time. Wait for the prompt
(the line ending in `>`) before you enter the next command.
**Stop if a command fails.**

1. For the dashboard, check that the PC has Node.js 22.15.
   For step 4, check that it has Python 3.12. Setup uses the internet to download
   the project and its supporting software.
2. Sign in to [the private project on GitHub](https://github.com/ChrisTheITstudent/AutoTrader).
   Select **main**, then **Code > Download ZIP**.
3. Press **Windows + E** to open File Explorer. Open **Downloads**.
   Right-click the new ZIP file. Select **Extract All**, then **Extract**
   into a fresh folder. Open the extracted folders until you see
   **backend**, **frontend** and **docs** together.
4. **Optional Python setup.** Open PowerShell in **backend**.
   Keep this window private. Do not record or redirect its output.
   Do not share your screen.
   Run the first two commands to prepare Python. Run the third command
   only for **Local system** or **Follow local**.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m app.local
~~~

The third command starts the local service. It creates a separate
practice database named `practice-m11.db`. The service displays a
43-character access code. The code expires within one hour.

**Keep the code private.** Do not put it in a web address, screenshot,
file or message. Never enter an exchange password.

5. If you opened **backend**, go back one folder in File Explorer.
   Open **frontend**, the part you see. Open PowerShell in this folder
   and run each line.

~~~powershell
npm.cmd ci
npm.cmd run dev
~~~

6. Leave the PowerShell windows you used open. Type **http://127.0.0.1:5173**
   into the address bar in Edge or Chrome. That address points to this PC.
   If the address is in use, stop this attempt. Do not stop an
   unfamiliar program or open network access.

To reopen the dashboard in the same copy, run `npm.cmd run dev` in
**frontend**. If you need the local service, run the third command
from step 4 in **backend**. Keep the default market settings.

## Check the screen

Choose **Accounts**, then **Primary** and **Continuation**. Look for
**Synthetic replay** and **Live trading off**. A replay steps through
saved observations. It does not connect to an exchange. The first
view shows the end of the example. Select the end button beside the
slider if you are part way through.

![Primary at the end of Continuation with AUD 50.1171 and all three qualification counters at zero.](images/accounts.webp)

Each tab below the heading shows one account or one separate study.
On a narrow screen, swipe the row sideways. With a keyboard, use the
left and right arrows on a tab. Use Home and End for the first and
last tabs. The selected account and window are remembered locally.

| Tab | What to look for |
|---|---|
| Primary | Momentum follows a recent price move. This is an example rule. It has no approval to trade. |
| Challenger | Mean reversion tests the idea that a move may reverse. Compare it at the same time as Primary. |
| Stress | Momentum rechecks decisions with higher fees and longer delays. It can skip an opportunity. |
| BTC hold and ETH hold | Each buys one small position and keeps it. A higher estimated value is still subject to change. |
| Cash | The unchanged AUD 50 is the comparison for doing nothing. |
| Learning | A separate frozen M9 study. Its hypothetical outcomes do not enter a trading account. |

## Compare the same period

1. In **Continuation**, Primary finishes at **$50.1171** and Stress
   at **$50.0773**. Challenger ends at **$49.7311**. Each started
   with a separate copy of AUD 50 shared across its assets. Never
   add the balances together.
2. Press **Replay** and change tabs. The same point in time applies
   to all six account histories. **Pause** or drag the slider to
   inspect an earlier mark. The last button jumps to the close.
   Each step is one recorded observation. These are not equal
   intervals of real time. Reloading returns to the close.
3. **Opening** shows the first 9.5 seconds. **Day** shows hourly
   samples and the close. A line between points does not prove the
   price was observed in between. The large figure is equity at
   the replay slider, even when the chart shows only the opening.
   Hover over the chart or focus it and use arrow keys for details.
4. Read **Activity**. A fill is an executed part of a simulated
   order. Expand the time for its reference. **Decisions** explains
   why the rule entered or abstained. Buying and selling to close a
   position makes one round trip. Four fills can mean two closed trades.
5. Change the window to **Reversal**. Primary now ends at **$49.7491**.
   The earlier gain of about 12 cents becomes a loss of about 25 cents
   in this separate example. In **Mixed**, Stress skips both entries.
   Compare the rows under **Compare accounts**. Each window starts
   fresh. A good window alone does not establish profitability.

**Account equity** adds cash and what the remaining assets might
return if sold conservatively. **Realised P&L** means profit or loss
on the portion already sold. For **BTC hold** in **Continuation**,
equity is $50.1357 but realised profit is $0. The position is open.
Fees have already been charged. Do not subtract them again.
**Max drawdown** is the largest percentage fall from a previous
peak. The full-period figure appears at the close.

**Profit by period** uses completed trailing intervals. All fills in
these examples occur near the start, so the last minute can show zero
while the day is profitable or unprofitable. A full week is unavailable.
For a hypothetical weekly calculation use **Profit lab** separately.

## Make a layout for each account

Select **Customise**. Use the arrows to move a widget. Select **Split**
or **Full** to switch width. Adjacent split widgets share a row where
space permits. Use the cross on a row to hide it and **Add** to restore
it. One widget must remain. Set AUD decimal places and, on an account,
activity rows. Press **Done**. Changes take effect immediately.

![Per-account controls for moving, resizing and hiding widgets, with decimal places and activity rows.](images/custom.webp)

Try moving **Qualification** above **Account equity** on Primary.
Switch to Cash and back. Only Primary changed. **Reset layout** restores
the current tab's original layout. It does not reset capital, records
or stops. If the browser blocks storage, changes last for this session.
Use the same browser profile and local address next time.

**Export** saves a local JSON summary of the account through the
selected mark. A fills CSV opens in a spreadsheet and is available
only when a fill exists. Keep the account, version, window and journal
reference together. Times on the dashboard use Brisbane time (AEST).
The CSV uses UTC. These synthetic exports are for practice only and
are unsuitable for tax reporting. They cannot be loaded as profit
reports or used to advance qualification.

## Explore the learning study

Choose **Learning**. The six account tabs still show the selected
M7 window. The study uses a different set of invented examples.
It compares the simple earlier success rate with six alternatives.
A smaller forecast error is better. None beat the simple reference.

![The frozen M9 learning study shows 192 examples and the effect of higher costs.](images/learn.webp)

Read **Cost sensitivity** from the top down. First compare the exact
same choices with extra costs and delay. Then look at what happens
if the model is fitted again and chooses different opportunities.
**Model history** shows the changing influence of price and order
book information across earlier training periods. No training starts
when you open this tab.

## Follow the synthetic tracker

Select **Accounts > Tracker**. The top row shows the latest balance
for each of the six accounts. Select one account to see its details.
The compact chart shows available AUD, total net worth and estimated
asset proceeds together. Check the selected account and time. During
a missing market update, known cash can remain visible while asset and
total values are unavailable. Select an earlier point on the compact
chart to inspect it. Select **Return to latest** to resume. On narrow
or short screens this practice chart scrolls with the page so that
controls stay accessible. Each account starts with its own AUD 50.
**Learning** shows a separate
study. It has no trading history.

Use **Preview** to control playback in your browser. Use **Follow local**
to watch a separate program replay the same saved history. Neither
option can start a trial, change a strategy or issue an order.

### Try Preview first

1. Select **Preview**, then **Continuation**. Select **Uninterrupted**.
   Set the interval to 2, 0.6 or 0.2 seconds. Select **Play**.
   This interval changes only the playback speed.
2. Select **Primary**. Set **Compare with** to **Challenger**.
3. Select **Equity** to see the estimated balance after selling all
   holdings and paying costs. Select **Net P&L** to see the change
   from AUD 50. Select **Drawdown** to see the fall from the highest
   account value observed so far.
4. Click a chart point. You can also use the inspection slider and
   arrow keys. The details below the chart show that earlier point.
   The top row continues to update. Select **Follow latest** to return.
5. Read the Brisbane times (AEST) below the chart. The points have
   equal spacing. The time between observations can vary.
6. At the end of **Continuation**, check the two closed trades for
   **Primary**. The net gain is AUD 0.1171. Compare this with **BTC hold**.
   Its estimated gain is larger, but the account still holds the BTC.
7. Check the fill table for prices, quantities, fees and realised results.
   A diamond marks the time of a request. It appears only after the
   simulator confirms a fill for that request.

![Net results for Primary and Challenger in the first synthetic window.](images/tracker.webp)

8. Select **Market gap**. Move the top slider to observation 7.
   Check the holdings and confirmed fills. They remain visible even
   when the account value is unavailable. Move to observation 9.
   The chart has a gap at observations 7 and 8 because prices are
   unavailable.
9. Select **Emergency stop**, then **Play**. The replay stops at
   observation 17. Restarting a preview cannot clear a real emergency stop.

![The missing market mark hides valuations while Primary still holds 0.060 BTC.](images/tracker-gap.webp)

### Follow a separate local replay

The **publisher** is a program on your PC. It sends saved observations
to the tracker. It continues if you close the browser. It does not
connect to an exchange or a market data service.

1. Complete [setup steps 1 to 6](#open-a-separate-practice-copy).
   Keep the **Local system** and **frontend** windows open.
2. Open a third PowerShell window in **backend**. Use it for the
   publisher only. Run this command.

~~~powershell
.\.venv\Scripts\python.exe -B -m scripts.practice_tracker
~~~

3. Select **Accounts > Tracker > Follow local**.
4. Get the temporary code from the private **Local system** window.
   Enter it in **Tracker access code**. Select **Unlock tracker**.
   Never share the code. A restart of **Local system** changes it.
5. Check for **Following**. Each update covers all six accounts.
   The three windows each start at AUD 50 per account. The publisher
   takes at least 4 minutes 22 seconds to show 132 observations.
   **Published** uses your PC clock. The chart uses simulated AEST.
6. Change accounts or inspect an earlier trade. If you leave **Accounts**,
   hide the browser tab or select **Lock tracker**, the tracker locks.
   Repeat step 4 to see the latest verified observation.
7. To practise recovery, press **Ctrl+C** in the **publisher window only**
   before the replay ends. Wait six seconds. Look for **Stale publisher**.
   The tracker hides the old balances.
8. Run the command from step 2 again. The publisher checks its records
   and resumes. A pause longer than six seconds appears against the
   first record after the pause.
9. Wait for **Completed history**. To retain this run and start another,
   add `--new` to the command from step 2. Use this option only after
   completion. Lock the tracker, then unlock it for the new run.

**If an update fails**, check the publisher and **Local system** separately.
Keep `tracker-m13.db` and its companion files. Do not edit, delete or
replace them to force a restart. See [recovery limits](milestones/M13.md#recovery-and-failure-modes).
Use **Preview** in a clean copy to inspect the saved example.

**Practise counting days and trades.** This separate exercise needs only
the first two commands in setup step 4. Open PowerShell in **backend**.
Run this command.

~~~powershell
.\.venv\Scripts\python.exe -B -m scripts.qualification_demo
~~~

Compare the [five examples](milestones/M13.md#counting-exercise).
Day 90 shows 480 trades. Day 95 shows 500 with complete records,
493 after an outage and 499 with an unconfirmed sale. The damaged
example rejects all counts. None changes your balances or earns credit.

### Why a new day can show no result

A continuing account needs a verified closing balance at Brisbane
midnight. The simulator must also verify which safety controls were
active. A new price cannot establish what happened during a gap.

In the [midnight exercise](milestones/M13_BOUNDARY.md), the simulator
blocks new purchases. It can still verify a sale that reduces an open
holding. An emergency stop keeps the account stopped.

**Treat an unavailable result as unknown.** A replay can finish without
a valid daily profit figure. Never enter zero to fill the gap. Do not
reset a limit or open another account. The three Tracker windows each
start at AUD 50. Do not join them into one three-day history.

### Compare the two midnight results

The [midnight study](milestones/M13_PROTOTYPE.md) shows why two
records can agree on the balance but give different answers about
profit. It uses invented data. It runs separately from the dashboard.

Complete the first two commands in setup step 4. Open PowerShell
in **backend**. Run this command. You do not need a server or access code.

~~~powershell
.\.venv\Scripts\python.exe -B -m scripts.midnight_demo
~~~

1. Find the first entry under `cases`. This example starts with
   AUD 50. The account buys and holds 0.060 simulated BTC.
2. Compare the two records in that entry.

| Record | What to check | What it means |
|---|---|---|
| `point_control` | `previous_mark` is AUD 50.04687459. `return_pct` is `null`. | The existing recorder verified individual prices. It could not verify the change of day. The return is unknown. |
| `shadow` | The first close is AUD 50.04687459. The second is AUD 49.80807890. | The separate prototype verified the invented history through two midnights. The estimated two-day loss is AUD 0.19192110. |

3. Check `realised_aud`. It is zero because the account still holds
   the BTC. The estimated loss includes the cost of selling the BTC.
4. Compare the higher-cost example and the ETH examples. In a partial
   purchase, the account requests 0.061 units. It receives 0.060 units.
   The simulator cancels the remaining 0.001. An estimated gain can
   change while the position stays open.
5. Check `refusals`. A missing record, a suspension or a stop prevents
   the calculation of a return. An earlier verified close can remain
   visible. Never replace an unavailable result with zero.
6. Check that `qualification_credit` is `false`.
7. If a value differs from the example for the same case, stop.
8. Keep the original report for review.

The study leaves account balances, clocks, limits and settings in
your application unchanged.

### Inspect the midnight chart

Use **Profit lab > Midnight** to see how a price update can change
your account value at the start of a new day. The chart uses saved
synthetic examples. It needs only the dashboard. No account code,
local publisher or market feed is required.

1. Open **Profit lab**.
2. Select **Midnight**.
3. Select **Fixed position**.
4. Under **Example**, select **BTC · Full fill · Baseline**.
5. Select **14 · Day 1 close**.

The account value is AUD 50.04687459. The yellow diamond shows the
value at Brisbane midnight, before the first price update of day two.

![The first closing value and the two-day result for a synthetic Bitcoin holding.](images/midnight.webp)

6. Select **15 · New-day price**.

The time stays the same. The value drops to AUD 49.77759396. That
change belongs to day two. Look at **Daily balances**. The opening
value for day two still matches the close for day one.

7. Select **21 · Day 2 close**.
8. Compare **Two-day change** with **Realised profit**.

The estimated value fell by AUD 0.19192110 across the two days.
The account still holds 0.060 BTC. No sale occurred, so realised
profit is zero. Each example starts with its own AUD 50.

**Explore the other examples.** Tap a point or use the left and
right arrow keys on the chart. Home and End move to the first and
last records. Horizontal spacing follows the record numbers. Equal
gaps on the chart can represent different amounts of time.

Select **BTC · Missing close**. The last value is **Unavailable**.
The first close remains visible. **Withheld** means there is
insufficient evidence for the full result, or a safety control
ended the comparison. Do not enter zero for a missing result.

![The missing final record leaves a gap and prevents a two-day result.](images/midnight-missing.webp)

The example list includes eight complete accounts and six cases
with withheld results. Try a partial purchase, higher fees, a late
record or an emergency stop. Changing examples cannot change
**Accounts > Tracker** or earn qualification credit.

**If the evidence check fails, stop the exercise.** Keep the original
files. Use a separate copy of the reviewed revision. Do not change
the verification value to make a file load.

### Follow an order across midnight

Use the dashboard to see what happens when midnight falls between
a request and the reply. All 32 examples use saved synthetic records.
Each account starts with AUD 50. You need no access code or market feed.

1. Open **Profit lab**.
2. Select **Midnight**.
3. Select **Orders**.
4. Under **Order example**, select **Purchase**.
5. Set **Asset** to **BTC**.
6. Set **Costs** to **Baseline**.
7. Select **9 · Midnight close**.

The account has AUD 50 in cash. It has reserved AUD 9.01981261 for
the purchase. The available cash is AUD 40.98018739. The purchase
has not yet filled. The result on the right covers the whole example.

![Purchase at midnight with reserved and available cash shown separately.](images/midnight-orders.webp)

8. Select **10 · First update**.

The time stays at midnight. The purchase now fills. The account holds
0.060 BTC. The reservation is zero. There is no realised profit.

9. Set **Costs** to **Higher costs**.
10. Select **10 · First update**.
11. Move the slider one record to the right.

The higher delay leaves the order pending at record 10. Record 11
confirms the fill. Use the arrow keys to inspect each event.

| Try this example | What to look for |
|---|---|
| Sale | At baseline, the value rises by AUD 0.00897602 after midnight. The full purchase and sale still lose AUD 0.03390960 after costs. |
| Partial fill | Of 0.061 requested, 0.060 fills and 0.001 is cancelled. |
| Cancellation | The confirmed cancellation releases all reserved cash. |
| Unknown order | Select **10 · First update**. No fill or cancellation is confirmed. The reservation remains. Current equity and the return are unavailable. |
| Emergency stop, Drawdown stop or Daily suspension | The account retains the unresolved order. The six-second result is withheld. |

### Inspect a late reply

A missing answer does not tell you whether the purchase went through.
This exercise shows two possible answers to the same question.

1. In **Profit lab > Midnight > Orders**, select **Unknown order**.
2. Select **BTC**.
3. Select **Baseline**.
4. Select **10 · First update**.
5. Expand **Later evidence**.

![Two late answers for the unresolved purchase. The original result remains unavailable.](images/midnight-unknown.webp)

**If filled**, the account would hold 0.060 BTC and AUD 40.98199100
in cash. **If cancelled**, it would still have AUD 50 and no BTC.
These are separate examples. Never add their balances.

The event took effect at midnight. The reply arrived 2.5 seconds
later. The statement confirmed it at three seconds. The simulator
could not use that answer at midnight. The original result remains
**Unavailable**. Both alternatives stay blocked. For a second example,
select **Higher costs** and return to record 10. The event now takes
effect half a second after midnight. See [how the replies are
checked](milestones/M13_LATE.md).

**Warning.** A missing reply can hide a fill.

1. If an order is unresolved, keep the original evidence.
2. Do not treat the order as cancelled.
3. Do not count an unresolved order as a trade.
4. If verification fails, stop the exercise.

[How the order checks work](milestones/M13_ORDERS.md). The examples
cover six seconds. They cannot add a learning day, a paper day or a
qualifying trade. No control in this view places an order.

### Inspect the next interval

A late reply tells us what the account owns. A later price tells us
what it may be worth. The chart starts at the first verified price
after the statement. It leaves the earlier result unavailable.

1. Open the [late reply example](#inspect-a-late-reply) for BTC at baseline costs.
2. Expand **Next interval**.
3. Select **If filled**.
4. Select **Ordinary**.
5. Move the slider to record 5.

![The next interval ends at AUD 50.22639501. The earlier unresolved order still shows no equity.](images/continuation.webp)

The first value is AUD 49.95711438. The last is AUD 50.22639501.
The difference is about 27 cents. The account still holds 0.060 BTC.
It has not sold the BTC. This estimate includes the cost of a
possible sale. It cannot tell us the profit for the whole day.

- **If cancelled** leaves AUD 50 and no BTC.
- **Missing evidence** leaves the third value unavailable.
- **Emergency stop** shows the stop even when the price is missing.
- **Daily suspension** and **Drawdown stop** apply to a holding.
  Each ends the example at record 3.

Only **Ordinary** shows a change. The dashed line represents AUD 50.
The two answers are separate simulations. See the [32 examples and
recovery checks](milestones/M13_CONTINUATION.md).

### How much profit could a trailing exit give back?

The experimental rule starts after the estimated gain reaches five
Australian cents. It allows a fall of two cents or 30% of the highest
gain, whichever is larger. If the best gain was 20 cents, the rule
requests a sale at the first review at or below 14 cents. A later
fill can return less.

Open **Profit lab > Exit lab**. Compare **Trailing** with **Hold** on
**Rise and fade**, then **False reversal**. The sale protected a gain
in the first example and missed a recovery in the second. Tightening
the rule to 20% left the original requests unchanged. The [extra
pullback tests](milestones/M13_TRAILING.md) show when an earlier
sale helps and when it costs more. No rule has been activated.

### Compare exit review times

Use this view to check whether an earlier sale request helped.
The controls change the comparison only. They cannot change a rule,
start a data feed or place an order.

1. Open **Profit lab > Exit lab**.
2. Below the original study, expand **Adaptive exit comparison**.
3. For **Path group**, select **All timings**.
4. For **Adaptive costs**, select **Stress**.
5. For **Rule**, select **Trailing**.
6. Set **Review interval** to **2000 ms**.
7. Check that 19 of 32 sales filled.
8. Change **Review interval** to **500 ms**.
9. Check that 25 sales filled.
10. Select **Confirmation**.

![At 500 ms under stress, waiting for a second signal leaves 15 positions open.](images/adaptive-exits.webp)

The first comparison uses the original two-second rule. The second
keeps the same 500 ms interval so that you can see the effect of
waiting for confirmation. Here that wait left 15 positions open
instead of seven. The average includes estimated values for these
positions. The centre line is zero. Compare the displayed numbers
when you change groups because the chart scale can change.

Select **Paired pullbacks** and **Volatility**. The average improves
slightly, but one sale misses and the worst result becomes a loss.
In the [separate short-dip tests](milestones/M13_ADAPTIVE.md#how-long-does-the-dip-last),
a second signal helped in very short dips. It sometimes delayed a
sale during a longer decline. These examples cannot establish a
profitable setting. [Move the same dips earlier](milestones/M13_ADAPTIVE.md#moving-the-dip-relative-to-the-clock)
and the two-second checks can do better. A 500 ms review does not guarantee a sale in
500 ms. The dashboard refresh rate stays the same.

**Warning.** Changed evidence can give a false result.

1. If the dashboard cannot verify the comparison, stop the exercise.
2. Keep the original files.
3. Follow the [evidence failure procedure](../SECURITY.md#if-evidence-verification-fails).

### Check the integrated midnight results

This optional technical check rebuilds the examples behind the chart.
You can use the chart without running this command.

The [integrated exercise](milestones/M13_INTEGRATION.md) checks whether
the risk engine and the performance report agree. It uses the same
eight examples as the midnight study. Each account starts with AUD 50
of simulated money. No server, account code or market feed is required.

1. Complete the first two commands in [setup step 4](#open-a-separate-practice-copy).
2. Open PowerShell in **backend**.
3. Run the exercise.

~~~powershell
.\.venv\Scripts\python.exe -B -m scripts.midnight_integration
~~~

4. Check that `scope` is `synthetic_midnight_integration`.
5. Check that `qualification_credit` is `false`.
6. In the first entry under `cases`, find `performance`.
7. Compare the results with the table.

| Field | Expected result | Meaning |
|---|---|---|
| `complete` | `true` | The account history supports both days. |
| `closes` | 50.04687459 and 49.80807890 | Day two starts at the verified close of day one. |
| `net_aud` | -0.19192110 | This is the estimated two-day loss after costs. |
| `loss_days` | 1 | The estimated balance fell on one day. |
| `realised_aud` in the case | 0.00000000 | The account still holds the asset. No sale occurred. |

8. Under `refusals`, find `missing_close`.
9. Check that `performance.complete` is `false`.
10. Check that `net_aud` is `null`.
11. If any check fails, stop the exercise.
12. Keep the original report for review.

The simulator can finish a replay even when a daily balance is unknown.
Use `performance.complete` to check the result. A completed journal
alone cannot confirm a profit or loss. Never enter zero for missing data.

## How I would use this in M13

**You can practise these steps now.** Select **Accounts**, then
**Explore the M13 timeline**. You can also select **M13 guide** at
the bottom of **Accounts**. The example uses invented records.
Leaving it open earns no days, trades or performance evidence.

The [forward simulator](#follow-paper-accounts-on-live-prices) can
observe public markets, simulate trades and update research models.
A future qualification trial would test a fixed strategy in real time.
It needs separate approval and evidence. The funds, orders and fills
would all be simulated.

1. **Check learning first.** Define the coverage and outage rules
   before the run. After approval, check the account, version and data
   source. Review missing data, outages and risk events. Require at
   least **30 accepted learning days**. Computer uptime alone is insufficient.
2. **Freeze one strategy.** Choose the primary strategy and version
   before you see its trial results. Keep its settings fixed. Start
   the paper record with AUD 50, zero qualifying days and zero trades.
   Keep experiments on separate tabs. A material change to the strategy
   requires a new trial record.
3. **Compare the same period.** Check **Primary** against **Cash**,
   **BTC hold**, **ETH hold**, **Challenger** and **Stress** regularly.
   Review realised profit, unsold positions, drawdown and costs.
   Check rejected orders, missed opportunities, stops and data gaps.
4. **Keep the evidence.** Retain losing versions. If the records
   disagree after a restart, keep trading blocked. Do not add funds,
   combine runs or force trades.
5. **Check both requirements.** The frozen version needs at least
   **60 further paper days** and **500 legitimate simulated trades**.
   Learning and qualification cannot overlap.

![The M13 illustration at day 90 has 30 learning days, 60 paper days and 480 trades.](images/timeline.webp)

| Example | What you would do |
|---|---|
| Day 30 | Check the learning evidence before freezing a version. Paper qualification has accumulated nothing. |
| Day 90 | The time minimum is satisfied, but 480 trades leave 20 outstanding. Continue observing without forcing activity. |
| Day 95 | This illustration reaches 500 trades. Review costs, benchmark performance and every other gate. No account switches to live. |

The example excludes a duplicate, a pending order, another account's
trade and a different version. These counts are illustrative. There
is no deadline for reaching 500. Your actual timeline could be longer.

**Before any live decision**, require a net profit after costs and a
profit factor of at least 1.3. To calculate profit factor, divide
total gains by the absolute value of total losses. If there are no
losses, the ratio is undefined.

Check performance in different market conditions. Include higher costs
and periods the strategy has never seen. Review drawdown, recovery,
security, audit evidence and the [full requirements](requirements/M0.md#provisional-live-gate).
The earliest possible review is after 90 days. Profit is never guaranteed.
Live trading always requires explicit owner approval.

### Compare challengers in a future trial

Compare the primary strategy and approved challengers over the same
verified period. Check costs, model versions, missing outcomes and
open holdings. The [Competition example](#compare-competing-models)
shows how a rule selects a proposal. That selection cannot replace
the primary strategy. A new challenger needs its own trial record.
A ranking cannot authorise a change.

### What will update in M13

Use **Accounts > Tracker** to practise with synthetic records.
**Follow local** keeps the replay running when you close the browser.
The replay ends after 132 observations. It cannot start the separate
[forward simulator](#follow-paper-accounts-on-live-prices).

The [M13 monitoring plan](milestones/M13_MONITORING.md) describes the
future overview, automatic updates, recovery and chart controls.
The overview must show each account's equity, profit, trades and stops.
Each trading tab needs an updating chart with an AUD 50 starting line
and markers for buys, sells and stops. **Learning** needs separate
charts for progress and forecast error.

In an approved trial, check the time of the last verified update.
Compare accounts over the same period. Inspect a trade to see its price,
costs and result. The chart must distinguish a scheduled market closure
from missing observations. The [M12 example](#compare-markets) shows
why each currency needs its own timestamp. Never record those estimates
as profits or trades.

For an approved exit rule, select a sale marker. Compare the rule's
reason and earlier estimate with each fill. After an interruption,
check the unsold quantity. The [Exit lab walkthrough](#compare-exits)
uses a fixed example for this exercise. It starts no account or
qualifying period.

## Check the local services

If you skipped step 4, go to [the weekly calculation](#try-a-weekly-calculation).
Otherwise open **Local system**. It starts locked.

![The empty access code field on the local diagnostics page.](images/unlock.webp)

1. Enter the temporary code from the private backend window into
   **Access code**, then select **Unlock**. Decline any prompt to save it.
   If you copied it, clear the clipboard and any clipboard history.
2. Look for **Verified · Offline**, **Database OK**, **Audit Verified**
   and **Feed workers 0**. **Last verified (UTC)** is the time of the
   latest successful local check. Add ten hours for Brisbane. Uptime
   shows how long the service has run. Neither number counts towards
   the learning period or confirms market coverage.
3. Under **Visible widgets**, tick only **configuration**. Check for
   **$50.00**, **Mode · paper**, **Market feed · Not connected** and
   **Learning · Disabled**. Stop if these settings differ. Leave
   collection, execution and learning disabled.

![Local checks and paper configuration with AUD 50 and zero feed workers.](images/simple.webp)

Only the unlocked view polls the local service, about every three
seconds while visible. **Refresh** starts another check. Switching
browser tabs pauses checks and hides results until a fresh check.
Use **Lock** or leave **Local system** to forget the code on this page.
That does not revoke another copy. If the code was exposed, [stop the
backend](#stop-safely) immediately to revoke it. Restart it with the
last command in step 4 to get a new code. A restart preserves the
practice audit records. It never resets an account or safety stop.

## Compare markets

Open **Profit lab** and choose **Compare markets**. This works without
a backend or an access code. Each row asks what one example quantity
would cost against the same untouched AUD 50. Nothing is bought or
sold. Prices, times, fees and trading hours are invented.

1. Choose **Opening** in the time selector. Choose **ETF**, an
   exchange-traded fund. **Entry outlay** is $10.01. An immediate
   sale would return $9.97002 after costs. The difference is
   **$0.03998**, about four cents. Fees are included. A price must
   move enough to cover those costs before the example can break even.
2. Choose **ASX share**. The $30.03 purchase would leave $19.97.
   That makes $19.97 the effective exposure cap, the maximum
   exposure for that calculation. It also
   estimates a loss of $0.36969 if the buyer's price falls. Both
   limits are exceeded even though $30.03 is less than $50.
3. The blue bar shows **Stressed loss**. The yellow mark is the
   initial $0.25 loss limit. The scale can change when you choose a different
   time. Use the numbers to compare different times. A short bar
   alone cannot approve a trade.

![The ASX example exceeds the cash-based exposure cap and initial loss allowance.](images/markets.webp)

4. Choose **Interruption**. Prices disappear. Select **ETF** to see
   why the stressed sale would be below the example minimum. Choose
   **Recovery** to see a fresh estimate. Unavailable never means $0.
5. Select **US share**, then **Later session**. The US and Australian
   examples both use ARC, but have different venues, currencies and
   quantities. The US example uses a tenth of a share. The Australian
   example requires a whole share.
6. Choose **FX delay**. FX means foreign exchange. The conversion
   from US dollars (USD) to AUD arrived too late, so the US share,
   foreign exchange and commodity rows lose their prices. Crypto A
   uses a separate digital asset (USDT). Its conversion remains
   available. Select **Weekend** to see the two crypto examples
   while the other five instruments are closed.

![A delayed USD conversion hides dependent prices while both crypto estimates remain visible.](images/market-gap.webp)

**Priced only** means the costs could be calculated. **Limit reached**
explains which restriction the example would breach. **Session closed**
means the invented market is outside its hours. **Data gap** means
a price, size or conversion cannot support the calculation. Choose the
row for the reason. On a narrow screen, details appear below it.

The **bid** is what a buyer offers and the **ask** is what a seller
wants. The test reduces each relevant bid by 1%, including the
conversion bid when needed. A bigger loss is possible. See the
[worked method and limits](milestones/M12.md#aud-arithmetic). The
rows use different quantities. They cannot rank real markets or
predict profits.

Switch to **Calculator** to return to your weekly example. If the
comparison cannot be verified, use a fresh trusted checkout. Do not
edit the figures. This page has no effect on Accounts, Learning or
the [future M13 tracker](#how-i-would-use-this-in-m13).

## Compare exits

Open **Profit lab** and select **Exit lab**. No backend, access code
or upload is needed. Each case starts afresh with $50 of simulated
money and the same purchase for every rule. Changing a selection
only changes the view. This tool never trades or trains a model.

1. Leave **Rise and fade**, **Baseline** and **Hybrid** selected.
   The position gained about 23.45 cents at its highest estimated
   resale value. At the 11.5 second review, the latest available
   estimate was 12.23 cents at 11 seconds. It was below the trailing
   floor of 16.41 cents, so the rule requested a sale.
2. Compare **Requested 11.5s** with **Sold 12s**. The fill is when
   the simulated sale completed. It left about **12.14 cents** profit
   after costs. The dashed line shows what holding might have produced.
   No rule knew in advance which point would be highest.
3. Use **Review time**, click the chart or focus it and use the arrow
   keys. Watch the peak seen so far and the reason for waiting change.
   The large number always shows the final result for the whole replay.
4. Select **False reversal** and **Trailing**, then compare **Hold**.
   Selling left about 4.51 cents. Holding ended with an estimated
   24.17 cents after the rebound. A trailing floor can give up gains
   and can also sell too early.

![A trailing floor triggers a request at 11.5 seconds and the simulated fill comes later.](images/exits.webp)

Choose **Missed limit**, **Stress** and **Frozen model**. The price
fell too far for the requested sale. **Unfilled** means the position
still exists. The final estimate is a loss of about 11.92 cents.
No sale was completed. **Peak captured** is unavailable. The model
estimated the chance of getting a worse result by waiting, assuming
both sales could fill. It could not guarantee a buyer.

![The chart separates the model's sale request from the open position and estimated loss.](images/exit-miss.webp)

**Read the comparison.** The table compares eight rules on all eight
scenarios for the selected costs. Scroll sideways on small screens.
**Sold** counts completed sales. **Wins** and **Mean AUD** include
estimated resale for open positions. **Change** compares with asking
to sell two seconds after the purchase request. **Max drawdown**
shows the largest percentage fall in account value from a previous
high. Fees paid are already reflected in the result.

Higher fees and delays changed Hybrid from a small average gain to
a small loss. The 0.5% check limits estimated risk at entry. One
stressed sale lost about 27.52 cents, more than the initial 25 cent
estimate limit. No rule can guarantee a sale price or prove future
profits from these examples. See the [rules and results](milestones/M12_1.md#exit-rules).

The [acceptance review](milestones/M12_1_ACCEPTANCE.md#how-much-evidence-supports-these-choices)
shows how fragile these averages are. Leaving out **Steady climb**
turns the small average gain for **Trailing** under **Stress** into
a loss. Check the difficult cases before comparing averages.

If **The exit study could not be verified** appears, use a fresh
reviewed project copy. Leave the original records alone. All progress
counters stay at zero.

## Compare machine learning accounts

Choose **Profit lab > ML lab**. The controls are **Account**, **Costs**
and **Episode**. Switch accounts without changing the episode to see
what each would have done with the same information. Each of the 24
episodes starts with a fresh simulated AUD 50 for each account.
Never add the balances together. No service, API key, upload or
learning period is required.

1. Start on **Ensemble**, **Baseline**, episode **1**. This model
   averages six forecasts. It considered ETH and stayed in cash.
   **Net if taken** shows a hypothetical loss. The account result is
   $0.00 because the trade was skipped.
2. Select episode **11** with the menu, chart or arrow keys. The
   forecast was a gain of about 9.20 cents with an estimated 91.75%
   chance of a gain if the sale filled. The rule requested a BTC sale
   six seconds after the buy request. It **lost 20.62 cents** after
   costs when the price direction reversed.
3. Read the explanation. Replacing the latest price move with zero
   reduces this forecast by about 4.90 cents for the same asset and
   sale time. That shows what influenced the prediction. It cannot
   tell us what caused the price to change.

![Episode 11 shows a positive forecast and a completed losing sale.](images/ml-lab.webp)

4. Select **Stress** and episode **6**. Fees and minimum delays are
   higher. The sale missed its price limit, leaving 0.060 BTC open.
   The 5.76 cents shown are an estimated gain if the position could
   be sold at the last mark. No sale completed.
5. Stay on Stress and select **Leaf boost**, episode **11**. The
   displayed 100% estimate still produced a loss of about 22.58 cents.
   Gain, loss and probability estimates can disagree. Even an extreme
   estimate gives no certainty.
6. Compare **Ensemble**, **Corrected**, **Prior** and **Cash**.
   Corrected used earlier mistakes to adjust its forecast once.
   Prior uses the earlier win rate and typical amounts. Cash avoids
   entering altogether. None of these accounts learns while you watch.

![Stress episode 6 leaves an open BTC position after the simulated sale did not fill.](images/ml-stress.webp)

### Read the ML comparison

- Each bar is a separate episode. Gold marks show forecasts, diamonds
  show skipped alternatives and striped bars show open estimates.
  **Gap to best result** uses hindsight. The model could
  never use it when deciding.
- **Forecast checks** show where errors grew. An error alert is
  informational. It cannot train or activate a new model.
- **Learning from earlier errors** compares an original forecast and
  a corrected one. A smaller average prediction error can still
  produce a larger financial loss.
- In **Account results**, check **Sold** and **Open** before **Mean
  net**. Wins include estimated gains on open positions. Fees have
  already been deducted. For example, **Logistic** on **Baseline**
  has a small positive mean only because episode 6 includes an open
  gain of about 7.66 cents. Its three completed sales together lost
  about 5.34 cents. **Fixed choices** keeps the original
  decisions and applies the selected costs. Scroll sideways to see
  the scores on a small screen.
- The [study guide](milestones/M12_2.md) explains the model names,
  scoring and assumptions. This small synthetic experiment gives
  no evidence that the system is ready for real funds.

The [acceptance review](milestones/M12_2_ACCEPTANCE.md#financial-comparison)
compares all 16 accounts. Two [separate XGBoost checks](milestones/M12_2_ACCEPTANCE.md#library-evaluation)
also lost money on average under both cost settings. No model was
chosen for trading.

If **The ML study could not be verified** appears, reopen a trusted,
matching project copy and leave the original records alone. Do not
edit the digest. You can still use the other tools. For a future
[M13 trial](#how-i-would-use-this-in-m13), check the model version,
data freshness and unresolved orders before comparing accounts.
Only reconciled fills can establish realised profit.

## Compare competing models

Open **Profit lab > Competition**. It opens at the end of a recorded
study. No code, keys, downloads or Windows commands are needed to
explore it in an existing dashboard. Each of the nine accounts
receives an independent AUD 50 at the start of each of 36 episodes.
The ranking and chart carry forward results. Money and positions
do not carry over.

1. Leave **Adaptive** and **Baseline** selected. Choose **Replay**.
   **Pause** stops the display. Choose **Play** to resume or **End**
   to see the whole study. Click the chart or focus it and use the
   arrows. Home and End go to the first and last observations.
2. Inspect episodes 1 through 6. Adaptive waits in cash while it
   collects six earlier results for each model. Logistic is the
   fixed primary for comparison. Its name stays the same even when
   another rule ranks first.
3. At episode **10**, Adaptive chose **Ensemble** based on earlier
   results. Its forecast was a gain of about 5.12 cents. The actual
   simulated sale lost 14.69 cents after costs. At episode **11**
   Adaptive chose Cash. Moving back hides later outcomes.

![Adaptive follows Ensemble at episode 10 and records a loss.](images/competition.webp)

4. Select **Ensemble** under **Model** or choose its name in the
   ranking. Move to episode **12**. Under **Deterioration**, a loss
   alert means the last six episodes included two or more sales
   with a combined loss. Adaptive excludes losing candidates at
   its next decision. Each candidate keeps its own record.
5. Under **Forecast error**, compare the first six episodes with
   the next six. The average distance between forecast and actual
   sale rose from about 8.52 cents to 18.32 cents. The alert calls
   attention to the change. It cannot retrain or promote a model.

![Ensemble at episode 12 shows a loss alert and a rise in forecast error.](images/competition-error.webp)

6. Choose **Consensus** and **End**. Under **Probability checks**,
   the five completed baseline sales had an average predicted
   chance of profit near 88%. Three made money (60%). Five
   observations give little evidence about future accuracy.
7. Inspect episode **11**. A requested sale did not fill. The
   estimated loss of 23.95 cents on the remaining position offsets
   most of the 28.91 cents earned on completed sales across the
   study. Select **Stress** and **End**. Consensus skipped all
   entries under higher costs. The zero result means no exposure.

Compare the [complete results](milestones/M12_3_ACCEPTANCE.md#financial-comparison).
Applying higher costs to the same Consensus choices would have
turned its small gain into a loss. Selecting again at those costs
led to holding cash. The difference matters when comparing new models.

### Read the ranking

- **Mean net** averages episodes including cash decisions and
  conservative open estimates. Compare the selected line with
  Primary and Cash. The chart shows the running average in AUD. Scroll the table sideways on a
  small screen to see costs, drawdown and alerts.
- **Realised total**, wins and profit factor use completed sales.
  Fees are already deducted. Check **Sold** and **Open**. The
  largest drawdown is measured within an individual episode.
- **Signal before entry** uses earlier prices. The condition above
  it describes what later happened. A selection score is a way
  to compare earlier outcomes. It cannot predict an exact profit.
- **Insufficient evidence** means there were too few observations
  to compare errors. A losing method can go without an alert.
  The [study](milestones/M12_3.md) details the windows and limits.

If the competition cannot be verified, reopen a trusted matching
copy and keep the original records. The other tools remain
available. No alert changes the primary, starts learning or
places an order. The [M13 monitoring plan](milestones/M13_MONITORING.md#follow-a-primary-and-its-challengers)
preserves separate records and live charts for a future qualification
trial. This example earns zero learning days, paper days or trades.

## Try a weekly calculation

1. Choose **Profit lab**, then **Calculator** and **Week**.
2. In **Gross profit or loss ($)** enter **7.00**. Gross means before costs.
3. In **All trading costs ($)** enter **2.50**. Count each cost once.
4. Read **Potential**. The net amount left after costs is **$4.50**.
   If costs rose to $8, the same example would lose $1.

![The Week view shows a hypothetical $4.50 remaining from $7 after $2.50 in costs.](images/weekly.webp)

**Minute** and **Hour** divide this weekly example evenly over 10,080
minutes or 168 hours. Real results vary. The **Personal goal** is a
comparison only. Earning $5,000 on $50 would require a 10,000% gain in a
week. There is no evidence to expect this. The goal changes no controls.

## Read a practice result

1. Choose **All** and reload to clear the amounts. Reopen **Profit lab**.
2. Under **Replay results**, click **Choose File**. A replay works
   through recorded events again. Open the extracted **docs** folder,
   then **examples** and [practice-profit.json](examples/practice-profit.json).
   JSON is a text format that lets the app read the numbers.
3. Look for **Synthetic cost drill loaded**. This means an invented set of
   trades was used to test costs. **Actual** for the final full minute
   shows **-$0.1287**, a loss of about 13 cents after costs. This describes
   one minute of the exercise. No money moved.
4. Choose **Clear** to remove the report from view. The file stays on your
   PC. Reloading the browser clears the report and typed amounts too.

![The example has a small loss during its last minute and no complete hour or week.](images/drill.webp)

**Actual** counts realised results, meaning gains and losses from the
part of a purchase already sold. Anything still held can change in value.
**Unavailable** means there is too little information. It never means zero.
The example lasts about 30 minutes, too short for a full hour or week.

**Projected** shows a past average continued at the same pace. It needs
eight complete weeks with nothing held at each weekly boundary. The cost
exercise cannot establish what a strategy might earn. If the file is
rejected, select the example above. The Windows test summary is a different
file. Reports stay in this browser tab.

## Explore the other sections

If you ran step 4, unlock **Local system** again. Use **Visible widgets**
to select these sections.

- **markets** lists planned connections. A market is where buyers and sellers meet. Use [Compare markets](#compare-markets) to explore invented examples.
- **audit** lists events the app recorded. UTC is a shared clock.
  Add 10 hours for Brisbane, moving to the next day if necessary.
- **feed** shows price information. Choose **Show history** under ETHUSDT.
  This means the price of Ether (ETH) in Tether (USDT), two digital assets.
  BTC stands for Bitcoin. No data is expected in this exercise.

![An offline feed with ETHUSDT selected shows no stored candles and 240 missing minutes.](images/feed.webp)

A candle summarises the first, highest, lowest and last price over a
period. The four-hour view expects 240 one-minute candles. Missing minutes
are gaps. An order book lists offers to buy and sell. A quote gives a
buyer's bid and a seller's ask. A trade is a completed exchange. A fresh
trade alone cannot tell you the current bid and ask. A reference is an
estimate for comparison. A stale price is too old to rely on.

A fee is a charge. The spread is the gap between bid and ask. Slippage is
the difference between the expected and obtained price. Changing currencies
can cost money too. These all affect how much is left.

## If a warning appears

![Local system hides earlier values when its API is unavailable.](images/warning.webp)

- **Access denied or expired** means the code was rejected or its
  time ran out. Check the most recent terminal or restart the backend.
- **API unavailable** means the service could not answer or a request
  took five seconds. The old values disappear. Check the private
  terminal. If the service is still running, wait for another check.
  If it stopped, restart it and enter the new code.
- **Verification failed** means the response could not be trusted.
  This can happen during a database lock, when the computer clock is
  incorrect or when the audit records disagree. If it persists, lock
  the view and stop the service. Keep the entire practice folder intact,
  including all database files. Use a fresh copy for an isolated test.
  Do not edit records, remove seals or try to merge databases.
- **Local diagnostics could not start** means startup failed. Check
  that you are in the fresh backend folder, no other copy is using
  port 8000 and no optional collection settings are enabled. Avoid
  stopping unfamiliar programs. Keep the old folder private.

**Accounts** and **Profit lab** remain available separately. The
[recovery exercise](milestones/M11.md#run-the-recovery-drill) creates
its own examples. It cannot repair your database or qualify a strategy.

**Unable to verify local examples** means an evidence check failed.
Stop and use a fresh reviewed copy at the local address above. Do not
edit a checksum or paste in replacement figures. Keep private records
out of screenshots and messages.

## What has been tested

| Milestone | How to interpret the result |
|---|---|
| [M3 paper accounting](milestones/M3_PROFIT.md) | Practise reading results after fees. The initial AUD 50 is simulated. |
| [M4 risk controls](milestones/M4_ACCEPTANCE.md#historical-result-and-decision) | The synthetic safety checks passed. The historical comparison failed and remains excluded. |
| [M5 observations](milestones/M5.md) | Several indicators can use the same price. They do not each count as independent evidence. |
| [M6 backtesting](milestones/M6.md) | A replay shows what happened on a fixed path, including rejected requests. |
| [M7 comparisons](milestones/M7.md) | Two rules lost overall across the test periods. Check losing periods alongside winning ones. |
| [M8 forecasts](milestones/M8.md) | A forecast estimates the chance of a gain. It cannot tell you how large a loss will be. |
| [M9 optimisation](milestones/M9.md) | All six alternatives failed to improve on the simple forecast. No model was activated. |
| [M10 dashboard](milestones/M10_ACCEPTANCE.md) | Compare six accounts at the same instant, customise each tab and practise M13. Synthetic records leave all three progress counters at zero. |
| [M11 reliability and security](milestones/M11.md) | Temporary local access, audit checks, restored emergency stops and recovery from failed checks were tested with synthetic data. |
| [M12 multi-market comparison](milestones/M12.md) | Seven invented instruments across six markets. Cost and limit examples only. No balance, order or progress changes. |
| [M12.1 exit comparison](milestones/M12_1.md) | Eight rules compared on invented price paths under two cost assumptions. One missed sale per selling rule in each set. No rule activated. |
| [M13 rehearsal](milestones/M13.md) | Follow a local journal, compare six accounts and rehearse interrupted coverage. This exercise uses invented records. |
| [M13 forward simulation](milestones/M13_FORWARD.md) | Compare twelve independent strategies in each cost profile. The dashboard tests use invented prices. The Windows simulator requires an owner start. No qualification credit. |
| [M12.3 competition](milestones/M12_3.md) | Adaptive lost under both cost profiles. Consensus skipped all stress entries. No model qualified. |
| [M12.2 machine learning](milestones/M12_2.md) | The simple forecast had the smallest average error across both cost profiles. The only positive mean depended on an unsold position. No model qualified. |

In M9 the same 24 hypothetical choices gained about 22 cents under
standard assumptions and lost about 25 cents when costs and delays
increased. Those amounts never entered an account. None of these
exercises started the 30-day learning period or earned qualification
credit.

## Read a separate Windows check

This section explains older reports only. Do not repeat the earlier collection.
The earlier Windows check tested your computer and the price feeds
over 30 minutes. It also ran a practice exercise with AUD 50 in
simulated money. A five-minute update meant the program was still
waiting for a test to finish.

| Message or number | What it means |
|---|---|
| Collected 900 of 900 | Each scheduled check ran. Some may still have found old or missing prices. |
| Missed 3 | Three check times were skipped. The report separates a late start from an earlier check taking too long. It cannot tell you why the computer was delayed. |
| Usable quote | A recent price was available from Kraken or Independent Reserve. Both are sources of market information. |
| Recent, matching trade | Someone completed an exchange recently enough for the system to use its price. The trade belongs to the public market. |
| Backup price test | The test temporarily hides the main price and checks for a suitable replacement. It also checks how long it takes to return to normal. |
| Review required | Inspect the warning even if the overall checks passed. A short problem can be hidden by a good average. |
| Summary copied | The summary is ready to paste. Wait for the next message to find out whether the results agree with each other. |
| Summary consistent | The totals agree with the saved report. Review any warnings before deciding whether another check is needed. |
| Summary review failed | Keep the report and mention this message when sharing the summary, even if a previous line said the test passed. |
| Checks incomplete or failed | Leave the test files where they are. Do not combine two runs or switch off checks. |

In one 30-minute test, all 900 checks ran. Kraken supplied 791
quotes and Independent Reserve supplied another 104. That left five
checks without a usable quote, grouped into two interruptions.
No scheduled check was missed. A message about an
expired price means the last update was too old. Receiving the same
update again cannot make the exchange happen more recently.

If asked for results, share only the summary copied by the verification
command in the private project conversation. Keep the full records,
computer details and account information private. A successful check
does not predict a profit or give permission to trade real money.

## Stop safely

For **Paper accounts**, follow [Pause and resume](#pause-and-resume-the-simulation)
or [Emergency stop](#stop-the-simulation-permanently). The remaining steps
apply to the offline practice copy only.

Select **Lock** if diagnostics are open. Close the practice tab. In each PowerShell window you opened
for this guide, hold **Ctrl** and press **C**. If asked to terminate the
job, type **Y** and press Enter. Wait for the prompt, then close the windows.
Closing a browser tab alone leaves the local programs running.
