# M13 - Synthetic midnight evidence prototype

Chris approved the [PR #110 study](M13_BOUNDARY.md#decision-reserved-for-chris)
for isolated testing. The study can reconcile two successive Brisbane
midnights in an invented market whose entire event history is specified.
**The existing simulator still withholds cross-day returns.** The
[historical M4 failure](M4_ACCEPTANCE.md#historical-result-and-decision)
stands. M13 is open. No forward trial or qualification clock has started.

## Reproduce the study

In the prepared backend directory, use the locked Python 3.12 environment.
The [Windows walkthrough](../USER_GUIDE.md#compare-the-two-midnight-results)
has the corresponding PowerShell command.

```text
python -B -m scripts.midnight_demo
python -B -m pytest -q tests/test_midnight_opening.py tests/test_midnight_study.py tests/test_midnight_faults.py tests/test_midnight_restart.py tests/test_m13_midnight.py
```

The [demonstration](../../backend/scripts/midnight_demo.py) takes no
arguments. It reads no user recordings, runs no collectors and has no
route to an operational account. It creates disposable SQLite files,
uses a synthetic clock and prints a JSON report. Do not combine its
values with the separate M7 tracker or the qualification exercise.

## Results

Each example starts at AUD 50. A full purchase fills 0.060 units.
The partial alternative requests 0.061, fills 0.060 and cancels 0.001.
They finish with the same quantity and cash under the same costs.
Their orders, journals and evidence identities remain distinct.

| Open lot | Costs | First close AUD | Second close AUD | Two-day change AUD | Return |
|---|---|---:|---:|---:|---:|
| BTC | Baseline | 50.04687459 | 49.80807890 | -0.19192110 | -0.3838422% |
| BTC | Higher | 50.02879165 | 49.79023494 | -0.20976506 | -0.41953012% |
| ETH | Baseline | 49.86735417 | 50.07556313 | +0.07556313 | +0.15112626% |
| ETH | Higher | 49.84945089 | 50.05745149 | +0.05745149 | +0.11490298% |

**Realised profit is zero throughout.** No sale occurs. The closing
values include the estimated proceeds of selling the remaining lot
after exchange and conversion costs. Baseline uses 10 basis points
for each fee and 250 ms latency. Higher costs use 15 basis points
and 750 ms. These prices and decisions were designed to test accounting.
The eight results share inputs. They cannot establish an investment
advantage or predict earnings.

In each case the short M4 control has the same filled position, cash,
fees, cost basis and last pre-midnight value. The control starts four
seconds before the first boundary and ends at it. Its recording proves
only individual points. All eight controls retain
`unverified_midnight` and a null return. It is a check of the handover
state, not a two-day performance benchmark. The original 16
[recovery cases](M13_BOUNDARY.md) also remain intact.

## Evidence contract

1. [Reconstruct the opening](../../backend/app/midnight/opening.py).
   Generate seven synthetic M4 observations through 3 seconds after
   Brisbane midnight. Verify each of the eight pinned reports using
   its original journal, the fixed request and the posted fill. Carry
   the lot, cash, fees, peak and limits forward without a new deposit.
   No further requests or fills are permitted in this fixture.
2. [Generate the separate transcript](../../backend/app/midnight/tape.py).
   Format `autotrader.synthetic.transitions.v1` binds the account
   version, plan, original journal, portfolio, costs and timing.
   Every virtual 500 ms slot emits six ordered records covering BTC
   depth, ETH depth, AUD conversion, both provider decisions and the
   order state. The first slot coincides with observation seven. The
   last is 500 ms before the second close. Together with the opening,
   the two days cover 345,600 distinct slot times.
3. The source emits eight compressed blocks of identical economic
   inputs. A block defines each emission by first sequence, count,
   time step and payload. Every slot advances both sequence and time.
   All price or state changes start a new block. The simulator defines
   the complete event universe. This compression cannot establish
   the absence of a missing event in an external recording.
4. At each midnight a separate source record closes every channel
   through its final sequence. Phase zero precedes any new-day price
   at the same timestamp. [The reader](../../backend/app/midnight/study.py)
   checks identity, canonical bytes, lineage, source order, complete
   sequence ranges, clock, terms, freshness and order status. It checks
   the expected schedule independently of the submitted chain. Immediate
   identical redelivery is idempotent. Conflicts and gaps fail closed.
5. Recompute conservative equity with existing M4 pricing and verify
   it with separate one-level fee arithmetic. Check both endpoints
   of every constant block. Recheck freshness at the boundary. Value
   the previous state before processing any later price. A changed
   first new-day price can affect the next peak but cannot revise the
   prior close. Use that close for the next opening. Preserve the peak.
6. Divide each day's change by its own opening. Divide the total change
   by AUD 50. Release illustrative performance only after both boundaries
   and every mark pass. The `closes` field may retain an earlier verified
   valuation for diagnosis after a later refusal. In that case `days`
   is empty, and `net_aud` and `return_pct` are null.

The source model and verifier share a reviewed fixture definition.
Independent tests check exact balances, slot counts, journal identity
and changed or missing records. An internally matching transcript
cannot prove an outside provider's completeness, authenticity or uptime.
The 500 ms schedule is an example, not a new operational threshold.

## Refusal and restart evidence

| Condition | Required result |
|---|---|
| Missing channel or closing record, stale input, unknown order, conflicting duplicate, late receipt, clock reversal or altered run | Withhold performance, even if later prices agree or the altered records have internally consistent links. |
| Temporary loss triggers daily suspension | Retain the suspension and stop evaluating the example. Never grant a fresh budget. |
| Sharp reversal from the pre-midnight peak | Preserve the peak and apply the 10% drawdown stop. |
| Emergency stop on the first new-day event | Retain the preceding close and stop. No return is released. Later damage cannot conceal the stop. |
| Interrupted write or missing acknowledgement | Reopen and compare the expected prefix before resuming. Re-evaluate the recovered bytes and compare with the uninterrupted reference. |

The [SQLite exercise](../../backend/app/midnight/restart.py) has a
known reference transcript and expected commit position outside the
test database. It checks the whole input identity to reject restoration
of the wrong run. That identity is used for storage comparison only.
It supplies no future market input to the valuation. Recovery from a
corrupted prefix is refused. A matching database can still contain
inadequate evidence. These are simulated write interruptions, without
a claim of production durability or physical power-loss testing.

## Limits and next decision

The original M4 provider reconciler, M6 performance reader, settings,
qualification logic and dashboard are unchanged. The prototype is
isolated from them. All accounts retain the AUD 50 starting value,
0.5% per-trade loss limit, 2% daily suspension, 10% peak drawdown stop
and 50% exposure ceiling. No threshold can be changed from the study.

Integration requires separate review and explicit owner approval.
First establish how actual sources could account for every change,
reconcile unknown orders, preserve an independently trusted checkpoint
and reject late revisions. Do not treat the invented closing record
as evidence that a provider supplies such a guarantee. No collection,
autonomous learning, operational paper trading, broker access, live
execution or real funds. All three actual counters remain zero.
The [30 days, 60 further days and 500 legitimate trades](../requirements/M0.md#simulation-accounts-and-qualification)
and every other gate remain mandatory for any future authorised trial.
