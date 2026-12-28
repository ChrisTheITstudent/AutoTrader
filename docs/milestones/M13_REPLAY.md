# M13 - Review a saved observation

For ongoing paper results, use [Horizon lab](M13_1.md). Never
substitute the active forward folder for the closed recording below.

Chris confirmed that BTC and ETH prices reached Market watch on
Windows. The session is read-only. Chris approved a private replay
and development of account comparisons that process one observation
at a time. The observation closed with partial coverage. Its results stay
private. The [forward writer](M13_FORWARD.md) starts separately. The existing [qualification gates](M13_OWNER.md#when-do-the-30-and-60-days-start)
and every safety threshold still apply.

## Run the private comparison on Windows

**Warning.** Do not start Market watch again. Do not open a new
feed. Do not send the recording, the report or a session code to
another computer.

1. Wait for the original PowerShell session to finish. Check for
   `local_reopen_verified` set to `true`. A stopped session can
   provide a partial comparison.
2. Keep the original directory and the one-use marker in Local
   AppData. Do not rename or edit them. Do not copy files into
   `logs\market-watch`.
3. Use your normal Windows account. Open a private interactive
   PowerShell terminal. Use the same trusted PC, 64-bit Python
   3.12 and Git for Windows. Do not use a pipeline or a transcript.
4. Run the reviewed **Replay** command from the handover. Check
   that it names `windows_replay.py`. Stop if it names
   `windows_observer.py`. The new checkout and locked package
   installation require internet access. The comparison runs offline.
5. Wait for the summary with scope `m13_private_comparison`. Open
   only the new `logs\comparison.html` after successful verification.
   It needs JavaScript. It needs no server, password or code.
6. Keep the HTML private. It contains the estimated transactions.
   To discuss results, use only the aggregate summary. Closing the
   report has no effect on the original recording.

If setup stops, note the reported stage. Keep the files intact.
A missing marker, an unfinished recording, two candidate directories,
a journal, an invalid receipt or an unexpected schema stops the
comparison. Do not delete a marker, remove a journal, change a
revision, repair a file or lower a limit. A new read of the same
verified recording uses a fresh Replay checkout and starts from
the beginning. It cannot resume collection or extend the observation.

## Read the results

Use the [illustrated walkthrough](../USER_GUIDE.md#compare-the-recorded-session).
Check the counts before reading returns. A display price can be
available when the corresponding bid or offer is missing. A complete
timer can still have gaps. Check the last recorded time. An early
stop does not project the remaining minutes.

- Each strategy has its own AUD 50. The twelve rows are alternative
  experiments. Do not add their balances or share their positions.
- A request is a possible action. A trade is a later estimate. The
  exchange did not receive either. Read the reason for refusals.
- Available AUD excludes cash reserved for a purchase. Asset value is
  the estimated AUD proceeds from selling the entire holding after
  fees. Net worth includes **all** cash, including the reserved amount,
  plus asset value. Net profit or loss is net worth less AUD 50.
- Realised profit covers closed positions. Unrealised profit includes
  the estimated cost to exit. Fees paid cover posted estimates only.
  Do not subtract fees again. A zero with no trade is different from
  a missing estimate. An unavailable final mark or an outstanding
  request withholds the final net result.
- A missing observation, missing mark, incomplete window, stop or
  unresolved account makes comparisons provisional. A missing market
  cannot hide a known gain or loss in another holding. Never rank
  provisional results. Even a full window is only a short estimate.

## Evidence and timing

The [Windows launcher](../../backend/scripts/windows_replay.py)
checks its pinned helper, a fresh main checkout, the original
one-use marker and one closed recording from the [verified observer](https://github.com/ChrisTheITstudent/AutoTrader/commit/5e44a19f92cd45768534dff4a4ea36e32bdc202b).
The separate interpreter restricts socket, subprocess, database
and file activity. The [reader](../../backend/app/watch_replay/evidence.py)
checks file types and sizes, SQLite schema and integrity, the exact
header, ordered slots, canonical rows, digest and coverage totals.
It opens SQLite in immutable read-only mode. It checks the database
digest before and after. The old receipt binds the samples only.
This cannot prove that the original database never changed before
replay. A trusted PC and original files are essential.

Use the M2 decisions in the saved samples. A paired observation
requires both current primary trades with matching WebSocket records,
a usable AUD reference and a matching conversion quote. Reject
conflicting, stale or later evidence. Use only the latest crypto
best bid and offer received strictly before the sample, within two
seconds. Book tickers have local receipt times. They cannot prove
exchange event time, deeper liquidity, queue position or order fills.
The recorded AUD last trade is a check, never a conversion price.
Do not substitute a midpoint, repair a gap or reconstruct ticks.
The [M4 historical failure](M4_ACCEPTANCE.md#historical-result-and-decision)
remains 17 matches out of 148. This study cannot repair that result.

## Account and cost assumptions

The [ledger](../../backend/app/watch_replay/ledger.py) models one
long position and at most one pending request per account. Each
profile runs on the same observations. These are research inputs,
not verified venue charges, filters or executable order terms.

| Scenario | Exchange charge per side | AUD conversion charge per side | Earliest new quote |
|---|---:|---:|---:|
| Baseline | 0.10% | 0.10% | 250 ms after decision |
| Stress | 0.15% | 0.15% | 750 ms after decision |

Buy at the offer and sell at the bid. Use conversion offers on
purchases and bids on sales. The two spreads are in the prices.
Use a 0.01 USDT price tick, 0.00001 AUD conversion tick, BTC step
0.00001 and ETH step 0.0001. Assume a 5 USDT minimum. Cap the
initial request at the lowest of AUD 10, 20% of equity and free cash.
Round down. Try smaller sizes in 5% steps. Never increase size to
force a trade. A size below the venue minimum can leave cash idle.

A request follows the observation by 1 ms. Limit adverse movement
to five basis points, rounded inwards. Use a new update received
after the latency floor in the next scheduled slot only. Require
the entire quantity and enough conversion capacity. There are no
partial fills in this study. An incomplete pair blocks new requests
and fills. A missed opportunity expires. Recheck the independent
[M4 pricing limits](../../backend/app/risk/pricing.py) before debit.
Never exceed the original reservation. Charge the [M3 settlement](../../backend/app/paper/replay.py)
once and reconcile each posting to cash and basis. An open lot
requires sufficient bid liquidity to value it. The two-second
schedule cannot resolve subsecond execution or test 500 ms exits.

Apply the existing exposure ceiling, 0.5% stressed risk allowance,
1% price and 1% conversion shocks, 2% daily suspension and 10%
peak drawdown stop. Preserve emergency stops. A missing Brisbane
midnight blocks further purchases. This recording lacks execution
depth and the full M4 evidence. No estimate is a trading permission.

## Strategies and learning

These observation variants use realistic price scales and
risk-limited lots. They differ from the fixed synthetic trials.
They cannot reproduce or supersede their historical results.

| Account | Decision while flat |
|---|---|
| Cash | Leave AUD 50 in cash. |
| Hold BTC and Hold ETH | Request one permitted lot in the named asset. Keep the position open. |
| Momentum | Apply the preceding four-interval return to current net sale value. |
| Mean reversion | Compare the average of the previous four sale values with current purchase cost. |
| Reversal | After a decline and an uptick, test a return to the sale value four intervals ago. |
| Logistic, Ridge, Forest | Estimate net return with a probability model, regularised regression or five fixed trees with updated leaf estimates. |
| Ensemble and Consensus | Use the average or the lowest of the three forecasts. |
| Adaptive | Select the lowest mean absolute error from earlier scored predictions with at least ten scores. No model is promoted. |

Active variants require a positive estimated edge after costs.
Choose the larger estimate across both assets. Resolve ties in BTC
order. Request an exit after four held intervals to target sale on
the fifth. A refusal can extend the holding period. No forced closing
sale, trailing setting change, short position or borrowing is allowed.

The [incremental comparison](../../backend/app/watch_replay/comparison.py)
returns both cost profiles and all account points after each validated
input. Rebuild state from the verified beginning. There is no live
adapter. The [research study](../../backend/app/watch_replay/research.py)
maintains separate state per asset and profile. It uses past moves,
activity and the cost of a round trip. Predict before updating. After
five uninterrupted intervals, score the original prediction against
the later net sale quote divided by the earlier all-in buy quote,
less one. Then update the research model. The first possible forecast
is slot 17 and the first score is slot 22. Discard unresolved examples
across gaps. Never count a pending prediction as a win. Training limits
each return to plus or minus 100%. Scores use the full outcome.

Forecasts overlap. The forecast starts at the decision quote, while
a simulated purchase can fill later. Direction accuracy, forecast
error and account profit answer different questions. All learning
state is temporary. Closing the comparison leaves no reusable model,
service, external API, order connection or qualification record.

## Why two markets

BTC/USDT and ETH/USDT are the existing pairs covered by M2 and
the M4 execution model. USDT/AUD converts values. [M12](M12.md)
compared invented examples across six market categories. It did
not establish a winner. The recording cannot price another asset.

For a later expansion, keep this pair as a control. Specify candidate
spot pairs before inspecting returns. Test the minimum affordable
round trip within the same risk budget, venue rules, quote coverage,
spread, liquidity, conversion costs and outage recovery. Compare
independent AUD 50 portfolios on matched periods with and without
the extra pairs. Report idle intervals, turnover, drawdown and
after-cost results on later unseen periods. Keep non-crypto venues
separate until their trading hours, access, minimums and fees have
been checked. This proposal adds no instruments or feeds.

## Development record

On 28 December 2026 engineering used only synthetic data. The
[reader](../../backend/tests/test_watch_evidence.py), [launcher](../../backend/tests/test_windows_replay.py),
[accounts](../../backend/tests/test_watch_comparison.py) and
[models](../../backend/tests/test_watch_research.py) cover refusal,
chronology, missing evidence, delayed feedback, accounting and stops.
A 900-slot synthetic recording reopened with all paired samples.
A separate 896-sample exercise tested missing slots, gaps and both
profiles. In a 12-sample fixture, the momentum account bought at
101 USDT and sold at 100.99. Fees were AUD 0.03789082307. Including
the price difference and conversion spread, the net loss was
AUD 0.04514601. This is an accounting check with invented prices.

Browser checks used Linux Chromium at widths from 320 to 1440 pixels.
The replay kept the balance chart visible while switching detail tabs.
The practice tracker hid stale data and resumed after a new verified
synthetic update. No external data source was used.
These checks do not verify the owner's recording or native Windows
execution. See the [sprint board](SPRINT.md) for acceptance and the
remaining operational decisions.
