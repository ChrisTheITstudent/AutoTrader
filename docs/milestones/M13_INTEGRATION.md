# M13 - Verify two Brisbane midnights with M4 and M6

Chris approved this integration for **synthetic data only**. The M4
risk engine continues one account. M6 measures its performance from
the verified risk journal. Each independent account starts with AUD 50.
All safety limits remain in force. The [original controls](M13_BOUNDARY.md)
still withhold returns. The [historical comparison](M4_ACCEPTANCE.md#historical-result-and-decision)
remains failed.

## Run the exercise

Use the prepared Python 3.12 environment with the locked dependencies.
The [demonstration](../../backend/scripts/midnight_integration.py)
uses disposable SQLite databases in memory. It takes no arguments.
See the [Windows walkthrough](../USER_GUIDE.md#check-the-integrated-midnight-results).

1. Open the `backend` directory.
2. Run the demonstration.

   ```text
   python -B -m scripts.midnight_integration
   ```

3. Check that `scope` is `synthetic_midnight_integration`.
4. Check that `qualification_credit` is `false`.
5. Compare the report with the results below.
6. If a check fails, stop the exercise.
7. Keep the original report for review.

The eight entries in `cases` cover BTC and ETH, two cost profiles and
full or partial purchases. Each account holds 0.060 units. A partial
purchase cancels the remaining 0.001 units. No sale occurs. Realised
profit is AUD 0.00000000. The [reference table](M13_PROTOTYPE.md#results)
gives both closes and the estimated change after costs for each case.

For the first BTC case, equity closes at AUD 50.04687459 and then
AUD 49.80807890. The two-day change is AUD -0.19192110. This estimate
cannot establish profitability.

## What the journal proves

The [M4 replay](../../backend/app/risk/midnight.py) reconstructs the
opening journal and checks the account, order identity and limits.
The same risk engine then processes the [synthetic event sequence](M13_PROTOTYPE.md#evidence-contract).
It checks the first and last distinct times of each block of identical
inputs. The first block overlaps record 7. M4 checks that value once
more without posting a duplicate.

| Record in a complete case | Meaning |
|---|---|
| 1 to 7 | The opening purchase settles. No order remains pending. |
| 14 | At the first midnight, phase 0 uses the prior account and fresh pre-midnight prices. This close sets the next opening. |
| 15 | At the same time, phase 1 applies the first new-day price. It can change the peak and trigger a stop. |
| 21 | At the second midnight, phase 0 ends the comparison before any further price change. |

The [M6 reader](../../backend/app/backtest/midnight.py) verifies the
journal and receipt. It checks sequence, phase, unchanged holdings,
both closes, daily openings and the peak. It divides each day's change
by its opening value. It checks that both changes sum to the total
change from AUD 50.

M6 compares the result with the [original study](../../backend/app/midnight/study.py).
The study calculates its own daily results and checks sale proceeds
with separate fee arithmetic. Both paths share the event parser,
synthetic schedule and M4 pricing functions. Agreement cannot detect
all shared errors or prove that an external provider recorded every
change. A manual stop overrides the comparison because the study has
no operator input.

## Refusals and recovery

**Warning.** A completed journal can contain a refusal. Check
`performance.complete` before using a result.

All six entries in `refusals` withhold returns. A suspension, drawdown
stop, emergency stop, unknown order, late close or missing final close
leaves `days` empty and `net_aud` and `return_pct` null. An earlier
verified close can remain visible. A missing final close can produce
21 records because the last record documents the refusal.

The [journal](../../backend/app/risk/journal.py) uses two distinct checks.

| Operation | Required evidence |
|---|---|
| Resume an interrupted test | Supply the externally retained committed count as `expected_sequence`. M4 checks the original inputs, including the unread suffix, and replays every committed record before it appends. |
| Measure performance | Supply the separately retained M4 receipt as `expected_receipt`. It binds the input manifest and replay result. A count alone cannot distinguish a final close from a manual stop at the same sequence. |

The demonstration keeps the receipt in memory outside the database.
It provides no durable external trust service.

1. If the committed count is uncertain, stop recovery.
2. Preserve the original evidence and the separate checkpoint.
3. If a receipt or journal check fails, stop the comparison.
4. Do not derive a replacement checkpoint from the suspect database.
5. Do not resume a sealed journal.
6. Do not replace an unavailable return with zero.

## Display the verified results

[Profit lab > Midnight](../USER_GUIDE.md#inspect-the-midnight-chart)
uses a saved copy of the same 14 examples. The [builder](../../backend/scripts/midnight_dashboard.py)
runs the risk and performance checks and replays the journal again.
It selects the exact account values for each record. The
[reproduction test](../../backend/tests/test_midnight_dashboard.py)
compares the complete output with the bundled file and its digest.

The [reader](../../frontend/src/midnight.ts) checks the digest before
parsing the file. The [chart](../../frontend/src/MidnightChart.tsx)
uses record order. A missing value breaks the line. The time on a
refusal is the expected time of the record. It cannot prove when a
missing event occurred. The [result panel](../../frontend/src/MidnightPanel.tsx)
shows a verified two-day result or the reason for withholding it.

## Verification and next decision

The focused Linux Python 3.12 run passed 163 tests, including
[restart](../../backend/tests/test_midnight_journal.py),
[performance](../../backend/tests/test_midnight_performance.py) and
[refusal checks](../../backend/tests/test_midnight_integration.py).
Windows operation and physical power loss remain unverified.

To repeat this check, run the following command from `backend` in
the prepared Linux environment.

```bash
python -B -m pytest -o addopts='' -q tests/test_midnight*.py tests/test_m13_midnight.py tests/test_backtest_returns.py
```

The fixed-position format permits no further orders or fills after
the opening. Chris approved a [separate order exercise](M13_ORDERS.md). Carry
order identity, remaining quantity and reservations across midnight.
Test confirmed fills, cancellations, partial fills and unknown outcomes.
An unknown outcome must block new exposure until reconciliation.

M13 remains open. No exercise earns learning days, paper days or trades.
No change to provider policy, collection, autonomous learning,
operational paper trading, live trading or real-money execution is
authorised.

## Proposed order tests for owner review

Chris subsequently approved the [synthetic tests](M13_ORDERS.md).
The original fixed-position replay can verify a settled
purchase and reject a pending or unknown order. It cannot determine
how a later fill changes cash, fees and exposure across midnight.
The [owner protocol](../../CONTRIBUTING.md) reserves changes to the
risk architecture for Chris.

The approved extension uses a separate version of the synthetic event
format and risk replay. Keep the fixed-position version and its
refusal tests as controls. The extension covers the following
scenarios.

| Case | Required result |
|---|---|
| A purchase remains pending at midnight | Preserve the original order, reservation and available cash. Recheck all controls before any simulated fill. |
| A sale settles after midnight | Carry the holding through the close. Apply the confirmed sale, fees and realised result to the new day exactly once. |
| A partial fill precedes cancellation | Reconcile the filled and cancelled quantities with the original request. Keep unresolved quantities separate. |
| A reply is missing, late or contradictory | Block new exposure. Withhold dependent returns. Never infer a cancellation from silence. |
| The process stops during settlement | Reopen from independently retained evidence. Check the journal, balances, fees, remaining exposure and stop state against uninterrupted replay. |
| A safety control activates | Retain its effect across a restart. A new day cannot clear a terminal stop. |

Use invented events only. No new provider permissions, connectivity,
account service, learning or real funds. Keep AUD 50 per independent
account and all existing controls. These tests would earn no credit.
