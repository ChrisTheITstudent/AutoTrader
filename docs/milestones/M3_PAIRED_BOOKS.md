# M3 paired USDT/AUD book diagnostics

The one-hour Linux run encountered two native trades over 100 bp apart.
This follow-up tests whether BTC Markets and OKX also display materially
different prices for AUD 25. A later snapshot cannot reconstruct the book
at the time of that conflict. No changes to the five-provider selector,
execution switches, learning, capital or risk limits.

## Reproduce from backend

Use a fresh file below the ignored logs directory. Keep journals local.

```powershell
python -m scripts.paired_books logs/paired-timed.jsonl --timestamped --samples 15
python -m scripts.review_paired_books logs/paired-timed.jsonl
```

The observer issues concurrent public requests at 30-second intervals
(1 to 120 samples), backs off on errors, and flushes each row to a new
file. It never opens the application database or submits orders. Ordinary
REST captures omit --timestamped. A journal can contain error rows. The
reviewer requires continuous indices and rejects truncated records. Exit
zero requires every planned sample to be comparable. It confers no market
acceptance. Check event alignment separately.

- BTC Markets uses the initial full USDT-AUD orderbookUpdate snapshot on a
  new v2 WebSocket subscription for each timed sample. Ignore incremental
  updates. Its UTC timestamp supplies event time. The v3 REST alternative
  supplies a snapshot identifier, which is never interpreted as time.
- OKX uses the public v5 books response for USDT-AUD and its ts field.
  Inspect only the first five rows per side per venue. Both venues also
  supply the latest public trade from their respective recent-trades APIs.
  See [BTC Markets](https://docs.btcmarkets.net/doc/) and
  [OKX](https://www.okx.com/docs-v5/en/).
- Require well-ordered, uncrossed books, advancing snapshot identifiers
  and event times, acquisition within 15 seconds, book receipt skew at
  most five seconds and, when both timestamps exist, event skew at most
  five seconds. Record stale trades separately. Reject future events.
  Even aligned observations may have occurred at different instants.
- Report spreads above 25 bp and displayed top size below AUD 25 on either
  side, summing tied best prices within captured rows. Separately compare
  the full best-price range and fresh trade range against 100 bp. The
  comparison includes adverse conditions to explain vetoes. No observation
  from this study ever enters a production numerator.
- Where one venue bids above the other's offer, walk up to five rows
  on both books for AUD 25 gross spend and the same quantity sold. Apply
  illustrative 10 bp fees to each leg using exact fractions. Report the
  range of hypothetical net results only for timestamped crosses with
  available depth. Never sum repeats or annualise. Even a positive value
  does not establish a fill. Queueing, venue lot rules, funding on both
  exchanges, changes in transit and transfers are unmodelled. This is a
  price comparison only, outside the AUD 50 paper portfolio.

## 23 December 2026 observations

Both development journals completed. They overlap in time and must not be
pooled as independent evidence. The capture code received additional
malformed-payload guards during observation. Replay used the final reader.

| Diagnostic | Timed WebSocket + REST | REST receipt only |
| --- | ---: | ---: |
| Private journal SHA-256 prefix | 8bdac1710898a2ef | bcc21a0956e72058 |
| Comparable samples | 15/15 | 21/21 |
| BTC Markets spread over 25 bp | 3 | 7 |
| OKX spread over 25 bp | 15 | 18 |
| OKX insufficient top size | 0 | 3 |
| Both narrow and sized | 0 | 0 |
| Full price range above 100 bp | 4 | 8 |
| Both latest trades fresh | 0 | 0 |
| Bid above other venue's offer | 6 | 11 |
| Positive after assumed fees | 0 | 0 |

Timed book events were separated by 283 to 4,073 ms. BTC Markets trade
7010123412 was fresh for five samples and OKX trade 93664 for ten, without
overlap. Only one fresh trade observation lay within both displayed spreads.
The six timed crosses each had a BTC Markets offer of 1.5391 and an OKX
bid of 1.5392. Independent top-size and decimal checks reproduced the
same estimated loss per hypothetical comparison. AUD 25 divided by
1.5391, multiplied by 1.5392 and 0.999, less 25.025 gives -0.04837730.
No paper or live trade occurred. This sample neither measures strategy
profitability nor identifies an erroneous provider.

Keep the current veto. Future comparisons need paired depth recorded
during distinct fresh-trade disputes and independent holdout periods.
No provider qualification or risk architecture change is proposed.

## Match books to selector decisions

During a normal public-only soak using --shadow-journal, start a separate
timestamped observer. From backend, use separate terminals for the first
two commands and substitute the printed shadow path after both finish.

```powershell
python -m scripts.market_data_soak --seconds 3600 --warmup-seconds 60 --journal --shadow-journal
python -m scripts.paired_books logs/paired-hour.jsonl --timestamped --samples 120
python -m scripts.review_disputes SHADOW_PATH logs/paired-hour.jsonl
```

The reviewer requires a completed market journal with no missed slots.
For each valid timestamped pair it selects the first poll at or after
the last of four receipts. Reject delays over three seconds and recheck
book expiry at the poll. Earlier polls can never use later data. Pair
availability can fall outside the run during warmup and retry backoff.

A verified pair veto requires a selector disagreement naming those same
trade extremes, matching native IDs, timestamps, prices and quantities
and fresh observations on both paths at the poll. Distinct pairs count
unique ID combinations. They may share trades. An event occurring between
samples can be missed. Never label the absence of a match a successful
disagreement test.

For each displayed cross compare AUD 5, 10 and 25 gross purchase amounts.
Calculate hypothetical proceeds at 0, 5, 10, 20 and 40 bp fees on each leg.
Only count strictly positive differences after both fees. Report the subset
during verified vetoes separately. Empty counters indicate no observations
of the specified kind. No annualisation or summing repeated apparent gains.
A successful CLI exit indicates complete inputs and at least one joined
sample. The original market verdict remains separate and unchanged.

### Concurrent one-hour study - 23 December 2026

The public observer completed 120 attempts (journal SHA-256 prefix
496557d22a2f3684). Six request failures made the standalone review exit
nonzero. Of the 114 timed samples, 107 matched a subsequent market poll.
Seven were outside the timing window, including late samples after backoff.
All 107 matches were outside vetoes. No inference about depth during a
real disagreement is justified. Across 114 valid samples OKX had no
fresh trade and exceeded 25 bp spread throughout. BTC Markets had 25
fresh trade observations and exceeded 25 bp spread 14 times.

Eleven matched observations showed a cross with sufficient depth for
all three sizes. At zero fees each was positive. With 5, 10, 20 or 40 bp
per leg none remained positive at any size. At AUD 25 with 10 bp per
leg the hypothetical result ranged from -0.04837846 to -0.04188544 AUD.
No execution or realised strategy P&L. Observations may share the same
prices. Do not count these as independent opportunities.
