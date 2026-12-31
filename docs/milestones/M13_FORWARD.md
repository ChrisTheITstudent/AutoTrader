# M13 - Paper accounts on incoming public prices

**31 December 2026, Brisbane. M13 remains open.** Use the
[paired Trial D procedure](../USER_GUIDE.md#start-trial-d-with-horizon-lab).
Keep earlier sessions closed. Trial C stopped during a provider inspection
before publication. Never open that interrupted run with the new reader.

[Illustrated instructions](../USER_GUIDE.md#follow-paper-accounts-on-live-prices) |
[Security](../../SECURITY.md#forward-simulation) |
[Current sprint](SPRINT.md#trial-a) |
[Qualification](M13_OWNER.md#when-do-the-30-and-60-days-start)

## Fresh Trial D

The writer verifies the previous trial folders, identities and revision
pins. It holds their lock files for the session. It can only claim a new
`AutoTrader-M13-Trial-D` directory. The launcher checks both ports and
releases 8766 for the separate [companion](M13_1.md#paired-trial-d).
Only the paper process owns the new lease. Its two inspections and all
existing stop, risk and freshness checks remain mandatory. See the
[new schedule](M13_PROVIDER_INSPECTIONS.md#trial-d-publication).

## Fresh Trial C

**Historical only. Keep this trial closed.**

Use only the reviewed [Trial C procedure](../USER_GUIDE.md#start-trial-c)
once. The [supervisor](../../backend/scripts/windows_forward.py) verifies
a fresh checkout, checks earlier histories for stops and prepares locked
dependencies. It creates `%LOCALAPPDATA%\AutoTrader-M13-Trial-C` exclusively.
The `--trial-c` handoff binds the [shared child](../../backend/scripts/trial_b.py)
to that new directory. The child reserves both local ports, tests Windows
database sharing on disposable files and checks the earlier histories
before acquiring the new writer lease.

The child retains the [earlier protections](../../backend/scripts/windows_ancestry.py)
on the original run, checkpoints and Trial A. It holds the continuation
claim and the continuation and Trial B pins read-only. It checks the
identities and metadata of the five plain files in each of those last
two histories throughout the session. An unexpected file, changed pin,
stop or emergency latch blocks operation. Trial C never connects to an
earlier database through SQLite or attempts to repair it.

Each strategy starts with AUD 50 in each profile. No earlier balances,
orders or learning transfer. Trial C has no resume path. The
[provider schedule](M13_PROVIDER_INSPECTIONS.md#trial-c-scheduling)
can miss one observation during contention. Every capture and publication
still requires a successful inspection. A [stop report](M13_PROVIDER_INSPECTIONS.md#read-a-stop-report)
can help identify the timing of another failure.

## Fresh Trial B

**Historical only.** Trial B used revision
`1a089741eecb64fa91c93bd56b78683720056a4d`. Preserve its checkout and
`%LOCALAPPDATA%\AutoTrader-M13-Trial-B`. Do not repeat the
[Trial B procedure](../USER_GUIDE.md#start-trial-b).

## Separate supervised continuation

Preserve the original folders, continuation and external claim.
Do not repeat the continuation procedure.

## Start and stop on Windows

**Historical Trial A procedure.** Trial A showed prices and learning
in both profiles on Windows. It stopped with `file_check/validation`
before Horizon lab opened. A later inventory found no current file
anomaly or low-space warning. The earlier cause remains unknown.

**Hold.** Keep earlier simulations and Horizon lab stopped. Preserve
the pinned programs and histories. Do not repeat the first start.
The steps below document the original procedure. Wait for a new handover.

**Warning.** Public requests, storage and research updates continue
when you lock or close the page. No time limit stops this process.
The first session requires supervision. Use a trusted private PC.
Never supply an exchange key. Never expose the local port to a network.

1. Leave the earlier simulator and lab stopped. Keep both checkpoints
   and the earlier checkout and run folder intact.
2. Use standard PowerShell on the original private Windows profile.
   Do not run as administrator. Do not use a proxy, a remote console,
   redirection or a synced folder.
3. Check that you have Git for Windows with private repository access
   and 64-bit Python 3.12. Keep the system clock accurate.
4. Close the practice server. Keep port 8765 free. Check free space
   on the local disk. Allow for package setup and growing history.
5. If `%LOCALAPPDATA%\AutoTrader-M13-Trial-A` exists, stop. Keep it
   intact, even if it appears empty. Do not create this folder yourself.
6. Use the **Forward** command in the reviewed Trial A handover once.
   It starts `windows_forward.py` with `--revision`, the exact verified
   merge revision and `--new`. If a check fails, preserve all files.
   Do not retry or use a different launcher.
7. Wait for **Forward paper only**. Open `http://127.0.0.1:8765/`.
   Use the current private code from that terminal. Keep it out of
   URLs and reports. The terminal supplies a new code each hour.
8. Complete the [stability check](../USER_GUIDE.md#start-with-trial-a)
   with the simulator alone. Verify advancing prices, observations
   and research updates. Keep [Horizon lab](M13_1.md) closed until
   this check passes.
9. To pause, follow the [pause procedure](../USER_GUIDE.md#pause-and-resume-the-simulation).
   A missing confirmation, lost file or failed check requires review.

The current [permanent stop procedure](../USER_GUIDE.md#stop-the-simulation-permanently)
applies only to Trial C.
Do not delete, move, patch or replace any part of the saved run.
An emergency prevents further processing. It does not simulate a sale.
If a code leaks, stop the process and preserve the local evidence.

## Resume the original version

**Warning.** Leave the archived run in `AutoTrader-M13-Forward-v1`
stopped. Its earlier handover does not apply to Trial A.

After a clean Trial A pause, keep the exact `Forward-` checkout and
the full Trial A folder. A future resume requires separate verification
of the revision, history, stop state and database digests. Wait for
that review. Never fetch into the checkout, change the stored revision
or clear a stop. The `--new` command cannot resume any run.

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
`%LOCALAPPDATA%\AutoTrader-M13-Trial-A`. The launcher creates this
directory in one exclusive operation. It cannot select a backup or
fall back to another history. The first record binds the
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

A handled failure retains exit status 2 and the bracketed category.
The [copyable report](M13_PROVIDER_INSPECTIONS.md#read-a-stop-report)
uses approved categories, numeric locations and aggregate timings.
The process does not print exception messages or values from the
stack. No diagnostic file enters the data or program folders. A
failed report cannot enable another attempt. The old pinned versions
cannot produce these fields. Never patch an existing checkout.

The updated checks can report `zero_links`, `unsafe_metadata`,
`unexpected_entry`, `low_space` or `stop_present` without naming a
file. Trial A's earlier `validation` label cannot distinguish these.

### Provider rollback journals

Trial C uses [coordinated inspections](M13_PROVIDER_INSPECTIONS.md).
A provider rollback journal present at a full inspection stops the run.

**Earlier approach in PR #124.** An accelerated Linux test reproduced
a timing race during SQLite commits. A provider rollback journal could report zero hard links
while SQLite removed it. The next check found no file or a new
regular file. This test cannot establish what happened on Windows.

That version allowed the running writer to repeat a metadata query.
For `market.db-journal` or `depth.db-journal`, the first result must
show a regular file with no reparse point and zero links. The writer
checks the path once more immediately. It must confirm that the file
vanished or that it is a regular file with one link and no reparse
point. It also rechecks the directory identity, stop marker and free
space. A second zero count or any other failure stops the session.

This check never repeats a transaction or restarts the simulator.
Startup, recovery, the ledger, stop markers and all other file checks
retain their existing rules. The pinned Trial A program is unchanged.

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

Four synthetic Trial C launcher integration cases passed, including
an emergency stop. Native Windows startup, sustained price updates
and a clean pause still need verification.

On 28 December 2026 the Windows handoff, account writer, journal,
market screen, local reader and UI received 166 focused synthetic
tests. Fault cases include an interrupted commit, changed history,
stale reference, duplicate launch, startup pause, emergency latch,
invalid shared AUD input and a one-millisecond skew in an unheld
book. The last case preserves a valid peak and subsequent drawdown
stop on the other holding. Linux Chromium checks covered 320 to
1440 pixels, selection, gaps, lock and expiry. All screenshots use
invented data. The Windows lease and socket behaviour were simulated.

See [PR #123 verification](SPRINT.md#verified-in-pr-123). Standalone
stability, lab coexistence and continuation remain on hold. After a
new handover, verify the simulator alone before lab coexistence.
Record only the stage, counts and observed behaviour. If a failure
occurs, use the [stop procedure](../USER_GUIDE.md#if-the-paper-process-stops-unexpectedly). Do not
upload codes, databases or terminal images. A clean pause and a
separately verified resume remain pending. Preserve the earlier
[M4 failure](M4_ACCEPTANCE.md#historical-result-and-decision).

This research run grants **zero qualification credit**. Before any
qualifying trial, verify independent coverage, continuity, account
and model identity, order reconciliation, evidence retention and
freeze rules. Keep 30 accepted learning days, a separate frozen
candidate, 60 subsequent accepted paper days and 500 legitimate
simulated trades per candidate. All profitability and risk gates
still apply. No automatic promotion, real execution or M13 closure.
