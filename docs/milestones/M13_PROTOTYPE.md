# M13 - Synthetic midnight evidence prototype

Chris approved the [PR #110 study](M13_BOUNDARY.md#decision-reserved-for-chris)
for isolated tests. The prototype verifies an account value at two
successive Brisbane midnights. It can do this because the synthetic
market specifies every event in advance.

**The point-only simulator still withholds cross-day returns.** The
[historical M4 validation](M4_ACCEPTANCE.md#historical-result-and-decision)
failed. That result still applies. M13 remains open. The forward trial
has not started. The learning and paper qualification periods have
not started.

## Reproduce the study

**Use synthetic data only.** Do not use the results for qualification.
Keep these values separate from the M7 tracker and the qualification
exercise.

The [demonstration](../../backend/scripts/midnight_demo.py) uses a
synthetic clock and temporary SQLite files. It cannot read user
recordings, start collectors or access an operational account.

1. Open the prepared `backend` directory.
2. Use the Python 3.12 environment with the locked dependencies.
3. Run the demonstration. Do not add command arguments.

   ```text
   python -B -m scripts.midnight_demo
   ```

4. In the JSON report, make sure that `scope` is
   `synthetic_midnight_study`.
5. Make sure that `qualification_credit` is `false`.
6. Run the tests.

   ```text
   python -B -m pytest -q tests/test_midnight_opening.py tests/test_midnight_study.py tests/test_midnight_faults.py tests/test_midnight_restart.py tests/test_m13_midnight.py
   ```

If either check fails, stop the procedure. Keep the report for review.
If a test fails, keep the failure report. Do not change the evidence.

In PowerShell, use `.\.venv\Scripts\python.exe` in place of `python`.
See the [Windows walkthrough](../USER_GUIDE.md#compare-the-two-midnight-results).

## Results

Each account starts with AUD 50. The study tests two purchase orders
in separate accounts for each asset and cost profile. The first order requests 0.060 units.
The simulator fills the full quantity. The second order requests
0.061 units. The simulator fills 0.060 units and cancels 0.001 units.

Both orders leave the same cash and quantity for a given asset and
cost profile. Each order has its own journal and evidence identity.
Each row below therefore covers two examples.

| Open lot | Costs | First close AUD | Second close AUD | Two-day change AUD | Return |
|---|---|---:|---:|---:|---:|
| BTC | Baseline | 50.04687459 | 49.80807890 | -0.19192110 | -0.3838422% |
| BTC | Higher | 50.02879165 | 49.79023494 | -0.20976506 | -0.41953012% |
| ETH | Baseline | 49.86735417 | 50.07556313 | +0.07556313 | +0.15112626% |
| ETH | Higher | 49.84945089 | 50.05745149 | +0.05745149 | +0.11490298% |

**Realised profit is zero in all eight examples.** No sale occurs.
The closing value includes the cash balance and estimated proceeds
from selling the open position. The estimate deducts exchange and
conversion fees.

| Cost profile | Exchange fee | Conversion fee | Latency |
|---|---:|---:|---:|
| Baseline | 10 basis points | 10 basis points | 250 ms |
| Higher | 15 basis points | 15 basis points | 750 ms |

The study uses fixed prices and decisions to test accounting. The eight
examples share inputs. They cannot establish an investment advantage
or predict earnings.

Each example has a short M4 control run. It starts four seconds before
the first midnight and ends at midnight. The position, cash, fees, cost
basis and last value before midnight match the prototype. The control
checks the account at the change of day. It cannot measure two days of
performance.

The M4 recording verifies only individual observations. All eight
controls report `unverified_midnight` and a null return. The original
16 [recovery cases](M13_BOUNDARY.md) remain unchanged.

## Evidence contract

**Opening account.** The [opening calculation](../../backend/app/midnight/opening.py)
uses seven synthetic M4 observations. The first occurs at Brisbane
midnight. The last occurs three seconds later. The study checks each
of the eight reports against its stored digest. It also checks the
original journal, the fixed purchase request and the recorded fill.
The account retains its position, cash, fees, peak value and limits.
The study permits no new deposit, order or fill after this point.

**Source records.** The [event transcript](../../backend/app/midnight/tape.py)
uses format `autotrader.synthetic.transitions.v1`. The header identifies
the account version, plan, original journal, portfolio, costs and timing.
Each 500 ms interval has six records in a fixed order.

1. BTC market depth
2. ETH market depth
3. AUD conversion
4. BTC provider decision
5. ETH provider decision
6. Order status

The first interval starts at observation seven. The last starts 500 ms
before the second close. The opening observations and transcript cover
345,600 distinct times in two days.

**Compression.** The source groups consecutive records with identical
economic inputs into eight blocks. Each block specifies the first
sequence number, count, time step and data for each channel. Time and
sequence advance at every interval. Each change in price or state starts
a new block. The simulator defines every event. This compression cannot
prove that an external recording contains every event.

**Order at midnight.** A separate `closed_before` record identifies the
last sequence number for each channel. Its phase is zero. The reader
processes it before any price for the new day, even if the timestamps
are identical.

The [reader](../../backend/app/midnight/study.py) checks the account
identity, exact byte format and links between records. It verifies
source order, sequence coverage, timestamps, order terms, data
freshness and order status. The expected schedule comes from the study
plan. The reader checks it separately from the links in the transcript.
An immediate repeat of an identical record has no effect. A conflict
or gap prevents the release of returns.

**Valuation.** The prototype calculates conservative equity with M4
pricing. A separate calculation checks the fees and proceeds at one
price level. The prototype checks the first and last values in each
block and checks data freshness again at midnight.

The previous day closes before the reader applies the first price of
the new day. That price can change the next peak. It cannot change
the previous close. The previous close becomes the next opening value.
The account retains its peak value across midnight.

**Returns.** The study divides each day's change by that day's opening
value. It divides the total change by AUD 50. It reports percentages
only if both midnight checks and all valuations pass.

If a later check fails, `closes` can retain an earlier verified value
for diagnosis. The `days` list is empty. The `net_aud` and `return_pct`
fields are null.

The source and verifier share the same reviewed test definition.
Independent tests check exact balances, interval counts, journal
identity and the response to changed or missing records. A consistent
transcript cannot prove the completeness, authenticity or uptime of an
external provider. The 500 ms interval applies only to this example.
It does not change any operational threshold.

## Refusal and restart evidence

| Condition | Required result |
|---|---|
| A channel or closing record is missing. Data is stale or late. Order status is unknown. A duplicate conflicts with the original. The clock moves backwards or the run changes. | Withhold performance. Matching later prices or consistent links cannot correct the failure. |
| A temporary loss triggers the daily suspension. | Keep the suspension in effect. Stop the evaluation. Do not grant a new budget. |
| The account value falls sharply from its pre-midnight peak. | Retain the peak. Apply the 10% drawdown stop. |
| An emergency stop occurs at the first event of the new day. | Retain the previous close and the stop. Withhold the return. Later record damage must not hide the stop. |
| A write stops before commit or the acknowledgement is lost after commit. | Reopen the database. Verify all expected records before you resume. Check that the recovered evidence gives the same result as the uninterrupted run. |

The [SQLite exercise](../../backend/app/midnight/restart.py) keeps
the reference transcript and expected commit position outside the test
database. It checks the identity of the complete input to detect a
different run. This check applies only to storage. It supplies no future
prices to the valuation.

Recovery stops if the stored records differ from the expected records.
An exact match can still contain insufficient evidence for a return.
The exercise simulates interrupted writes. It does not test physical
power loss or establish production durability.

## Limits and next decision

The original prototype remains a separate comparison. Chris approved
[synthetic integration with M4 and M6](M13_INTEGRATION.md) after the
study. The integrated exercise checks the journal against the original
example. It leaves provider policy, settings, qualification logic and
the dashboard unchanged. The study cannot change a safety threshold.

| Control | Value for each independent simulated account |
|---|---:|
| Starting capital | AUD 50 |
| Estimated loss limit per trade | 0.5% |
| Daily suspension | 2% |
| Stop for drawdown from the peak | 10% |
| Exposure ceiling | 50% |

**Do not use synthetic evidence for an operational account.**
The synthetic closing record gives no guarantee about an external
provider.

Before any operational integration, specify how to do these tasks.

1. Account for every change at the actual sources.
2. Reconcile orders with unknown status.
3. Keep an independent, trusted checkpoint.
4. Reject late revisions.

Do not collect market data. Do not enable autonomous learning.
Do not start operational paper trading. Do not connect to a broker.
Do not enable live execution. Do not use real funds.

The study gives no credit. All three actual counters remain zero.
A future authorised trial still requires
[30 learning days, 60 further paper days and 500 legitimate simulated trades](../requirements/M0.md#simulation-accounts-and-qualification).
All other qualification requirements remain in effect.
