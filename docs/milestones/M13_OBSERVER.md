# M13 - Market watch on Windows

[Horizon lab](M13_1.md) reads the separate forward ledger. It cannot
use this observation or grant permission to repeat it.

This observation is complete. Only the [separate forward session](M13_FORWARD.md)
can collect further public prices. Never clear the original marker.

[What to check](M13_OWNER.md) | [Safety limits](../../SECURITY.md) |
[Tracker and chart requirements](M13_MONITORING.md)

Chris approved **one owner-started session of up to 30 minutes**.
The session displays public BTC/USDT, ETH/USDT and USDT/AUD prices.
It cannot create an account, place an order, train a model or earn
qualification credit. Chris confirmed that prices were visible.
**The single observation permission is used.** Keep this procedure
for reference. Do not start it again. For the saved data, use
[the private comparison](M13_REPLAY.md).

## Before you start

**Warning.** Starting the observer consumes the single permission.
The timer starts in the terminal before the dashboard opens. A failed
connection can consume the permission. A browser refresh cannot
restart the timer.

- Use a private Windows terminal on your own PC.
- Use 64-bit Python 3.12, Git for Windows and your existing access to the private repository.
- Use your normal Windows account. Do not run as administrator.
- Use a trusted network. The launcher refuses a detected proxy.
- Check the PC clock. Keep the PC awake for the test.
- Allow time for setup before the 30 minutes. Keep local port 8765 free.
- Do not use a shared screen, transcript, pipeline or output redirection.

## Start the approved session

1. Open PowerShell.
2. Use the single command block from the verified merge handover.
3. Wait for the reviewed revision and launcher checks.
4. If a check fails, stop. Keep the message and the files.
5. Wait for the private session code in the terminal.
6. Type `http://127.0.0.1:8765/` directly into the address bar on the same PC. An external link can return HTTP 403.
7. Check the address and the **Live prices only** label.
8. Enter the 43-character code in **Session code**.
9. Select **Open dashboard**.
10. Decline any browser prompt to save the code.

![Market watch access screen with an empty code field.](../images/market-watch-open.webp)

The command checks out a fresh copy under Local AppData. It checks
the reviewed main commit and the SHA-256 of the launcher before
running it. Git may require access to the private repository during
setup. Python installs locked packages in the new checkout. No Node
installation, Docker service, exchange login or trading key is needed.

**Warning.** If another page asks for the code, do not enter it.
If the application asks for an exchange password, API key or
payment, press **Ctrl+C** in the terminal.

## Read the screen

![Engineering screenshot with invented values. Three charts show price, update age, provider, coverage and gaps.](../images/market-watch.webp)

This screenshot uses invented numbers. Your screen will show the
observations available during your own session. All times are
Brisbane time. The top values show the latest usable sample.
The chart shows earlier observations, including expired readings.
A gap separates the lines when evidence is missing.

1. Check **Session time left**.
2. Check the source and age of each price.
3. Move the pointer over a chart to inspect the same time on all three charts.
4. Use **Inspect readings** and the arrow keys for individual intervals.
5. Select **Latest** to follow the newest sample.
6. Use **Lock** before you leave the screen.

A dash means no usable current price. The last valid time can
remain visible. A missing AUD reference removes both AUD estimates.
A valid USDT price can remain visible. A quote midpoint is the
average of a bid and an ask. It is an indication only. No amount
on the screen confirms that an order could have filled.

## Stop and check the result

**Warning.** Closing or locking the browser leaves collection active.

1. To stop early, press **Ctrl+C** once in the original terminal.
2. Otherwise, leave the terminal open until the timer ends.
3. Wait for the final local checks and the JSON summary.
4. Close the local page.
5. Keep the code, raw readings, screenshots, database and paths private.
6. If you want the result reviewed, share only the final summary line.

| Summary field | Meaning |
|---|---|
| `status` | `complete` means the observation timer ended. `stopped` means early termination. Neither proves coverage. |
| `scheduled`, `samples`, `unsampled_slots` | A full session has 900 two-second intervals. The unsampled count includes any remaining intervals after an early stop. |
| `btc`, `eth`, `aud` | Intervals with a usable value for that individual series. The same trade may appear more than once. |
| `all_three`, `coverage` | Intervals with all three available. Full means 900, partial means 1 to 899, none means zero. These are counts of price samples. |
| `local_reopen_verified` | The program reread the saved inputs and reproduced the sampled display records. This cannot validate the accuracy of a provider or an execution. |
| `credit` | Always zero. |

If the browser loses the connection, it discards the code. Check
that the original terminal still shows the same active session
before entering the code again at the verified address. If the
terminal exits, do not reconnect. If the summary is missing, treat
the run as unverified. Keep the files. Do not remove the marker,
retry the launch or use an older observation script. Report only
the stage that failed. A new session requires separate approval.

## Technical boundary

The [launcher](../../backend/scripts/windows_observer.py) checks
the console, Windows profile, Git origin, main revision, index and
working files. It makes a clean environment, verifies package
hashes and checks imports offline. The [child](../../backend/scripts/live_observer.py)
binds the local socket before taking the exclusive
`AutoTrader-M13-Windows-Observation.once` marker in Local AppData.
The marker stays in place after a crash or interruption. This
assumes a trusted PC and an intact local profile. It cannot detect
a deleted marker or a restored copy of the whole machine.

The child checks monotonic and wall time. A separate parent
watchdog permits up to 60 seconds for child startup and up to
10 seconds for shutdown after the deadline. Cleanup does not
authorise more observations. The browser cannot start or extend
the session. The [local reader](../../backend/app/observer/web.py)
serves three fixed assets and one authenticated GET route,
`/api/observation`. The session code stays in page memory. The
reader rejects foreign hosts and origins. No remote listener,
practice database, account ledger or trading service is used.

The public workers use the [existing M2 policies](M2.md).
Binance supplies aggregate trades and best quotes. Kraken and OKX
supply comparison trades. USDT/AUD references use Kraken,
Independent Reserve, BTC Markets, CoinJar and OKX. A worker may
reconnect during this session. This does not reset the timer.
There is no candle backfill or full crypto depth archive.

The [projection](../../backend/app/observer/prices.py) uses the
selected trade only. It requires a current provider decision and
a qualified source. It rejects future observations and conflicts.
It retains the 2.5-second decision limit and the original trade,
receipt and quote limits. It labels the AUD basis separately.
An AUD estimate multiplies the selected price by an aligned rate.
The browser also checks expiry and withholds delayed readings.
The two-second display schedule changes no risk or exit policy.

[Local evidence](../../backend/app/observer/session.py) remains
under `logs/market-watch` in the isolated checkout. The SQLite
file `public.db` contains provider and audit records. The file
`samples.ndjson` holds the sampled decisions and their inputs,
including receipt times. Each sample is flushed before publication.
At shutdown the program checks all saved projections and the
running digest before writing `result.json`. This is sampled
evidence. It cannot establish every intervening tick, available
execution depth, order settlement, profitability or uninterrupted
availability. Keep the [failed M4 result](M4_ACCEPTANCE.md#historical-result-and-decision).

## Engineering checks

[Observer tests](../../backend/tests/test_observer.py) and [launcher
tests](../../backend/tests/test_windows_observer.py) use synthetic
readings and isolated processes. An accelerated 900-interval check
skipped one interval and interrupted the AUD source. It reproduced
899 samples with 759 complete sets and partial coverage. A separate
loopback browser test verified expiry and shutdown without starting
a real provider. Linux Chromium checks covered 320 to 1,440 pixels.
Chris saw prices on Windows. Final coverage and recorded evidence
remain unverified.
