# M13-69 - Compare every strategy across ten horizons

**Research only. Keep Trial C running by itself.** This step has no
writer, exchange connection, qualification credit or model promotion.
Never open, copy or inspect a live database for this comparison.
The [offline report](../USER_GUIDE.md#compare-all-ten-horizons) is a
single HTML file. You can inspect the invented example independently.

## What the comparison measures

The [experiment](../../backend/app/horizons/comparison.py) creates
ten groups of four accounts for each cost profile. Each account starts
with AUD 50. The 80 accounts represent alternatives. Do not add their
profits. Each owns its cash, position, depth allocation, loss allowance
and stop state. Each compares BTC and ETH before requesting a purchase.

The forecast and the deadline for requesting an exit use the same
interval from the decision. The intervals are 5, 10 and 30 seconds,
1, 2, 5, 15 and 30 minutes, and 1 and 4 hours. An earlier protective
or strategy exit takes priority. A deadline does not guarantee a fill.

1. Recompute each original observation and its paper decisions. Reject
   the report on any mismatch. Feed the verified observations to the
   [study](M13_1.md#forecast-timing-and-interpretation) in order.
2. Freeze the current predictions before learning from outcomes now
   available. Apply each profile's costs to the entry and exit quotes.
3. Require eight scored ensemble forecasts on this coin at this interval.
   Require a current estimated net return above 10 basis points (0.10%).
   Retain the [original price pattern and loss controls](M13_STRATEGIES.md).
   Apply the forecast rule to each coin before selecting between them.
4. For Adaptive Entry and Exit, also require two ready horizons for the
   coin. Subtract the mean absolute error of up to 32 recent forecasts
   at the selected interval. The remainder must exceed 10 basis points.
   Only the unrestricted control can select a different interval.
5. Pass the request to the original paper risk and settlement logic.
   Charge actual simulated fills once. Keep unpriced holdings unknown.
   Do not close a position just because the history ends.

**Baseline** assumes 0.10% exchange and 0.10% conversion on each side
with 250 ms latency. **Stress** assumes 0.15% each and 750 ms.
Both use the original spread, depth and venue rules. A loss of 0.5%
of assessed equity triggers a protective exit. Gaps or rejected sales
can cause larger losses. The daily purchase block, drawdown stop and
midnight checks still apply. The report shows actual overruns.

The four controls per profile use their original timing and entry
rules. Cash, Hold BTC and Hold ETH come from the verified original
accounts. A difference from a control can arise from both the forecast
filter and the deadline. Different horizons also have different
warm-up periods. The report does not rank or promote a winner.

## Coverage and gaps

Each missed interval or unusable observation invalidates outstanding
examples. Five new paired prices are necessary before the next example.
The study keeps learning that was already complete. It never creates a
price inside a gap. Read the scored and discarded counts for each market.

At exactly two seconds between observations, the four-hour study first
scores a prediction after 8 h 00 min 24 s. Eight scores need 8 h 00 min
38 s from a cold start. A longer run can still lack usable evidence.
A score counts a forecast outcome. A fill counts an executed paper
order. Signals include qualifying patterns while a position is open
or the account is blocked. A buy request counts a successful
reservation. These counts have different meanings. Overlapping forecasts
do not represent independent trades.

## Input and output boundary

**No Windows launch during Trial C.** Only after a separately confirmed
clean pause and verified copy, use the reviewed handover for a fresh
study checkout. Never move the originals or remove a stop. An interrupted
session needs separate review. The old lab command cannot run this study.

- The [launcher](../../backend/scripts/windows_comparison.py) requires a
  fresh verified main checkout named `Study-` and 32 lowercase hex
  characters under the local application data directory. The reader
  revision belongs to that checkout. Setup uses Git and the locked
  dependencies. The subsequent analysis blocks socket and process calls.
- The [input verifier](../../backend/app/horizons/stationary.py) accepts
  only the detached `Horizon-Offline-C` folder on Windows. Its five files
  are `RUN.lock`, `ANCHOR`, `ledger.db`, `market.db` and `depth.db`.
  The writer revision must remain M13-67. The reader holds read-only
  handles, checks both provider roles and the terminal pause seals,
  verifies the event chain, replays the original decisions and compares
  file identities and digests again before releasing the report.
- The verifier requires one complete session. It cannot establish
  provenance or the state of the original PC from a copy alone. A
  missing file, extra file, unsafe link, stop, unexpected session,
  changed record or incomplete result blocks delivery.
- Open `logs/Horizon-Comparison.html` only after the final terminal
  summary says `verified`. Keep it private. No report contains the
  original history, dashboard code, file paths or run identifier.
  If verification fails, keep the files. Ignore any incomplete output.
  The summary grants no restart authority.

## Checks

[Forecast and account tests](../../backend/tests/test_horizon_comparison.py)
exercise all ten deadlines, forecast thresholds, two-coin selection,
fee differences, independent accounts and protection after a price gap.
[Copy tests](../../backend/tests/test_horizon_stationary.py) exercise pause
seals, read-only access, rejected inputs and altered results.
[Report checks](../../backend/tests/test_horizon_report_ui.py) verify
the embedded code and style hashes. Offline Chromium tests covered
all 80 selections, eight metrics and narrow screens. A separate
14,425-observation synthetic study verified both fee profiles, both
markets, all four model outputs and all ten horizons. Native Windows
and owner market evidence are outstanding.
