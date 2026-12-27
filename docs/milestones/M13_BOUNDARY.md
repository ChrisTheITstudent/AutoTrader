# M13 - Carrying one account across Brisbane midnight

**Blocked for forward use.** The [tracker](M13.md) starts three
independent examples at AUD 50. A continuing account must carry its
own cash, holdings, outstanding orders, costs, peak, suspensions and
stops. Starting another example cannot stand in for that evidence.

## What happens at midnight

The [M4 reconciler](../../backend/app/risk/reconcile.py) verifies a
recorded provider decision only at its observation time. At the day
change, the [risk engine](../../backend/app/risk/engine.py) needs a
verified valuation effective at the boundary before the first new
event. A last quote just before midnight and a later good quote do
not establish coverage between them. A tick exactly at midnight does
not extend the preceding decision. This holds even if both prices
agree. Increasing the dashboard update rate cannot cure it.

When coverage is missing, `boundary_missing` remains set. The risk
engine refuses additional purchases, including a previously reserved
purchase awaiting settlement. It can consider a sale that reduces an
existing holding only if all applicable checks pass. Suspension and
emergency stop remain independent. The [performance reader](../../backend/app/backtest/returns.py)
withholds daily results, net profit and return. A replay status of
`complete` means the replay reached the end of the event history.
Check the separate performance status and reasons.

## Reproduce the interruption tests

Use a separate checkout with the [locked backend dependencies](../USER_GUIDE.md#open-a-separate-practice-copy).

1. Open PowerShell in the backend directory.
2. Run the interruption tests.

   ```powershell
   .\.venv\Scripts\python.exe -B -m pytest -q tests/test_m13_midnight.py
   ```

3. Check that all 16 tests pass.
4. If a test fails, keep the failure report for review.

A pass confirms that the application withheld an unsupported return.
It does not establish a valid return across midnight.

The [test](../../backend/tests/test_m13_midnight.py) uses the existing
synthetic BTC and ETH archive builder, AUD conversion, published M4
evidence, simulator and independent risk engine. It exercises each
case under baseline costs and higher costs with longer latency.
All 16 cases use separate temporary SQLite files. No actual clock,
provider, model or strategy selection participates in the decisions.

Each case starts four seconds before Brisbane midnight and supplies
21 observations at 500 ms intervals through six seconds after midnight.
A stop can end processing early. Compare the uninterrupted account
with an identical account that loses the last pre-midnight reply,
rolls back the midnight write, then commits that write and loses its
reply. Reopen the store after each fault and compare the exact prefix.
Verify the final journal and account against the uninterrupted run.
These are transaction faults, separate from [abrupt process exits](M13.md#evidence-and-remaining-work).

| Synthetic case | Result under both cost assumptions |
|---|---|
| Uninterrupted prices | Two new purchase requests refused. An existing position can close once. |
| Partial purchase | Of 0.061 BTC requested, 0.060 fills and 0.001 cancels. The sale closes only the filled quantity. |
| Sale status unknown | Suppress the mark during uncertainty. Cancel the unresolved sale on recovery and retain 0.060 BTC. |
| Missing depth at midnight | Leave the value missing at the affected point. A later valid sale cannot repair the earlier gap. |
| Temporary loss before midnight | Daily suspension survives a price recovery, the boundary and restarts. |
| Emergency stop at midnight | Seal after observation nine with 0.060 BTC still held. Reject resume and permit verification. |
| Purchase in flight | Reject settlement at the boundary. Leave cash at AUD 50 with no fill. |
| Sale in flight | Settle a verified sale of the existing position once, preserving costs. |

In the first case cash after the sale is AUD 49.95711438 under
baseline costs and AUD 49.93912127 under stress. These are ledger
balances. Neither is a valid cross-day performance result. The tests
reconcile posted cash, remaining basis, realised amounts, fees and
order identity. They cannot establish profitability, power-loss
durability, Windows reliability or provider continuity.

**All 16 cases withhold cross-day performance. All earn zero credit.**
The [original M4 historical failure](M4_ACCEPTANCE.md#historical-result-and-decision)
remains unchanged.

**Warning.** A missing valuation can hide a loss.

- Keep the original archives.
- Do not assume a validity period for a price.
- Do not reset a daily limit.
- Do not restart a stopped account.
- Do not add balances from separate runs.

## Decision reserved for Chris

The [owner protocol](../../CONTRIBUTING.md) reserves material changes
to provider qualification or risk architecture for explicit approval.
Chris approved the isolated prototype and tests on 28 December 2026.
See the [two-day study and results](M13_PROTOTYPE.md). Chris then
approved [M4 and M6 integration](M13_INTEGRATION.md) for synthetic
data only. The original control still refuses unverified returns.

The original prototype approval covered three tasks.

1. Retain the current point-only behaviour as the control and preserve
   existing recordings byte for byte. Separately model a versioned
   record of the ordered transitions that affect the boundary. Bind
   provider decisions, source sequences, BTC and ETH depth, AUD
   valuation, order reconciliation and account version to one run.
2. Test whether those records can independently establish the valuation
   immediately before the first new-day event. Require complete,
   consistent coverage through the boundary. Reject missing or stale
   inputs, unknown status, ambiguous ordering, conflicting duplicates,
   gaps, clock reversals and late information. Never infer continuous
   coverage from an assumed lifetime or agreement between two samples.
3. Compare qualifying and refused synthetic examples to uninterrupted
   references. Compute illustrative returns in the isolated study
   only when all boundaries and marks are independently verified.
   Repeat across a restart, multiple midnights, open lots,
   partial fills, higher costs and stops. Keep prior peaks, suspensions
   and terminal stops. Show the result for review only.

The subsequent integration approval covers only the synthetic risk
journal and performance check. It leaves point observations, thresholds,
provider policy and qualification counters unchanged. Full order
settlement after the opening remains outside the study.
Collection, autonomous learning, a paper service,
broker access, live trading and real funds remain prohibited.
The [forward trial](M13_MONITORING.md) requires separate authority
and all unchanged qualification gates.
