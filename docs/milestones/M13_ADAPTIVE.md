# M13 - Does an earlier exit review help?

[Open the comparison](../USER_GUIDE.md#compare-exit-review-times) |
[Original study](M12_1.md) |
[Tighter distances](M13_TRAILING.md)

**Keep the existing rule as the control.** In the shifted examples,
checking more often sometimes caught a sale before the limit missed.
It also sold too early on a temporary dip. No setting won consistently.
All results use invented prices and AUD 50 per independent account.
No rule is active. There is no training or qualification credit.

## Timing and execution

The [study](../../backend/scripts/adaptive_exits.py) compares five
rules at intervals of 2,000, 1,000 and 500 milliseconds. The 500 ms
clock is an offline decision schedule. It does not change a feed,
publisher, dashboard refresh rate, risk check or order delay.

The original eight paths start with the same 0.060-unit buy. Keep
the opening unchanged and shift later moves by 0, 500, 1,000 or
1,500 ms. Retain the same end time, so a shifted path can lose its
last moves. These 32 cases reuse eight price patterns. The separate
20 paired paths share their opening rise and dip. One path in each
pair recovers and the other continues down.

1. Build the M6 inputs and replay the holding in M4. Check each
   previously saved two-second control against the original M12.1
   evidence, including entry, request, fill, fees, result and journal.
2. At each eligible review from 3.5 through 15.5 seconds, use only
   observations available before the request. The latest mark is
   500 ms old. Calculate the peak from every observed net mark since
   entry, even when reviews are two seconds apart.
3. Choose the first qualifying request. If none qualifies earlier,
   request the sale at the last review. Fix all request times before
   reading any sale outcome.
4. Reuse a verified replay only for identical requests on the same
   path and costs. Each distinct sale has its own M4 ledger. Check
   that all events before the request match the holding replay.
5. Verify the reservation and the first eligible reply. A fill or
   kill order must fill completely or cancel. A cancellation for
   insufficient liquidity or price leaves the position open here.
   A rejected request or a missing reply invalidates the comparison.

The [decision code](../../backend/app/exits/adaptive.py) uses estimated
net profit in AUD for the whole position. Every early request needs
a previous or current peak gain of at least five cents. The last
scheduled request applies even if that condition was never met.

| Rule | Early request |
|---|---|
| Trailing | The fall from the peak reaches the larger of two cents and 30% of the peak. |
| Volatility | Calculate the mean absolute change in the four preceding 500 ms intervals. Exclude the latest move. Add twice this mean to 20% of the peak. Cap that result at 50% of the peak, then apply the two-cent minimum. Use the original distance until six readings exist. |
| Confirmation | The original floor is reached or crossed at two consecutive scheduled reviews. |
| Reversal | Two consecutive declines across three reviews total at least two cents. The original M12.1 example used a single fall after a gain. |
| Combined | Confirm two breaches of the adjusted floor or detect the two declines. |

The exchange and conversion fees each cost 0.10% per leg at baseline
and 0.15% under stress. Minimum delays are 250 and 750 ms. On these
ticks the earliest replies are 500 and 1,000 ms after a request.
Net results include all costs and an estimated exit for any position
still open at 16.5 seconds. A marked value is not a completed sale.

## The same trailing rule at three speeds

Each column uses all 32 timing cases. Means are AUD per account.
The original eight paths alone had identical requests at all three
speeds. Seven of those eight sales filled under each cost profile.

| Review interval | Baseline mean | Sold | Stress mean | Sold |
|---|---:|---:|---:|---:|
| 2,000 ms | +0.00602949 | 22 | -0.02067917 | 19 |
| 1,000 ms | +0.02574868 | 26 | -0.01087147 | 21 |
| 500 ms | +0.02591698 | 26 | +0.00874393 | 25 |

At 500 ms, seven results improved at baseline and two worsened.
Under stress, six improved and three worsened. At both costs 23
were unchanged. The median change was zero. The worst result
remained a loss of AUD 0.25562153 at baseline and AUD 0.27520294
under stress. The 0.5% initial risk target cannot guarantee the
final loss.

Under stress, **Rise and fade** and **Early spike** account for all
six improvements. Remove these two families after the fact and the
mean change over the other 24 cases is **-0.01139561**. This is a
sensitivity check. It shows why the positive mean cannot establish a
reliable advantage. For **False reversal** with a 500 ms shift, the
faster review realised AUD 0.02519284. Waiting for the two-second
review realised AUD 0.11575992 after the recovery.

## Comparing rules at 500 ms

On the 20 paired paths every rule below uses the same entry and
review times. Each value is the mean or the worst net change in AUD.
The numbers in the last column are filled sales at the two costs.

| Rule | Baseline mean | Stress mean | Worst under stress | Sold at baseline / stress |
|---|---:|---:|---:|---:|
| Trailing | +0.16894 | +0.15073 | +0.03416 | 20 / 20 |
| Volatility | +0.17065 | +0.15261 | -0.09138 | 19 / 19 |
| Confirmation | +0.16836 | +0.09899 | -0.10035 | 20 / 10 |
| Reversal | +0.14561 | +0.12562 | +0.04313 | 20 / 20 |
| Combined | +0.14561 | +0.12562 | +0.04313 | 20 / 20 |

Volatility improved the mean by less than a fifth of one cent but
introduced an open loss. Reversal protected more on the continued
declines and sold earlier on recoveries. Under stress it raised the
mean on the ten declines from AUD 0.08617 to AUD 0.10769 and cut the
mean on the ten recoveries from AUD 0.21529 to AUD 0.14356.

## How long does the dip last?

The [separate duration study](../../backend/scripts/pullback_duration.py)
tests six more pairs. At seven seconds the ask falls from 103 USDT
by 0.90 or 1.50 USDT. It stays there for 500, 1,000 or 1,500 ms.
Then it recovers or falls by the same amount again. Both paths
share all earlier evidence. The first decision at the split cannot
know which way the price moves. A later fill can differ.

These 12 paths are separate from the dashboard groups. Each row
compares four baseline paths at a 500 ms review interval.

| Time at the dip | Trailing mean AUD | Confirmation mean AUD | Confirmed sales, trailing / confirmation |
|---|---:|---:|---:|
| 500 ms | +0.04597 | +0.18959 | 2 / 4 |
| 1,000 ms | +0.04597 | +0.04597 | 2 / 2 |
| 1,500 ms | +0.11778 | +0.04597 | 4 / 2 |

Confirmation improved all four shortest cases at both costs. Across
all six baseline rebounds it increased the mean from AUD 0.18959
to AUD 0.27337. Across the six continuing declines it deepened the
mean loss from AUD 0.04977 to AUD 0.08568. The one-second reversal
test filled all 12 sales at both costs, including three losses each.
Its stress mean was AUD 0.16448 here and **-0.01087** on the 32
timing cases. None of these constructed frequencies represents a
market probability. There is no independent profitability estimate.

## Moving the dip relative to the clock

The [alignment check](../../backend/scripts/pullback_timing.py) moves
the start of the dip to 5.5, 6, 6.5 or 7 seconds. Preserve the same
opening, dip size, duration, later price steps and final time.
The four sets contain 48 cases per cost profile. The 12 cases above
are included once at seven seconds. The time at the previous peak
also changes. The four alignments have equal weight by design.

| Rule and interval | Baseline mean AUD | Sales out of 48 | Stress mean AUD | Sales out of 48 |
|---|---:|---:|---:|---:|
| Trailing, 2 s | +0.12376 | 38 | +0.09872 | 36 |
| Trailing, 1 s | +0.08188 | 32 | +0.05090 | 28 |
| Trailing, 500 ms | +0.06991 | 32 | +0.02699 | 24 |
| Volatility, 500 ms | +0.12975 | 40 | +0.09573 | 35 |
| Confirmation, 500 ms | +0.09384 | 32 | +0.07481 | 32 |
| Reversal, 1 s | +0.17014 | 42 | +0.15103 | 42 |
| Reversal, 500 ms | +0.14172 | 32 | +0.12263 | 32 |
| Combined, 500 ms | +0.13873 | 39 | +0.11367 | 37 |

Here a faster trailing review reduced the mean. Under stress the
two-second review filled 12 of 12 sales when the dip began at 5.5
seconds and six of 12 when it began at seven seconds. The 500 ms
review filled six at each start. It could submit an order before a
second drop put the price outside the sale limit. This exercise
allows one sale attempt. No rule can predict a rebound from the
identical beginning of a matched pair.

## Reproduce the results

1. Open the prepared Python 3.12 backend directory.
2. Run the fast tests.

   ```text
   python -B -m pytest tests/test_adaptive_exits.py tests/test_adaptive_projection.py tests/test_pullback_duration.py
   ```

3. Rebuild the full comparison and verify its dashboard file.

   ```text
   python -B -m scripts.verify_adaptive
   ```

4. Check for the message that confirms zero credit.
5. To inspect every request and fill, run the full report.

   ```text
   python -B -m scripts.adaptive_exits
   ```

6. Run the separate duration report.

   ```text
   python -B -m scripts.pullback_duration
   ```

7. Run the four alignments.

   ```text
   python -B -m scripts.pullback_timing
   ```

8. Check that all reports show `activated` as false and `credit` as zero.
9. If a verification fails, stop the comparison.
10. Keep the original evidence. Do not change a digest to force acceptance.

The [verifier](../../backend/scripts/verify_adaptive.py) checks the
full result and its exact 120 dashboard summaries. The main study
and four alignments give 1,560 and 1,440 rule results from 407 and
510 M4 replays, including holdings. The duration study repeats one
alignment. Shared paths, requests and summaries must not be counted
as independent trades. All M13 gates remain unchanged.
