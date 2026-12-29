# M13 - Paper accounts on incoming public prices

**28 December 2026, Brisbane. M13 remains open.** Chris approved a
separate owner-started Windows process for ongoing public observation,
operational paper trading and automatic research learning. This is the
first implementation. Engineering used synthetic prices only.
Chris observed live updates, benchmark purchases and research scores
on Windows. Endurance, recovery and qualification remain unverified.
Use [Horizon lab](M13_1.md) alongside the original session.

[Illustrated instructions](../USER_GUIDE.md#follow-paper-accounts-on-live-prices) |
[Security](../../SECURITY.md#forward-simulation) |
[Current sprint](SPRINT.md#sprint-12-goal) |
[Qualification](M13_OWNER.md#when-do-the-30-and-60-days-start)

## Start and stop on Windows

**Warning.** Public requests, storage and research updates continue
when you lock or close the page. No time limit stops this process.
The first session requires supervision. Use a trusted private PC.
Never supply an exchange key. Never expose the local port to a network.

1. Use standard PowerShell on the original private Windows profile.
   Do not run as administrator. Do not use a proxy, a remote console,
   redirection or a synced folder.
2. Check that you have Git for Windows with private repository access
   and 64-bit Python 3.12. Keep the system clock accurate.
3. Close the practice server. Keep port 8765 free. Check free space
   on the local disk. Allow for package setup and growing history.
4. Use the **Forward** command in the verified merge handover.
   Check that it names `windows_forward.py`. Never reuse the one-time
   observer command. Each start uses a new checkout of the pinned
   version. A changed revision or launcher must stop the procedure.
5. Wait for the terminal to finish verification. Type
   `http://127.0.0.1:8765/` in the address bar. Use the current
   private code from that terminal. Keep it out of URLs and reports.
   The terminal supplies a new code each hour.
6. Check the sample time and the eligible count before you interpret
   any gain. Check the account, cost profile and reason for its latest
   decision. Compare the **Trades** and **Learning** tabs separately.
7. Press **Ctrl+C** once in the original window to pause. Wait for
   confirmation that the account history and database digests were
   saved. Keep the complete folder. For a later restart, use the
   [resume procedure](#resume-the-original-version). A stop, lost file
   or failed check requires review.

For an emergency, follow the [permanent stop procedure](../USER_GUIDE.md#stop-the-simulation-permanently).
Do not delete, move, patch or replace any part of the saved run.
An emergency prevents further processing. It does not simulate a sale.
If a code leaks, stop the process and preserve the local evidence.

## Resume the original version

**Warning.** Use this procedure only after a confirmed clean pause.
Keep the original Forward checkout and the entire run folder. Never
fetch into the checkout, change the stored revision or clear a stop.

1. Check that the original writer has exited. Close the lab first.
2. Use the original Windows profile. Check that port 8765 is free.
3. Use **Resume After Pause** from the M13.1 handover. It requires the
   saved local checkout of `df318627e1a421d64ba4dbb1771986f0cb44507c`.
   The original start command will reject a newer main revision.
4. Wait for the new isolated copy of the same launcher to check the
   run history. If any check fails, preserve all files for review.
5. Check the same run identifier and start time. Check continuity of
   previous fills, balances and model updates. Expect a visible gap.
   New prices can change net worth. A pause cannot earn missing credit.

## Components and boundaries

- The [launcher](../../backend/scripts/windows_forward.py) verifies
  the checkout and isolated hash-locked dependencies. The supervised
  child checks its parent, directory, console, clock, revision, local
  files, free space and exclusive Windows lease. No task scheduler,
  cloud job, broker client or change to the practice settings.
- The [paper process](../../backend/scripts/forward_paper.py) binds
  IPv4 loopback exclusively before starting the fixed public sources.
  It runs the existing M2 workers with separate market and depth stores.
  The [reader](../../backend/app/forward/web.py) serves fixed assets and
  one authorised GET projection. A browser read never advances time,
  changes a balance or starts a worker. A future or over-six-second-old
  projection is unavailable.
- The [input checks](../../backend/app/forward/inputs.py) retain the
  original selected trades, receipt times, conversion decisions, venue
  rules and 20 depth levels per side. A two-second slot can occur only
  once. There is no interpolation or catch-up fill. M4 checks the exact
  selected references, depth and conversion. The stricter compatible
  venue rules apply. Invalid or stale inputs cannot supply an entry.
  A holding can still be valued separately if the other instrument
  fails. The same controls must confirm that holding and the shared
  AUD evidence. This retry cannot authorise any transaction or label.
- The [writer](../../backend/app/forward/accounts.py) shares validated
  observations across twelve independent AUD 50 accounts per scenario.
  Each has its own holdings, requests, fees, fills, losses, reservations,
  consumed liquidity and stops. Never add the two scenarios together.
  The [strategies](../../backend/app/watch_replay/comparison.py) include
  cash, single-lot BTC and ETH, momentum, reversion, reversal, logistic,
  ridge, forest, ensemble, consensus and adaptive selection.
- Baseline assumes 0.10% each for exchange and conversion and a minimum
  250 ms delay. Stress uses 0.15% each and 750 ms. The bid, ask and
  available depth also matter. A request must wait for a later eligible
  observation and exchange event. These are conservative local fill
  models. Neither scenario establishes a queue position or actual fees.
- The approved [M4 limits](M4.md) remain independent. The research
  sizing cap is the lower of AUD 10 and 20% of current equity.
  The original 0.5% projected loss, 2% daily suspension, 10% drawdown
  stop and 50% exposure limits still apply. Use long-only, funded,
  fill-or-kill simulated orders. No leverage, borrowing, deposits,
  transfers, short positions or real orders. A limit cannot guarantee
  an exit price. A minimum lot or cost can prevent a trade.
- The [research models](../../backend/app/watch_replay/research.py)
  use only earlier observations to predict a five-interval return
  after estimated costs. Score the stored prediction before updating
  with its outcome. The adaptive account uses prior errors after at
  least ten scores. It cannot change risk policy or promote a model.
  Overlapping labels share prices and need not match an account fill.
  Gaps and restarts invalidate pending examples. Updates already
  earned remain reproducible on restart. No external model service.

## Retention, interruption and accounting

The [private journal](../../backend/app/forward/store.py) lives under
`%LOCALAPPDATA%\AutoTrader-M13-Forward-v1`. Its first record binds the
revision, format, start and run identity. Each committed tick includes
the inputs, ranked market estimates, decisions, predictions and results.
The browser keeps a limited view of up to 120 observations and 40
recent fills per account. The journal retains the full run. Minute,
hour, day and week comparisons require the original starting sample
and an uninterrupted valued interval. A blank is not a zero return.

SQLite commits the compressed record with a chained digest. A flushed
staged digest permits recovery on either side of commit. Only then is
the snapshot published. A clean pause also records both closed database
digests. A restart checks the chain, recomputes decisions and learning,
compares results and checks the provider stores. A crash cannot supply
a missing close digest. Recovery cannot prove external custody or
detect replacement of every local trust record. Do not treat a hash
as protection against a compromised PC.

The first resumed observation interrupts continuity. The simulator
cannot complete an old request from prices after the break. Positions,
cash, realised results, fees and risk state persist. The writer avoids
new requests in the last 16 seconds before Brisbane midnight. Only a
verified uninterrupted cash-only boundary with no pending order can
carry the closing value into a new day. A holding or missing boundary
can block subsequent purchases. Never reset an account to lift that
block. A subsequent quote cannot repair the missing evidence.

Disk use grows with activity. A 130-observation synthetic exercise wrote
roughly 1 MB of journal data, excluding provider stores and setup files.
Reopening replays the full history and can take minutes or longer.
The process stops if free space falls below 512 MiB. That floor is
an emergency check, not an estimate of the space a session needs.
There is no automatic pruning of the paper journal or migration to a
different code revision. Check capacity before long runs.

### Failure reporting in the updated child

After a caught failure, the child keeps the original warning and exit
status 2. It can print one extra line with a fixed stage and category.
For example, `file_check/access_denied` identifies a file check and
`sampling/clock_change` identifies a clock discontinuity. A stage
describes where the error surfaced. It cannot prove the underlying cause.
Concurrent failures with different labels produce `multiple`.
Unknown failures can produce `unknown`. An external termination or
closed console can leave no detail.

The classifier uses known code objects, exception types and SQLite
error numbers. It emits no exception text, stack frames, session
identifiers or database values. It writes no new file. See the
[unexpected stop procedure](../USER_GUIDE.md#if-the-paper-process-stops-unexpectedly).
The original writer remains pinned to its own revision. Do not
change the writer revision on an existing run.

## Screening more markets

BTC and ETH are controls because their reference, depth and risk paths
exist. They have no established profitability advantage. The separate
[screen](../../backend/app/forward/markets.py) also observes public
SOL, XRP, BNB and ADA quotes against USDT. It checks spot filters,
size on both sides, spread, conversion liquidity, minimum lot and
stressed cost. Estimates use **Baseline**, even on the Stress view.
Lower round-trip cost ranks first. A stale or unpriced row cannot
rank. A rank cannot supply an account price, train a model or authorise
a purchase in a new instrument. An extra pair still needs redundant
references, full depth, venue validation and a matched comparison
on later periods. No price is an instruction to trade.

A separate [M12 illustration](M12.md) tests non-crypto affordability.
Run the fixed example and take the first priced row per category.
Apply the AUD 10 entry cap and AUD 0.25 initial loss budget to that
quantity. All prices, lots, sessions and fees below are invented.

| Example | Entry AUD | Immediate round-trip cost AUD | Stressed loss AUD | Fits both limits |
|---|---:|---:|---:|---|
| Fractional US share | 7.5200 | 0.0365 | 0.1854 | Yes |
| Currency | 8.3111 | 0.0402 | 0.2052 | Yes |
| Fund | 10.0100 | 0.0400 | 0.1399 | No |
| Australian share | 30.0300 | 0.0700 | 0.3697 | No |
| Metal | 97.7602 | 0.4701 | 2.4063 | No |

This only tests arithmetic. Actual access, fractional sizes, FX,
market hours, licensing and fees need separate verification before
any non-crypto connection. No broker or paid service was added.

## Development record and acceptance

On 28 December 2026 the Windows handoff, account writer, journal,
market screen, local reader and UI received 166 focused synthetic
tests. Fault cases include an interrupted commit, changed history,
stale reference, duplicate launch, startup pause, emergency latch,
invalid shared AUD input and a one-millisecond skew in an unheld
book. The last case preserves a valid peak and subsequent drawdown
stop on the other holding. Linux Chromium checks covered 320 to
1440 pixels, selection, gaps, lock and expiry. All screenshots use
invented data. The Windows lease and socket behaviour were simulated.

Check the PR handover for the reviewed revision and hosted checks.
The next acceptance evidence is a future clean pause and a verified resume on the same run. Record only the stage,
counts and observed behaviour. Do not upload codes, databases or
screenshots containing private session details. Preserve the earlier
[M4 failure](M4_ACCEPTANCE.md#historical-result-and-decision).

This research run grants **zero qualification credit**. Before any
qualifying trial, verify independent coverage, continuity, account
and model identity, order reconciliation, evidence retention and
freeze rules. Keep 30 accepted learning days, a separate frozen
candidate, 60 subsequent accepted paper days and 500 legitimate
simulated trades per candidate. All profitability and risk gates
still apply. No automatic promotion, real execution or M13 closure.
