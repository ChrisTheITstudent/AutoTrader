# M13-68 - Four Horizon lab strategies

**31 December 2026, Brisbane. Research only.** The owner approved four
independent strategies in the lab. Keep the lab closed during Trial C.
Do not change an existing checkout, read an active database, repin a
run or repeat a handover to see this feature.

## What the lab measures

The [reader](../../backend/app/horizons/reader.py) verifies the original
writer result before [analysis](../../backend/app/horizons/lab.py)
processes each observation. The lab reconstructs four extra accounts
for Baseline and another four for Stress. Each starts with AUD 50 in
cash and has a separate ledger, position, available depth and risk state.
Accounts are alternative experiments. They cannot share funds or
compete for liquidity. Do not add their returns.

The account table in **Strategies** uses the existing authenticated
snapshot. Only new verified events advance the state. Selecting an
account, switching profile and refreshing the browser cannot advance
the test. Closing the reader discards its derived state. The source
ledger, twelve original accounts per profile, writer version, licence
to launch and qualification credit remain unchanged. The historical
Windows launcher still expects its original matching Trial A revision.
This change adds no path to open Trial C.

## Decide on an entry

The [entry rules](../../backend/app/horizons/entry.py) use five consecutive
eligible paired observations. A gap clears that window. Let A through E
be the five estimated sale prices per unit in AUD after charges. Let B0
be the all-in purchase price now. E uses the current bid and B0 uses the
current ask. Both include the relevant side of the conversion spread.
For each coin, C must be below D and D below E. Each projected return
must exceed 10 basis points after costs. That margin is a screening
choice. No extra fee is deducted. Choose the strongest eligible coin.
An exact tie favours BTC in the fixed instrument order.

| Account | Additional entry condition | Request a sale |
|---|---|---|
| Bottom Reversal | C is below A and B. Estimate recovery to the lower of A and B. Test `min(A,B)/B0 - 1`. | Reach the projected return on actual cost or reach 10 seconds. |
| Peak Exit | E exceeds A. Test one repeat of the recent move with `(E/A)*(E/B0) - 1`. | After a positive net peak, two consecutive decreases in position P&L or a 60-second deadline. |
| Dynamic Trailing | Use the same entry opportunity as Peak Exit. | Reach the rising floor or the 60-second deadline. |
| Adaptive Entry and Exit | Require either entry pattern and an eligible forecast as described below. | Use the first of the peak, trailing and selected time rules. |

All four apply the same protective loss rule. Holding deadlines start
at the signal. A decision can precede a fill by several observations.
The time rule requests a sale at the first eligible opportunity at
or after the deadline. It cannot promise a particular holding period.

Adaptive Entry and Exit uses the existing [ten horizon studies](M13_1.md#forecast-timing-and-interpretation).
At least two horizons for that coin must each have eight scored ensemble
forecasts. The current prediction was frozen before training on that
observation. Subtract the mean absolute error of up to 32 already
resolved predictions from the current net forecast at each eligible
horizon. Select the largest remaining margin above 10 basis points.
Prefer the shorter horizon on a tie. Freeze the selected horizon for
this entry. Scores can overlap. This heuristic estimates neither a
guaranteed return nor an optimal horizon.

## Fees, fills and maximum loss

Each [hypothetical account](../../backend/app/horizons/strategies.py)
uses the existing [paper settlement path](../../backend/app/forward/accounts.py).
Baseline charges 10 basis points for exchange and 10 for AUD conversion
on each side, with 250 ms latency. Stress charges 15 and 15 with 750 ms
latency. The fill checks use verified depth, quantity steps, venue limits,
spread, available conversion capacity and actual event timing. These
are simulation assumptions.

1. The position size cannot exceed the lowest of available cash,
   AUD 10 and 20% of current equity. M4 can reduce the size or refuse it.
2. The [independent purchase check](../../backend/app/risk/pricing.py)
   evaluates the estimated stressed loss before reservation and again
   before a fill. It uses adverse price and conversion moves, spread,
   depth and charges. A loss above the allowance fails the check.
3. A short forecast places a cancellation on the purchase before
   reservation. Allow for latency so the cancellation takes effect one
   millisecond before the target. The exchange event time determines
   eligibility. A late receipt can still confirm a timely fill. The
   normal order lifetime remains in force on longer forecasts.
4. At purchase, freeze the second allowance for this position. It is
   0.5% of the lower of reservation and current equity, rounded down to
   eight decimal places. At AUD 50 this is AUD 0.25.
5. Compare estimated liquidation proceeds after costs with the amount
   paid including purchase fees. A net loss at or beyond the allowance
   triggers an exit. This trigger takes priority over the other exits.
   A refusal, a failed fill or a rebound cannot cancel the requirement
   to exit. An outstanding order must resolve before another request.
6. A missing mark stays unknown. If verified bids exist but the position
   cannot be sold in full, even the best bid on every unit may prove
   a breach. This optimistic bound can trigger protection. It never
   supplies equity, an assumed fill or a realised result.
7. Report the actual loss after settlement. Count each loss trigger once
   per position. Count a realised loss above the budget as an overrun
   and retain the largest excess. A pending exit is not a completed sale.

Dynamic Trailing and Adaptive Entry and Exit activate their trailing
floor at a net gain of AUD 0.05. The allowed pullback is the largest
of AUD 0.02, 30% of peak profit and the mean absolute change in net P&L
over up to five recent intervals. Cap the pullback at half the peak.
Round the floor up to eight decimal places and never lower it. A gap
clears the change and decline history. Existing protection survives.

A 2% daily loss suspends new purchases. A 10% drawdown from peak equity
stops that account. A terminal stop can leave an unsold holding.
Missing midnight evidence blocks purchases. The simulator can refuse a
request near midnight. A gap can delay or prevent settlement. No rule
permits a synthetic fill, risk override or reset.

## Verification and next step

- [Entry tests](../../backend/tests/test_horizon_entry.py) cover fee-sensitive
  edges, forecast timing, gap resets and horizon ranking.
- [Protection tests](../../backend/tests/test_horizon_protection.py) cover deadline
  cancellation, a delayed confirmation, a failed exit, below-minimum
  holdings, trailing floors, midnight, suspension and terminal drawdown.
- [Integration tests](../../backend/tests/test_horizon_strategies.py) use
  temporary journals and synthetic provider data. They verify the same
  results for a prefix with and without later prices on disk, all eight
  accounts, independent cash flows, failed verification and unchanged
  source files. [UI checks](../../backend/tests/test_horizon_ui.py)
  retain the single read-only route pattern.
- A separate accelerated replay covered 1,789 invented observations
  across 1,800 scheduled slots. Two fresh readers produced identical
  strategy results. Source files were unchanged. Offline Linux Chromium
  checks covered both profiles, all tabs, locking and widths from
  320 to 1,440 pixels.

No owner data was used. These tests establish behaviour on the tested
paths. They do not establish profitability, native Windows performance
or safe coexistence with the writer. Keep M13-54 and M13-55 on hold.
Before a later integration, verify clean history from a stationary copy
and measure the additional replay time and memory separately.
