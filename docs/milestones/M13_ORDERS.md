# M13 - Synthetic orders across Brisbane midnight

Chris approved this separate order exercise. It uses invented prices,
provider decisions and replies. The [two-day fixed-position study](M13_INTEGRATION.md)
and the [point-only refusals](M13_BOUNDARY.md) remain separate controls.
The [historical comparison](M4_ACCEPTANCE.md#historical-result-and-decision)
remains failed.

[Inspect an order in Profit lab](../USER_GUIDE.md#follow-an-order-across-midnight).
Each example starts with its own AUD 50. The 32 examples use eight
paths, two assets and two cost settings. There are 384 journal records.
Sixteen examples have results. The other 16 retain the last confirmed
amounts and withhold the return. Every account earns zero credit.

## What happens at midnight

The six seconds cover 4 seconds before midnight and 2 seconds after it.
The [simulator](../../backend/app/midnight/orders.py) uses a separate
format, `autotrader.synthetic.midnight-orders.v1`. It fixes the plan,
baseline or higher costs, order identity, archives and publications.
Each input includes the digest of the preceding input. The reader
compares the exact bytes with the declared synthetic sequence before
applying the event. A verified header cannot validate a changed reply.

| Record | Evidence and effect |
|---|---|
| 1 to 7 | Observe the invented order books, AUD conversion and provider decisions. In the sale and two price-stop cases, reserve and settle the opening purchase. |
| 8 | Reserve cash for a purchase or the existing asset for a sale. Retain the order ID, amount, reference price and initial risk assessment. |
| 9 | At midnight, the simulator confirms that all earlier events are present. Recheck freshness and closing equity. Carry the same order and reservation across the close. No settlement occurs. |
| 10 | At the same time, process the first update of the new day. Apply the independent safety checks before settlement. With the baseline delay, reconcile the eligible reply here. |
| 11 | With the higher delay, the first eligible execution is 500 ms after midnight. A hold or stop prevents this step. |
| 12 to 14 | Recheck the account through the final mark. Do not repeat a fill or charge another fee. |

The [M4 reader](../../backend/app/risk/midnight_orders.py) uses the
existing archive and publication checks. It compares the independent
risk and settlement result with the scheduled reply. The special
reservation hold applies only to this exercise. A suspension or stop
cannot provide proof of cancellation. An independently scheduled
emergency at midnight also applies if the closing record or the first
reply is missing or late.

The [M6 reader](../../backend/app/backtest/midnight_orders.py)
checks a separately retained M4 receipt. It verifies the order,
quantity, reservation, time, execution levels, fees, cash, cost basis,
peak and realised result. It attributes each confirmed fill to the
window in which it settled. The two changes must add to the total.
These are partial windows. A six-second comparison cannot establish
a daily return, an eligible trade or a profitable strategy.

## Expected results

The BTC and ETH paths use the same invented prices. Their receipts and
accounts remain separate. The baseline uses 0.10% per exchange and
conversion leg and a 250 ms delay. The higher setting uses 0.15% and
750 ms. The simulator checks each 500 ms observation.

| Example | Baseline change in AUD | Higher-cost change in AUD | Evidence |
|---|---:|---:|---|
| Purchase | -0.04288562 | -0.06087873 | 0.060 units remain open. Realised profit is zero. |
| Sale | -0.03390960 | -0.05191169 | The sale settles after midnight. All units are sold. |
| Partial fill | -0.04288562 | -0.06087873 | Of 0.061 requested, 0.060 fills and the remaining 0.001 is cancelled. |
| Cancellation | 0.00 | 0.00 | Cancellation is confirmed before a fill. The full reservation is released. |
| Unknown order | Withheld | Withheld | Keep the reservation. Hide current equity. No later tick can imply cancellation. |
| Emergency stop | Withheld | Withheld | Keep the reservation and seal the journal. |
| Drawdown stop | Withheld | Withheld | Keep the original peak, holding and unresolved sale. Seal the journal. |
| Daily suspension | Withheld | Withheld | Keep the holding and unresolved sale. Block new exposure. |

The baseline sale illustrates why a positive price change can still
produce a loss. The account had already incurred entry costs. The
value rose by AUD 0.00897602 in the second window. The complete
purchase and sale lost AUD 0.03390960. This exercise fixes the sale
time. See the [separate trailing exit comparison](M13_TRAILING.md).

## Verification and recovery

The [builder](../../backend/scripts/midnight_orders.py) uses disposable
in-memory databases. It accepts no arguments. The [dashboard reader](../../frontend/src/orders.ts)
checks the saved file before it exposes any values.

1. Open the prepared Python 3.12 backend directory.
2. Run the verification tests.

   ```text
   python -B -m pytest tests/test_midnight_orders.py tests/test_midnight_orders_performance.py tests/test_midnight_orders_recovery.py
   ```

3. To inspect the complete report, run the builder.

   ```text
   python -B -m scripts.midnight_orders
   ```

4. Check that `source` is `synthetic`.
5. Check that `credit` is zero.
6. Compare the report with the table above.

**Warning.** An uncertain order can still affect the account.

1. If a check fails, stop the comparison.
2. Keep the original journal, separate checkpoint and original receipt.
3. Do not replace a missing value with zero.
4. Do not release a reservation without a verified outcome.
5. Do not restart a sealed journal.

The [restart tests](../../backend/tests/test_midnight_orders_recovery.py)
use an independently known sequence and the original inputs. They
interrupt writes on both sides of a commit. A resumed journal must
match uninterrupted replay. The [performance checks](../../backend/tests/test_midnight_orders_performance.py)
also reject an exchanged receipt, even at the same sequence number.
The demonstration holds the receipt separately in memory. It cannot
authenticate a real source or establish physical power-loss recovery.

## Next decision

The current version ends at an unresolved outcome. It accepts no
late correction to that journal. A separate reconciliation record
could link a later, independently verified fill or cancellation to the
original order. It would preserve the refusal, prevent a second posting
and keep terminal stops sealed. Conflicting evidence would remain blocked.

This would change how the risk engine treats a previously unknown
order. The [owner protocol](../../CONTRIBUTING.md) requires a separate
decision before implementation. No change to any risk threshold,
provider, collection permission, learning, operational paper trading,
broker access, live trading or use of real money is authorised.
