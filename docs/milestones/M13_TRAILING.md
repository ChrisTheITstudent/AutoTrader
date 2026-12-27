# M13 - Would a tighter trailing exit retain more profit?

**Keep the current rule as the comparison.** None of the three tighter
settings changed a single request on the eight original evaluation
paths. On 20 additional pullback paths the tighter rules reduced the
average gain. They improved the worst result in that deliberately
constructed set. These examples cannot establish a best setting.
No rule was activated or changed.

The [M12.1 rule](M12_1.md#exit-rules) starts after an estimated net gain
of AUD 0.05 on the whole position. It subtracts the larger of AUD 0.02
and 30% of the highest observed net gain. A peak gain of AUD 0.20
therefore sets a trigger at AUD 0.14. A 20% setting with the same
minimum would set it at AUD 0.16. Neither amount is a guaranteed fill.

## Where the gain went

In **Profit lab > Exit lab**, compare the existing **Trailing** and
**Hold** examples. These are independent AUD 50 simulations. The held
position uses an estimated exit value at the end of the path.

| Baseline example | Trailing result in AUD | Hold result in AUD | Explanation |
|---|---:|---:|---|
| Rise and fade | +0.12137135 | -0.05455865 | The estimated gain fell from 0.23446922 to 0.12226896 by the next review. The sale still protected some profit. |
| False reversal | +0.04507518 | +0.24165004 | The dip triggered a sale. The subsequent recovery benefited the held position. |
| Fast decline | -0.25562153 | -0.25651913 | The gain never reached the activation level. A smaller trailing distance cannot help here. |
| Missed limit | -0.10033636 | -0.10033636 | The price moved beyond the limit. The order did not fill. Both figures include the open position. |

The rule checks every two seconds. A price can cross several thresholds
between checks. The first eligible fill follows a later observation.
Changing the distance cannot recover a missed price or force a sale.

## Matched synthetic comparison

The [review script](../../backend/scripts/trailing_review.py)
changes only the distance below the peak. It keeps the original
activation level, entries, review times, sale limits, safety checks
and both fee and delay profiles. Each alternative uses a fresh M4
ledger. The script verifies the original control against the pinned
[M12.1 evidence](../../frontend/src/exits.json), including request,
fill, journal and net result. It selects the first qualifying review
before reading the associated sale result. It never trains a model.

On the original eight paths, seven sales filled under each profile.
The remaining position stayed open. The current rule and all tighter
rules averaged AUD 0.0274597375 at baseline and AUD 0.0077071125
under higher costs. A wider 50% distance with a four-cent minimum
reduced the baseline mean to AUD 0.01680071375. It left the higher-cost
mean unchanged.

The additional 20 paths form ten pairs. Each pair shares the same
rise, dip and first three sale opportunities. One later recovers and
one falls further. The table gives mean changes after costs per
independent account, rounded to five decimals. All 20 sales filled
for each setting and cost profile.

| Distance and minimum | Baseline mean AUD | Higher-cost mean AUD | Better / worse / same at baseline | Worst baseline AUD |
|---|---:|---:|---:|---:|
| 30%, 2 cents (current) | 0.16894 | 0.15073 | 0 / 0 / 20 | 0.05405 |
| 20%, 2 cents | 0.16176 | 0.13638 | 4 / 2 / 14 | 0.06303 |
| 15%, 1 cent | 0.14561 | 0.12562 | 7 / 5 / 8 | 0.06303 |
| 10%, 1 cent | 0.14022 | 0.12024 | 7 / 6 / 7 | 0.06303 |
| 50%, 4 cents | 0.17253 | 0.15073 | 3 / 9 / 8 | 0.02712 |

For one matched dip, tightening to 20% saved AUD 0.03590408 when
the decline continued. The same decision gave up AUD 0.14361634
when the price recovered. Counting improvements alone hides their
size. The wider setting increased the baseline mean but lowered the
worst result. The matching paths deliberately favour different exits.
Their frequencies do not estimate market probabilities.

## Reproduce the comparison

1. Open the prepared Python 3.12 backend directory.
2. Run the offline review.

   ```text
   python -B -m scripts.trailing_review
   ```

3. Check that `source` is `synthetic`.
4. Check that `activated` is false.
5. Check that `credit` is zero.
6. If the original control differs, stop the comparison.
7. Keep the original evidence for review.

The script replays 28 paths at two cost settings. It checks holding
and seven possible sale times for each path and setting. The 448
replays share the same underlying paths. The [next study](M13_ADAPTIVE.md)
compares review frequency, volatility and temporary dips. It retains
the same activation level.
The [midnight sale](M13_ORDERS.md) has a fixed request time and
provides no evidence for changing the trailing rule.
