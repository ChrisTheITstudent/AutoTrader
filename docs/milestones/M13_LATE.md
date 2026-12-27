# M13 - A late answer to an unresolved purchase

[Inspect later evidence](../USER_GUIDE.md#inspect-a-late-reply) |
[Original order](M13_ORDERS.md) |
[Recovery tests](../../backend/tests/test_late_recovery.py)

Chris approved a separate synthetic reconciliation. It answers one
question. If the simulator later confirms the outcome, what cash,
quantity and charges would that explain? It cannot make the money
available, repair the earlier gap or restart the risk engine.

## Evidence and time

Each alternative starts from the same unresolved overnight buy of
0.060 units. The order is fill or kill. The venue must fill the whole
amount or cancel it. A missing reply establishes neither outcome.
The original account starts with AUD 50. Baseline and higher costs
apply separately to BTC and ETH. All amounts and events are invented.

| Brisbane time | What the simulator can establish |
|---|---|
| 23:59:59.500 | The original account reserves the maximum purchase cost. |
| 00:00:00.000 | Record 9 carries the reservation through the close. Record 10 reports an unknown order. The original journal ends here. |
| 00:00:00.000 or 00:00:00.500 | Possible effective time, known only from later evidence. The delay depends on the cost profile. |
| 00:00:02.000 | The six-second study window ends. It still has no result. |
| 00:00:02.500 | The separate simulator supplies the late fill or venue cancellation. |
| 00:00:03.000 | The account statement confirms the quantities and amounts. Only now can the reader compare the two sources. |

The [fixture](../../backend/app/midnight/late_orders.py) binds the
format, parent receipt, asset, costs, original request and times to
one exact message. The [M4 reader](../../backend/app/risk/late_orders.py)
reproduces the entire original input, including the unused suffix.
It verifies the parent journal, external receipt, order and invalidated
reservation. A stop, suspension, another plan or a changed byte prevents
a result. No external message, account or provider can supply the fixture.

For a fill, a disposable M4 replay uses the same buy, books and costs
with order status visible. It must reproduce the original reservation,
eligible fill time, consumed level and fees. A venue cancellation refers
to the same order and carries no execution or charge. It does not add
a local cancellation request. A partial fill cannot settle this order.

[M6](../../backend/app/backtest/late_orders.py) rechecks the original
withheld result and both receipts. It calculates the debit from the
execution quantity, price, exchange fee, AUD conversion and conversion
fee. It checks cash plus cost basis against starting capital. It never
treats a reservation as a fee or a purchase as realised profit.

| Independent outcome | Original reservation AUD | Cash AUD | Held | Fees AUD | Cost basis AUD |
|---|---:|---:|---:|---:|---:|
| Baseline fill | 9.01981261 | 40.98199100 | 0.060 | 0.01800900 | 9.01800900 |
| Baseline cancellation | 9.01981261 | 50.00 | 0 | 0 | 0 |
| Higher-cost fill | 9.02882566 | 40.97297975 | 0.060 | 0.02702025 | 9.02702025 |
| Higher-cost cancellation | 9.02882566 | 50.00 | 0 | 0 | 0 |

The four rows apply independently to each asset. The original
reservation remains in the original journal. Each alternative has
zero realised profit, unavailable equity and return, blocked exposure
and zero qualification credit. The dashboard checks the original receipt,
reservation, times and asset before showing a pair. Never add the rows.

## Verification and recovery

1. Open the prepared Python 3.12 backend directory.
2. Run the focused tests.

   ```text
   python -B -m pytest tests/test_late_orders.py tests/test_late_recovery.py
   ```

3. Run the [offline comparison](../../backend/scripts/late_orders.py).

   ```text
   python -B -m scripts.late_orders
   ```

4. Check all eight cases against the table.
5. Check that each case shows `blocked` as true.
6. Check that `credit` is zero.

The original and linked SQLite databases are separate. Each linked
journal has one initial checkpoint and one posting. A retry requires
the original inputs, receipt and expected sequence. Sequence zero
can finish the pending write. Sequence one verifies the same posting
without repeating it. An opposite canonical submission seals that
linked journal and retains the conflicting message separately from
any operator stop. Verification alone never changes either journal.
Malformed replies fail before posting. A seal in either journal
prevents a verified result. The reader checks the original again
after posting, then checks the linked checkpoint and entries again.

**Warning.** A missing receipt or a conflict can hide an order.

1. If any check fails, stop the comparison.
2. Keep both journals, the original inputs and the separate receipts.
3. Do not replace a receipt with one from a restored database.
4. Do not release the reservation.
5. Do not resume a sealed journal.

The examples hold the receipts in memory. They demonstrate consistency
within one pair of synthetic journals. They cannot authenticate a venue,
prevent replacement of both files, guarantee a single transaction across
databases or detect all later changes to a copied result. The two
demonstration branches have separate databases. They cannot be used
as a shared settlement registry. Physical power loss remains unverified.
The [failed historical comparison](M4_ACCEPTANCE.md#historical-result-and-decision)
remains failed.

## Next decision

The linked result has no spending authority. A future synthetic test
could carry the verified amount into a new, separately identified
risk journal. It would need to reject replay across accounts, require
fresh valuations, preserve peaks, suspensions and stops and refuse any
unverified interval. Decide how to prevent two continuations of the
same order, including after a restart. The [owner protocol](../../CONTRIBUTING.md)
requires approval before changing how the risk engine can resume. No
operational paper or live use is authorised.
